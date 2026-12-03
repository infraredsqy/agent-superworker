"""`migrate`: move a workspace's records from `.pf/` to `.superworker/`.

The move is generation-labelled because a move is judged against the writer that laid the records
down, not guessed from the files: `0.1.0` is the one generation this tool knows, the records 0.1.x
wrote.

The reading:

- **The refusals are one reading, shared with `doctor`.** `migration_preconditions` answers "may this
  workspace's records move", and nothing else spells that judgement: both directories here, an old
  directory nobody init-ed, a project whose git tracks it, a run in flight, a parallel-mode worktree.
  Each refusal hands the job to an agent -- every one of them is a judgement or a removal this tool
  must not make -- and lands no byte.
- **The rename is the bottom line, the rest are attachments.** The directory moves first, in one
  step; every step after works on the new location and is reported as its own reading, and a step that
  does not happen is one sentence of a warning -- the same shape `init` prints, never a rollback.
- **The attachments reuse the writers `init` uses.** The exclude line goes through the same strict
  reader and line splicer (a file this tool cannot re-encode is not rewritten), the record
  directory's own `.gitattributes` and usage note are brought to their current bytes, the driver is
  re-registered for the new attribute name, and the machine layer's settings are **copied**
  (`~/.pf`'s `config.json` to `~/.superworker/config.json`, never over a file already there -- an
  install that has not moved yet keeps answering where it always did).
- **The records are swept to LF.** The 0.1.x writer put the platform separator in every record, so a
  migrated tree would otherwise carry CRLF into a repository whose `.gitattributes` now says the line
  endings are ours. The sweep is a byte replacement over the record files as they are: no record is
  re-parsed and re-serialized, so nothing a person wrote is reformatted.
- **A record another module owns is handed to that module, never written from here.** A stored
  `plan_path` can name a path inside the record directory, and the record it sits in belongs to
  its own plugin: the migration reads no byte of it and writes none, it hands the two directory
  names to that owner's own writer (the `plan_paths_moved` door, asked through the pipeline's
  plugin host), which counts the values still naming the old one and repoints them under that
  record's own lock. What comes back is reported: how many still named it, how many were
  repointed. A folder that carries no door leaves the step undone, named in one warning --
  reading the record behind its owner's back is the one thing this step must not do.
- **The migrated tree is a record tree like any other once it has moved**: the steps that write into
  it run under its own record lock, the protocol every writer in this tree holds.
"""

import os
import sys
from pathlib import Path

try:
    import fcntl
except ImportError:      # Windows
    fcntl = None
try:
    import msvcrt
except ImportError:      # POSIX
    msvcrt = None

from .initledger import (LEDGER_AGENTS_BODY, _atomic_write_bytes, exclude_line_for, read_exclude_text,
                         register_driver, repair_layout_file, resolve_exclude_path, with_exclude_line)
from .store import CONFIG_NAME, LEGACY_DIR_NAME, LEDGER_NAME, _ledger_lock, _loader, \
    _resolve_project_root, legacy_ledger_dir_for, ledger_dir_for

__all__ = ['KNOWN_GENERATIONS', 'cmd_migrate', 'migration_preconditions', 'refusal_sentence']

#: The generations this tool moves, in the order they are printed: the id a person types, and the one
#: line about what a workspace of that generation holds. A second entry lands only with its own
#: writer's reading -- a move is judged against the generation that wrote the records.
KNOWN_GENERATIONS = (
    ('0.1.0', 'the records 0.1.x wrote'),
)

#: The usage note 0.1.x wrote into the ledger. The migration replaces it only when the file is still
#: exactly that text: a note somebody has edited is theirs, and rewriting it would throw their words
#: away. Its one use is this comparison.
LEGACY_AGENTS_BODY = """\
# .pf usage note

> This file (`.pf/AGENTS.md`) must not exceed 100 lines.
> This file is written and maintained by this tool at `init` time. **To change it, ask the user first** -- once they have said "go ahead", then touch it.

This directory is the pf pipeline's ledger: `ideas.json`, `state.json`, `instructions.json` and
`signals/` are the pipeline's records, and `nodes/<uuid>/` holds the spec and the deliverable of
each slot (DAG node).

- Records are read and written only through `pf` (`pf dag …`, `pf next`); hand-editing the JSON is forbidden, and so is reading `ideas.json` raw -- use the tool's list / plan output.
- Process artifacts belonging to one slot (probes, raw output, self-check scripts) go in `.pf/nodes/<uuid>/temp/`, which is temporary and not committed: do not submit them as deliverables.
- Everything else temporary goes in `.tmp/` at the workspace root.
- `meta/`, `worktrees/` and `nodes/<id>/temp/` are kept out of the repository by `.gitignore`; do not move anything from inside them out by hand and commit it.
"""

#: The comment 0.1.x planted above its `info/exclude` pattern. The migration takes it out: the line
#: it explained is gone, so a reader of that file would be pointed at nothing.
LEGACY_EXCLUDE_MARK = '# pf working system: this ledger stays on this machine, never in the team repo'


def _holds_worktrees(ledger: Path) -> bool:
    """Whether this record directory holds a parallel-mode worktree (its git metadata carries
    absolute paths, so it must not move under a fork's feet)."""
    worktrees = ledger / 'worktrees'
    try:
        return worktrees.is_dir() and any(worktrees.iterdir())
    except OSError:
        return False


def _lock_held(ledger: Path) -> bool:
    """Whether a 0.1.x run is in flight under this directory.

    The 0.1.0 writer took a byte-range lock on a file it never removed, so the file's **presence** is
    not the reading here: every workspace of that generation has one lying around after its first
    command. The question is whether anybody still holds a range on it, and that is asked the way
    that generation asked it -- non-blocking, then released at once. A file whose range nobody holds
    is the dead leftover this migration takes away before it starts writing.
    """
    path = ledger / 'meta' / 'ledger.lock'
    if not path.exists():
        return False
    try:
        handle = open(path, 'a+')
    except OSError:
        return True
    try:
        if os.name == 'nt' and msvcrt is not None:
            try:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                return True
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        elif fcntl is not None:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            fcntl.flock(handle, fcntl.LOCK_UN)
        return False
    finally:
        handle.close()


def _clear_dead_lock(record: Path) -> bool:
    """Take away the lock file the old generation left behind, now that the move is under way.

    It sits exactly where this tree's own lock goes, and the protocol now reads an existing file as
    "someone is writing": leaving it would make every later write in the migrated workspace wait out
    the timeout. A live holder was refused by the preconditions, so what is left here is dead.
    """
    try:
        (record / 'meta' / 'ledger.lock').unlink()
    except FileNotFoundError:
        return False
    return True


def _tracked_by_project_git(project: Path) -> bool:
    """Whether the project's git tracks the old record directory (renaming it would half-remove it
    from the repository's history). A git that cannot answer is read as "not tracked" -- `init`'s
    own tracked-directory refusal then catches the mistake before a byte lands."""
    gitcmd = _loader().load_shared('gitcmd')
    try:
        listing = gitcmd.git(project, 'ls-files', '--', LEGACY_DIR_NAME)
    except OSError:
        return False
    return listing.returncode == 0 and listing.stdout.strip() != ''


def _occupied(path: Path) -> bool:
    """Whether anything is at this location at all -- a file, a directory, whatever the name holds.

    The question a caller asks when the name itself is the fact: the new record directory has to be
    free to land, and a plain file there is not free either. Absent answers no; any other disk
    error raises -- a position that cannot be asked is not the same fact as a free one, and folding
    it into "free" is how a move overwrites what it could not read.
    """
    try:
        path.stat()
    except FileNotFoundError:
        return False
    return True


def migration_preconditions(project) -> tuple:
    """The one reading of "may this workspace's records be moved": `(refusal, legacy_dir, record_dir)`.

    `refusal` is None when the move may run, and otherwise names the one fact that stops it. The order
    is the order a person needs: what is here, whether it is ours, whether git or a running process is
    holding it. `absent` is the answer a migrated workspace gets, and the one a workspace with no
    records at all gets -- it is not a refusal in the sense of the other five.
    """
    root = Path(project)
    legacy = legacy_ledger_dir_for(root)
    record = ledger_dir_for(root)
    if not legacy.is_dir():
        return 'absent', legacy, record
    markers = _loader().load_shared('ledger').INIT_MARKERS
    if not all((legacy / marker).is_file() for marker in markers):
        return 'unrecognizable', legacy, record
    if _occupied(record):
        return 'both-present', legacy, record
    if _tracked_by_project_git(root):
        return 'tracked-by-git', legacy, record
    if _lock_held(legacy):
        return 'locked', legacy, record
    if _holds_worktrees(legacy):
        return 'worktrees', legacy, record
    return None, legacy, record


def refusal_sentence(project, refusal: str) -> str:
    """The one sentence a refused migration prints: the fact that stopped it, and where to take it.

    Each one is a judgement or a removal this tool must not make, so the sentence hands the job to an
    agent rather than to a hand edit -- talking a person into editing a record tree by hand is how one
    gets hurt.
    """
    root = Path(project)
    old = legacy_ledger_dir_for(root)
    new = ledger_dir_for(root)
    fact = {
        'both-present': f'both {old} and {new} are here, and which records are the true ones is a '
                        f'judgement no command can make',
        'unrecognizable': f'{old} is here but does not carry the marks an init lays down, so it may '
                          f'not be a record directory of this tool at all',
        'tracked-by-git': f'{old} is tracked by this project\'s git, and renaming it would half-remove '
                          f'it from the repository\'s history',
        'locked': f'{old} holds the record lock, so a run is in flight and the records must not move '
                  f'under it',
        'worktrees': f'{old} holds a parallel-mode worktree, and a worktree\'s git metadata carries '
                     f'absolute paths',
    }.get(refusal, 'there is nothing to move here')
    return f'{fact} -- consult an agent rather than editing anything by hand; nothing was moved.'


# ── the attachments ─────────────────────────────────────────────────────────

def _move_exclude_line(project: Path, record: Path) -> str:
    """Switch the project repository's `info/exclude` to the new directory: the old line out, the new
    line in. The reader, the splicer and the write are `init`'s own."""
    exclude_path = resolve_exclude_path(project)
    if exclude_path is None:
        return 'skipped-not-a-checkout'
    new_line = exclude_line_for(project)
    if new_line is None:
        return 'skipped-not-a-checkout'
    old_line = exclude_line_for(project, LEGACY_DIR_NAME)
    try:
        current = read_exclude_text(exclude_path) or ''
    except (OSError, UnicodeDecodeError) as failure:
        print(f'  Warning: {exclude_path} could not be read ({failure}), so it was not rewritten; '
              f'the old ignore line is still there.', file=sys.stderr)
        return 'failed'
    text, _ = with_exclude_line(current, f'/{LEGACY_DIR_NAME}/', False)
    if old_line is not None:
        text, _ = with_exclude_line(text, old_line, False)
    # 0.1.x planted a comment line above the pattern; it is this tool's own, and the line it explains
    # is gone now -- leaving it would point a reader at a directory no longer kept out.
    text, _ = with_exclude_line(text, LEGACY_EXCLUDE_MARK, False)
    next_text, _ = with_exclude_line(text, new_line, True)
    if next_text == current:
        return 'written'
    try:
        exclude_path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write_bytes(exclude_path, next_text.encode('utf-8'))
    except OSError as failure:
        print(f'  Warning: {exclude_path} could not be written ({failure}); the old ignore line may '
              f'still be there and the new one may be missing.', file=sys.stderr)
        return 'failed'
    return 'written'


def _repair_usage_note(record: Path) -> str:
    """Bring the ledger's usage note to its current bytes, when the file is still the one 0.1.x wrote.

    A note somebody has edited is theirs: it is compared against that exact text first, and anything
    else is left alone -- the tool owns the note it wrote, not every note that ever sat at that path.
    The comparison ignores the endings, because 0.1.x wrote the platform's: the same note is the same
    note whichever separator landed in it.
    """
    note = record / 'AGENTS.md'
    try:
        current = note.read_bytes()
    except OSError:
        return 'skipped'
    if current.replace(b'\r\n', b'\n') != LEGACY_AGENTS_BODY.encode('utf-8'):
        return 'skipped-edited'
    _atomic_write_bytes(note, LEDGER_AGENTS_BODY.encode('utf-8'))
    return 'rewritten'


def _copy_machine_layer(home) -> str:
    """Copy the machine layer's settings to the new home: copied, never moved, never over a file that
    is already there. The landing is an exclusive create, so two runs racing on one target cannot both
    write it."""
    home_dir = Path(home).expanduser() if home else Path(
        os.environ.get('SUPERWORKER_HOME_DIR') or Path.home()).expanduser()
    source = home_dir / LEGACY_DIR_NAME / CONFIG_NAME
    target = home_dir / LEDGER_NAME / CONFIG_NAME
    if target.is_file():
        return 'skipped-target-present'
    if not source.is_file():
        return 'skipped-no-source'
    try:
        payload = source.read_bytes()
    except OSError as failure:
        print(f'  Warning: the machine layer\'s settings were not copied: {source} could not be read '
              f'({failure}). The old machine layer is untouched.', file=sys.stderr)
        return 'failed'
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0)
        handle = os.fdopen(os.open(str(target), flags), 'wb')
        with handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
    except FileExistsError:
        return 'skipped-target-present'
    except OSError as failure:
        print(f'  Warning: the machine layer\'s settings were not copied: {target} could not be '
              f'written ({failure}). The old machine layer is untouched.', file=sys.stderr)
        return 'failed'
    return 'copied'


def _plan_path_handover(project: Path):
    """The `plan_path` step of a record this migration does not own, asked of the layer that owns
    that record.

    That record belongs to its own plugin, and the plugin host (the pipeline's one asker of plugin
    doors) is where that question lives; this file borrows it by path, like every cross-package
    neighbour. `None` when no installed folder carries the door -- the caller then reports the step
    as undone instead of reading the record behind its owner's back.
    """
    try:
        from .store import HERE as _conduct, _loader
        package = _loader().load_by_path('sw_state_migrate_pipeline_pkg',
                                         _conduct / 'pipeline' / '__init__.py',
                                         package_dir=_conduct / 'pipeline',
                                         register=True, reuse=True)
        return package.plugin_host.plan_path_handover(project)
    except Exception:                            # noqa: BLE001 -- a degraded tree still migrates
        return None


def _hand_over_plan_paths(handover) -> tuple:
    """Hand the `plan_path` step of a record this migration does not own to its owner, and report
    what it answered: `(pending, rewritten, warning)`.

    **No byte of that record is read or written here.** The handover counts the values still
    naming the old directory and repoints them in their owner's own byte contract, under that
    record's own lock; what this step reports is that reading -- and, when no writer was handed in
    or the writer failed, one warning naming what the workspace is like without the step (a
    `plan_path` still naming the old directory is a directory its owner would recreate).
    """
    consequence = ('a plan_path still naming the old directory makes its owner recreate it -- '
                   'consult an agent.')
    if handover is None:
        return 0, 0, ('The record\'s owner was not asked about its plan paths: the record belongs '
                      'to its own plugin, and no writer for it was handed to the migration, so '
                      f'nothing of it was read or written; {consequence}')
    try:
        reading = handover({'from': LEGACY_DIR_NAME, 'to': LEDGER_NAME})
    except (Exception, SystemExit) as failure:
        return 0, 0, (f'The plan paths were not repointed: their owner\'s writer failed '
                      f'({failure}); {consequence}')
    pending = reading.get('pending') if isinstance(reading, dict) else 0
    rewritten = reading.get('rewritten') if isinstance(reading, dict) else 0
    pending = pending if isinstance(pending, int) and not isinstance(pending, bool) and pending >= 0 else 0
    rewritten = (rewritten if isinstance(rewritten, int) and not isinstance(rewritten, bool)
                 and rewritten >= 0 else 0)
    if pending <= rewritten:
        return pending, rewritten, None
    return pending, rewritten, ('The plan paths were only partly repointed: '
                                f'{pending - rewritten} of {pending} value(s) still name the old '
                                f'directory after their owner\'s writer ran; {consequence}')


def _sweep_records_to_lf(record: Path) -> tuple:
    """Put every record file on LF, and hand back `(files changed, files seen)`.

    The bytes are replaced, not re-serialized: a record is written by this tree's one writer, so
    rewriting it through that writer would also reformat whatever a person had edited by hand. CRLF is
    the only ending the 0.1.x writer produced beyond LF, and a JSON text carries no bare CR of its own.
    """
    changed = seen = 0
    for path in sorted(record.rglob('*.json')):
        if not path.is_file():
            continue
        seen += 1
        payload = path.read_bytes()
        if b'\r\n' not in payload:
            continue
        _atomic_write_bytes(path, payload.replace(b'\r\n', b'\n'))
        changed += 1
    return changed, seen


# ── the verb ───────────────────────────────────────────────────────────────

def cmd_migrate(generation: str | None = None, project: str | None = None,
                home: str | None = None) -> None:
    """`migrate [0.1.0]`: move this workspace's records, or say which generations may be named."""
    if not generation:
        print('migrate: name a generation to move this workspace\'s records.')
        for name, label in KNOWN_GENERATIONS:
            print(f'  {name}  {label}')
        print('Run `sw migrate 0.1.0`.')
        return
    known = [name for name, _label in KNOWN_GENERATIONS]
    if generation not in known:
        print(f'Error: unknown generation "{generation}": this tool moves {", ".join(known)} -- '
              f'name one of those, or run `sw migrate` with no generation to see the list. Nothing '
              f'was moved.', file=sys.stderr)
        sys.exit(1)
    root = Path(project).expanduser().resolve() if project else _resolve_project_root(Path.cwd())
    refusal, legacy, record = migration_preconditions(root)
    if refusal is None:
        handover = _plan_path_handover(root)
        legacy.rename(record)
        dead_lock = _clear_dead_lock(record)
        with _ledger_lock(str(root)):
            exclude = _move_exclude_line(root, record)
            attributes = 'rewritten' if repair_layout_file(record, '.gitattributes') else 'unchanged'
            usage = _repair_usage_note(record)
            command = register_driver(root)
            machine = _copy_machine_layer(home)
            pending, rewritten, plan_warning = _hand_over_plan_paths(handover)
            changed, seen = _sweep_records_to_lf(record)
        print(f'Moved: {legacy} -> {record}')
        print(f'Ignore line: {exclude}')
        print(f'Record .gitattributes: {attributes}')
        print(f'Usage note: {usage}')
        print(f'Merge driver: registered (merge.superworker.driver = {command})')
        print(f'Machine layer: {machine}')
        if pending > 0:
            print(f'Plan paths: {pending} value(s) named the old record directory; their owner '
                  f'repointed {rewritten} of them under the record\'s own lock.')
        if plan_warning:
            print(f'  Warning: {plan_warning}', file=sys.stderr)
        print(f'Records on LF: {changed} of {seen} rewritten' if changed
              else f'Records on LF: all {seen} already were')
        if dead_lock:
            print('Lock file: removed the one the old generation left behind')
        print('Re-run `sw doctor` to read the health of the migrated project.')
        return
    if refusal == 'absent':
        print(f'migrate: nothing to move -- {ledger_dir_for(root)} is the record directory, and no '
              f'{legacy.name} is here.')
        return
    print(f'Error: {refusal_sentence(root, refusal)}', file=sys.stderr)
    sys.exit(1)