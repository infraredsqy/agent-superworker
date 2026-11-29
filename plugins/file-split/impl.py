"""The file-split plugin's own implementation: the deterministic close-time patrol (which files the
just-closed node actually changed, which of them cross the line-count line), the veto memory, and
the split node's own body.

This file is loaded **by path**, on its own, from the folder it sits in (`plugin.json` beside it is
this plugin's declaration). It imports nothing from the pipeline package: everything it may touch
arrives in the `ctx` it is handed (`plugin_host.Context`) --

    ctx.knob(name)            the effective value of one knob down the whole chain
    ctx.nodes_inserted_by(id) the ids of the still-open (`todo`) nodes one identity inserted
    ctx.capture(argv)         run one command, hand back its stdout -- the door the git questions
                              go through (`git -C <tree> …`: this node's worktree, or the project)
    ctx.project / ctx.cycle / ctx.node_id / ctx.sig / ctx.dag / ctx.spec_path / ctx.preview

**The judgement is a script, never a model.** No token is spent deciding whether a file is too
big: the changed-file list comes from `git` answers, the line count comes from reading the bytes,
and every threshold is a number. Whether a big file is *worth* splitting is the sw-split node's own
judgement, made with the veto exit in hand.

The order of the questions, cheapest first:

1. the closed node was one of this plugin's own split nodes → the memory, never an insertion.
   Both exits of a finished evaluation close delivered (`completed`): the split exit shrank the
   target below the line and consumes its memory entry; the veto exit ("evaluated, cohesive, left
   whole") left it whole, and the close writes the file's line snapshot, which keeps it quiet until
   it has grown past that snapshot by either regrow door. A `failed` ticket (a split attempt that
   ran into trouble) writes the snapshot too, so the same file is not picked again on the very next
   close -- a failing evaluation must not become a loop. A `stopped` ticket (the evaluation was
   interrupted, no verdict reached) and a ticket without a readable verdict touch nothing: a file
   nobody judged must not go quiet. All of this hangs off the real timing: on a rehearsal
   (`ctx.preview`) the memory's bytes belong to the real close, so the exit tends nothing;
2. a split node this cycle colored in is still open → wait (one live split evaluation per cycle);
3. the changed files: in the node's own worktree when one exists (`.superworker/worktrees/<short>`,
   the fork mode's checkout), in the project root otherwise -- the uncommitted changes and the
   freshly created unstaged files (`ls-files --others`) count, and so do committed changes: the
   worktree branch's commits since the merge-base with the root's branch, and, worked directly in
   the root, the commits since the node's claim moment (the record's own timestamps, three
   fallbacks). Every git answer that cannot be read simply contributes nothing: a close outside a
   repository, or without readable facts, inserts nothing;
4. the filter: binary files, build/dependency directories, lockfiles and pure data / document
   suffixes are out; the survivors are counted, and only those at the line cross;
5. the pick: at most `max_per_close` files (one by default), the heaviest first.

The knobs `file_split` / `split_line_threshold` are declared in `plugin.json` and ride the whole
settings chain; the fine-grained values (the exclusion lists, the per-close cap, and the two regrow
doors a vetoed file must pass to trigger again -- new lines and rise) are read straight from this
project's `.superworker/config.json` and are deliberately not declared -- they must not appear in
the settings chain, only in the file. An unreadable value reads as its factory default, never as an
error: a typo in a hand-edited list must not stop a close.

The git questions run for real (`ctx.capture`), because the changed-file facts live in the working
tree and nowhere else. Every call is fail-soft: a non-zero exit is an answer, and a close without
readable facts is the same bytes as a close without this plugin.

The veto memory (`.superworker/file-split/veto.json`) is this plugin's own record: read fail-soft
(unreadable bytes forget, they never block), written under the project's one ledger lock -- the
same lock every record writer here takes -- so two parallel closes tending their memories cannot
erase each other.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

# ── the tree's one shared foundation, fetched by path (see `shared/loader.py`) ──
# This file sits at `<checkout>/plugins/file-split/`, so the shared libraries are three levels up --
# a plugin lives inside a checkout and reads that checkout's shared pieces, exactly like the tools
# under `<checkout>/tools/` do.

_SHARED = Path(__file__).resolve().parents[2] / 'tools' / 'shared'


def _shared(name: str):
    """One module of `tools/shared/`, loaded by path through the tree's one loader."""
    spec = importlib.util.spec_from_file_location(f'sw_shared_{name}', _SHARED / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


#: The dedupe identity: the method name this plugin's nodes carry (their `inserted_by` cell).
IDENTITY = 'sw-split'

#: The line-count line when nobody states one (the declaration's factory default, spelled here for
#: the guard rails).
DEFAULT_THRESHOLD = 1500

#: How many bytes of the head decide binary or not -- the same idea git uses.
SNIFF_BYTES = 8000

# ── the factory defaults of the fine-grained values ──────────────────────────
# Exclusions follow the shipped sw-split skill's own scan list: build and dependency directories,
# plus the suffixes that carry data or prose rather than source. A directory cell matches any path
# segment; a suffix cell matches the extension case-insensitively. Binary is a NUL byte in the
# file's head.

#: Directories whose contents are never candidates, by any path segment.
DEFAULT_EXCLUDE_DIRS = (
    '.git', '.superworker', '.idea', '.vscode', '.cache', '.next', '.nuxt', '.turbo',
    'node_modules', 'vendor', 'venv', '.venv', '__pycache__', '.pytest_cache',
    'dist', 'build', 'out', 'bin', 'obj', 'target', 'coverage',
)

#: Suffixes that are pure data or prose, never split candidates.
DEFAULT_EXCLUDE_EXTS = (
    '.md', '.mdx', '.txt', '.rst', '.adoc',
    '.json', '.jsonc', '.json5', '.lock', '.yml', '.yaml', '.toml', '.ini', '.cfg', '.conf',
    '.csv', '.tsv', '.xml', '.svg', '.html', '.htm',
)

#: How many split nodes one close may insert at most.
DEFAULT_MAX_PER_CLOSE = 1

#: How much a vetoed file must grow past its snapshot before it may trigger again. Two doors, and
#: either one opens: the file has gained `regrow_lines` lines over the vetoed count (300 at the
#: factory), or it has gained `regrow_ratio` of it (30% at the factory) -- the absolute door answers
#: small files the ratio door answers slowly, and both are configurable in this project's
#: `.superworker/config.json`.
DEFAULT_REGROW_LINES = 300
DEFAULT_REGROW_RATIO = 0.3


# ── small pure pieces ────────────────────────────────────────────────────────

def count_lines(text: str) -> int:
    """The line count of one text buffer: what `wc -l` would answer (a trailing newline closes the
    last line, an empty file has none)."""
    if text == '':
        return 0
    lines = re.split(r'\r?\n', text)
    return len(lines) - 1 if text.endswith('\n') else len(lines)


def matches_dir(path: str, dirs) -> bool:
    """Whether a path carries a directory cell on any of its segments (either slash alike)."""
    segments = re.split(r'[\\/]', path)
    return any(segment in dirs for segment in segments)


def matches_ext(path: str, exts) -> bool:
    """Whether a path carries one of the suffixes (compared case-insensitively)."""
    lower = path.lower()
    return any(lower.endswith(ext.lower()) for ext in exts)


def excluded(path: str, rules: dict) -> bool:
    """One path through the whole filter, against one rules table: True = not a candidate."""
    return matches_dir(path, rules['dirs']) or matches_ext(path, rules['exts'])


def binary_file(path: Path) -> bool:
    """Whether a file's head marks it binary: a NUL byte in the first bytes, an unreadable file
    included."""
    try:
        with open(path, 'rb') as handle:
            return b'\x00' in handle.read(SNIFF_BYTES)
    except OSError:
        return True


def _list_of(value):
    """A list cell that may be an array or a comma-separated word: the words, or `None` when the
    shape is wrong."""
    if isinstance(value, list):
        words = [word.strip() for word in value if isinstance(word, str) and word.strip()]
        return words or None
    if isinstance(value, str) and value.strip():
        return [word.strip() for word in value.split(',') if word.strip()]
    return None


def _int_of(value, minimum: int):
    """One integer cell the file layer states: a whole number at least `minimum`, or `None`."""
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        return None
    return value


def fine_values(root: Path) -> dict:
    """The fine-grained values of one project, read straight from `.superworker/config.json`: the
    exclusion lists, the per-close cap, the two regrow doors. Only the project layer is read --
    these cells are not declared knobs, they have no chain, and a value that does not fit its shape
    reads as the factory default."""
    out = {
        'dirs': list(DEFAULT_EXCLUDE_DIRS),
        'exts': list(DEFAULT_EXCLUDE_EXTS),
        'max_per_close': DEFAULT_MAX_PER_CLOSE,
        'regrow_lines': DEFAULT_REGROW_LINES,
        'regrow_ratio': DEFAULT_REGROW_RATIO,
    }
    try:
        parsed = json.loads((root / '.superworker' / 'config.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return out
    if not isinstance(parsed, dict):
        return out
    dirs = _list_of(parsed.get('split_exclude_dirs'))
    if dirs is not None:
        out['dirs'] = dirs
    exts = _list_of(parsed.get('split_exclude_ext'))
    if exts is not None:
        out['exts'] = exts
    maximum = _int_of(parsed.get('split_max_per_close'), 1)
    if maximum is not None:
        out['max_per_close'] = maximum
    regrow_lines = _int_of(parsed.get('split_regrow_lines'), 0)
    if regrow_lines is not None:
        out['regrow_lines'] = regrow_lines
    ratio = parsed.get('split_regrow_ratio')
    if isinstance(ratio, (int, float)) and not isinstance(ratio, bool) and ratio >= 0:
        out['regrow_ratio'] = float(ratio)
    return out


def worktree_of(root: Path, node_id) -> Path:
    """Where the git questions are asked: this node's own worktree when one stands, the project root
    otherwise (the fork mode's checkout, `.superworker/worktrees/<short>`)."""
    short = node_id[:8] if isinstance(node_id, str) and len(node_id) >= 8 else ''
    if short:
        worktree = root / '.superworker' / 'worktrees' / short
        if worktree.is_dir():
            return worktree
    return root


# ── the changed-file facts, fail-soft ────────────────────────────────────────

def git_lines(ctx, cwd, args) -> list:
    """One `git` answer: the lines of stdout, or an empty list when the call answered nothing usable
    (a non-zero exit is an answer: "no facts here"). `core.quotepath=false` so a non-ASCII path
    comes back as itself -- the path is the memory's key, so it must read back byte for byte."""
    try:
        out = ctx.capture(['git', '-c', 'core.quotepath=false', '-C', str(cwd), *args])
    except (OSError, RuntimeError):
        return []
    return [line.strip().replace('\\', '/')
            for line in (out or '').splitlines() if line.strip()]


def changed_files(ctx, root: Path, node_id, since) -> list:
    """The files this close's node actually changed, as far as git can answer deterministically: the
    uncommitted changes of the tree, the new files the worker created without staging them
    (`ls-files --others` answers those -- a fresh text source nobody `git add`ed is still a file the
    node grew), plus -- in a fork worktree -- the commits the branch carries since its merge-base
    with the root's branch, and -- worked directly in the root -- the commits made since the node's
    claim moment (`since`, the record's own timestamp: the commits a worker landed on this branch
    before the close are this node's work, and uncommitted alone would hide them). Any question
    that cannot be answered contributes nothing; a tree with no readable facts at all answers an
    empty list."""
    worktree = worktree_of(root, node_id)
    out = set(git_lines(ctx, worktree, ['diff', '--name-only', 'HEAD']))
    for file in git_lines(ctx, worktree, ['ls-files', '--others', '--exclude-standard']):
        out.add(file)
    if worktree != root:
        main_branch = git_lines(ctx, root, ['rev-parse', '--abbrev-ref', 'HEAD'])
        branch = main_branch[0] if main_branch else ''
        if branch and branch != 'HEAD':
            base = git_lines(ctx, worktree, ['merge-base', 'HEAD', branch])
            if base and base[0]:
                for file in git_lines(ctx, worktree, ['diff', '--name-only', base[0], 'HEAD']):
                    out.add(file)
    elif isinstance(since, str) and since:
        base = git_lines(ctx, root, ['rev-list', '-n', '1', '--before', since, 'HEAD'])
        if base and base[0]:
            for file in git_lines(ctx, root, ['diff', '--name-only', base[0], 'HEAD']):
                out.add(file)
    return sorted(out)


# ── the veto memory: this plugin's own record ────────────────────────────────
# One record, one owner: the memory lives at `.superworker/file-split/veto.json`, and the table maps
# a project-relative path to the line snapshot taken when its sw-split node closed not delivered
# (or delivered whole, through the veto exit).

def veto_path(root: Path) -> Path:
    return root / '.superworker' / 'file-split' / 'veto.json'


def read_vetos(root: Path) -> dict:
    """The memory, as it stands: absent file or unreadable bytes mean an empty memory -- a typo'd or
    corrupt record forgets, it never blocks. Each entry answers its numeric `lines` snapshot plus
    its origin cells (`at`, `node`) when those are well-formed."""
    try:
        data = json.loads(veto_path(root).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    table = data.get('vetoed') if isinstance(data, dict) else None
    if not isinstance(table, dict):
        return {}
    out = {}
    for file, cell in table.items():
        if not isinstance(cell, dict):
            continue
        lines = cell.get('lines')
        if isinstance(lines, bool) or not isinstance(lines, (int, float)):
            continue
        entry = {'lines': lines}
        if isinstance(cell.get('at'), str):
            entry['at'] = cell['at']
        if isinstance(cell.get('node'), str):
            entry['node'] = cell['node']
        out[file] = entry
    return out


def write_vetos(root: Path, upsert, remove) -> None:
    """Upsert one file's snapshot and drop another's (the two things a close does to the memory),
    under the project's ledger lock -- the same one every record writer here holds, so a close on
    one line cannot erase the entry a close on another just wrote."""
    ledgerlock = _shared('ledgerlock')
    ledger = root / '.superworker'
    with ledgerlock.ledger_lock(ledger):
        held = read_vetos(root)
        if upsert is not None:
            held[upsert['file']] = {'lines': upsert['lines'],
                                    'at': _shared('clock').now_seconds(),
                                    'node': upsert['node']}
        if remove is not None:
            held.pop(remove, None)
        clean = {file: {'lines': cell['lines'], 'at': cell.get('at'), 'node': cell.get('node')}
                 for file, cell in sorted(held.items())}
        _shared('jsonio').atomic_write_json(veto_path(root), {'version': 1, 'vetoed': clean},
                                            sort_keys=True)


def regrown(memory: dict, file: str, lines, fine: dict) -> bool:
    """Whether a file's current line count clears its veto: nobody remembers it, or it has grown
    past the snapshot by either regrow door -- enough new lines, or enough of a rise."""
    snapshot = memory.get(file)
    if snapshot is None:
        return True
    grown = lines - snapshot['lines']
    return grown >= fine['regrow_lines'] or lines >= snapshot['lines'] * (1 + fine['regrow_ratio'])


# ── the pick: which files cross, and which of them this close may name ───────

def pick_candidates(changed, options: dict) -> list:
    """The candidates one close offers, from the changed files: through the filter, counted, at the
    line, past their veto -- heaviest first, at most `max_per_close` of them. The pick is a pure
    function over facts the caller read, so a rehearsal and a real close pick the same files.
    `count_of` hands in the line count (the caller knows which tree a path is relative to); `None`
    counts as "not readable as text", and such a file is never a candidate."""
    threshold = options['threshold']
    fine = options['fine']
    memory = options['memory']
    count_of = options['count_of']
    rows = []
    for file in changed:
        if excluded(file, {'dirs': fine['dirs'], 'exts': fine['exts']}):
            continue
        lines = count_of(file)
        if lines is None or lines < threshold:
            continue
        if not regrown(memory, file, lines, fine):
            continue
        rows.append({'file': file, 'lines': lines})
    rows.sort(key=lambda row: (-row['lines'], row['file']))
    return rows[:max(1, fine['max_per_close'])]


def _count_project_file(root: Path, file: str):
    """The line count of one project file, or `None` when it cannot be read as text (binary counts
    as unreadable)."""
    path = root.joinpath(*file.split('/'))
    try:
        if binary_file(path):
            return None
        return count_lines(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


# ── the veto exit: what one of this plugin's own closes does ─────────────────

#: The target file a split node's spec named, read back off the spec's machine face
#: (`- target: <file>` -- the one line the close tends the memory by; it must survive any edit).
_TARGET_LINE = re.compile(r'^- target: (.+)$', re.MULTILINE)


def target_of(spec_text) -> str | None:
    if not isinstance(spec_text, str):
        return None
    matched = _TARGET_LINE.search(spec_text)
    file = matched.group(1).strip() if matched else ''
    return file.replace('\\', '/') if file else None


def verdict_of(sig) -> str | None:
    """The verdict word of this close's ticket (`completed` / `failed` / `stopped`), or `None` when
    the ticket names none."""
    word = sig.get('status') if isinstance(sig, dict) else None
    return word if isinstance(word, str) and word else None


def _claim_anchor_of(cycle, node_id, node):
    """The moment this close's node began, as the records carry it: the walked path's own step
    carries the claim moment forward (`started_at` is the claim's `since`) -- at gate time the claim
    itself is already laid down, so the path is where the moment lives. A node the line has not
    walked yet (a rehearsal, a gate asked before the settle) reads the claim, then the node's
    creation moment. This is the anchor the root-committed changes are asked against -- without a
    fork worktree, the commits a worker landed before the close are found by asking what HEAD looked
    like when this node began."""
    record = cycle if isinstance(cycle, dict) else {}
    path = record.get('path') if isinstance(record.get('path'), list) else []
    for step in reversed(path):
        if not isinstance(step, dict) or step.get('node') != node_id:
            continue
        started = step.get('started_at')
        return started if isinstance(started, str) and started else None
    holding = record.get('holding') if isinstance(record.get('holding'), list) else []
    for item in holding:
        if isinstance(item, dict) and item.get('id') == node_id:
            since = item.get('since')
            if isinstance(since, str) and since:
                return since
            break
    created = node.get('created_at') if isinstance(node, dict) else None
    return created if isinstance(created, str) and created else None


# ── the gate ─────────────────────────────────────────────────────────────────

def offer(ctx):
    """The insertion wanted right now, or `None`.

    The close of one of this plugin's own split nodes never inserts: it only tends the memory, and
    a rehearsal tends nothing -- the memory's bytes belong to the real timing (`ctx.preview` skips
    the write, so the same question answers the same way and no bytes move). The close's ticket is
    the discriminator -- the graph mark lands in apply, after this seam -- and both exits of a
    finished evaluation report `completed` on it: the split exit shrank the file below the line (the
    memory is consumed -- used up), the veto exit left it whole (the snapshot keeps it quiet until
    it has grown past today's count by either regrow door). The bytes tell the two exits apart; a
    file that cannot be read counts as gone. A ticket that reports failure, or one that names a
    verdict without reaching the line, writes the snapshot too -- the evaluation ran into trouble
    and left the file whole, and the same file must not be picked again on the very next close (a
    failing evaluation must not become a loop). `stopped` (interrupted before any verdict) and a
    ticket that names no readable verdict touch nothing: a file nobody judged must not go quiet.
    """
    root = ctx.project
    node_id = ctx.node_id
    nodes = (ctx.dag or {}).get('nodes') or {}
    closed = nodes.get(node_id) if isinstance(node_id, str) else None
    if isinstance(closed, dict) and closed.get('inserted_by') == IDENTITY:
        if ctx.preview:
            return None
        spec_text = _read_text(ctx.spec_path(node_id))
        file = target_of(spec_text)
        if file is None:
            return None
        # The ticket is the discriminator (the graph mark lands in apply, after this seam): a
        # finished evaluation reports `completed` through either of its two exits, and the bytes
        # tell them apart; a failed attempt snapshot; `stopped` / no verdict touches nothing.
        verdict = verdict_of(ctx.sig)
        if verdict == 'completed':
            threshold = _effective_threshold(ctx)
            lines = _count_project_file(worktree_of(root, node_id), file)
            if lines is not None and lines >= threshold:
                write_vetos(root, {'file': file, 'lines': lines, 'node': node_id}, None)
            else:
                write_vetos(root, None, file)
        elif verdict == 'failed':
            lines = _count_project_file(worktree_of(root, node_id), file)
            if lines is not None:
                write_vetos(root, {'file': file, 'lines': lines, 'node': node_id}, None)
        return None

    # One live split evaluation per cycle: while this cycle colors in an open sw-split node, the
    # next crossing waits.
    subgraph = (ctx.cycle or {}).get('nodes') if isinstance((ctx.cycle or {}).get('nodes'), list) \
        else []
    live_in_cycle = [uid for uid in ctx.nodes_inserted_by(IDENTITY) if uid in subgraph]
    if live_in_cycle:
        return None

    threshold = _effective_threshold(ctx)
    fine = fine_values(root)
    memory = read_vetos(root)

    tree = worktree_of(root, node_id)
    changed = changed_files(ctx, root, node_id, _claim_anchor_of(ctx.cycle, node_id, closed))
    if not changed:
        return None
    picked = pick_candidates(changed, {
        'threshold': threshold,
        'fine': fine,
        'memory': memory,
        # The bytes are counted where the diff answered them: in fork mode the file's present
        # length lives in the node's worktree, not in the root.
        'count_of': lambda file: _count_project_file(tree, file),
    })

    row = picked[0] if picked else None
    if row is None:
        return None
    # One offer per close, the heaviest candidate: the door contract lands one node per offer, so
    # the per-close cap is a ceiling to pick inside, never an amplifier -- the spec's "one split
    # node at most, even when many files crossed at once" is also the shape the door itself answers.
    return {
        'title': f'Split: {row["file"]} ({row["lines"]} lines)',
        'identity': IDENTITY,
        'spec_of': lambda node, _row=row, _threshold=threshold, _fine=fine: \
            spec(_row, _threshold, ctx.spec_path(node), _fine),
        'why': f'{row["file"]} = {row["lines"]} lines (line {threshold})',
        'note': (
            f'The just-closed node changed `{row["file"]}`, which now stands at {row["lines"]} '
            f'lines (the `split_line_threshold` line: {threshold}). A node is inserted to evaluate '
            'it with the sw-split skill -- the evaluation itself decides whether to split, and a '
            'cohesive file goes through the veto exit. No session was opened, and the inserted '
            'node is not pinned: which node the next dispatch picks is the usual ranking\'s call.'
        ),
    }


#: The rehearsal face (`plugin_host.DOORS`): every question this gate asks is a read -- the knob
#: chain, the git facts, the bytes on disk -- except the veto memory's write, which the veto exit
#: skips on a rehearsal (`ctx.preview`), so the same question answers the same way and no bytes move.
offer_preview = offer


def _effective_threshold(ctx):
    """The line-count line in force, as the knob chain states it: an unreadable value reads as the
    factory line."""
    knob_threshold = ctx.knob('split_line_threshold')
    if isinstance(knob_threshold, int) and not isinstance(knob_threshold, bool) \
            and knob_threshold >= 1:
        return knob_threshold
    return DEFAULT_THRESHOLD


def _read_text(path):
    """One file read as text, or `None` when it cannot be read."""
    try:
        return Path(path).read_text(encoding='utf-8')
    except (OSError, ValueError):
        return None


# ── the node's own body ──────────────────────────────────────────────────────

def spec(row: dict, threshold: int, spec_path: str, fine: dict) -> str:
    """The generated spec: why this node exists, the one file in scope, which skill owns it, and how
    done is counted -- including the veto exit, spelled as the mechanically judgeable rule it is.

    The line `- target: <file>` is this node's machine face: the close that settles this node reads
    it back to tend the veto memory, so it must survive any edit.
    """
    regrow_percent = round(fine['regrow_ratio'] * 100, 2)
    return (
        '# File split node (generated by the tool)\n'
        'This node\'s spec is generated by a conduct plugin and copied verbatim; it says **why this '
        'node was inserted**, **the scope of this one pass**, **how to do it**, and **the completion '
        'rule fixed from the start**.\n'
        '\n'
        '## Why this node was inserted\n'
        '\n'
        f'- target: {row["file"]}\n'
        f'- the just-closed node changed this file, and it now stands at **{row["lines"]} lines** -- '
        f'at or over the line-count line **{threshold}** in force for that close (the '
        '`split_line_threshold` knob). The line count alone is not the verdict: it is only the '
        'reason this evaluation exists.\n'
        '- this plugin is deterministic on purpose: no session scanned the whole repository, and the '
        'decision whether to actually split is yours alone, with the veto exit below.\n'
        '\n'
        '## Scope\n'
        '\n'
        f'- **this pass does one thing only**: evaluate `{row["file"]}` and, when the verdict is to '
        'split, split it. No other file, no refactoring on the side, no cleanup this evaluation did '
        'not ask for.\n'
        '\n'
        '## How to do it\n'
        '\n'
        '- `method: sw-split` (how to run it: `~/.zcode/skills/sw-split/SKILL.md`; that skill '
        'declares who runs it, and this spec only points at it). The spec names the file, so the '
        'skill\'s scan step is already answered; start at its analysis step.\n'
        '\n'
        '## Completion rule (mechanically judgeable)\n'
        '\n'
        '- **the veto exit**: when the project\'s constraints forbid restructuring, or the file is '
        'big but cohesive with no split motive (independent reuse / independent tests / fewer '
        'conflicts / faster builds all out of reach), do **not** split. Report `completed` with '
        '`-s` saying the file was evaluated and why it stays whole -- the veto carries its '
        'conclusion on the ticket, and that close writes the veto memory, so the file stays quiet '
        'until it has grown past today\'s line count (by ' + str(fine['regrow_lines']) + ' lines or '
        'by ' + str(regrow_percent) + '%, the `split_regrow_lines` / `split_regrow_ratio` keys in '
        '`.superworker/config.json`). Reporting `completed` here is the designed outcome of a "do '
        'not split" verdict: the node closes delivered either way, and the line stops for no one.\n'
        '- **the split exit**: when the verdict is to split, follow the skill to the end -- plan, '
        'slice, hand-finish, then syntax check and the full test suite green, with the test count '
        'no lower than before the split. Report `completed` only then. If the attempt runs into '
        'trouble and cannot be finished, report `failed` with `-s` saying where it stopped -- that '
        'close also writes the veto memory, so the next close does not pick the same file again '
        'immediately.\n'
        '- the criterion is the skill\'s own: a split is done when the pieces stand alone and the '
        'suite passes whole; a veto is done when the reason is written down.\n'
        '\n'
        '## Closing out\n'
        '\n'
        'Follow the "closing out" section of sw-conduct: get a freshly printed note form, then '
        'write the note -> close -> commit and push -> `sw dispatch` the next cell.\n'
        f'\n(this spec lands at: {spec_path})\n'
    )
