"""`init` and `register`: the one setup act, the four layout files, and the merge driver's two keys.

The records stay out of the project repository, always: `init` writes one line into the repository's
`info/exclude` -- a per-clone file, so no teammate ever sees a line about a directory that does not
exist for them -- and every other command just reads what is on disk. There is no second layout to
switch into: a `.superworker/` the project's git tracks is refused outright, because taking records
back out of a repository's history is a person's decision, and no flag of this action is allowed to
make it for them.

What init writes -- one table (`LAYOUT_FILES`), and everything below derives from it:

    .superworker/.gitignore       `meta/ worktrees/ temp/` -- the tool's own machinery, out of the
                                  project's history
    .superworker/.gitattributes   no EOL conversion on the record files, and the entry-wise merge for
                                  the records that must not be merged line by line (one `*.json`
                                  pattern: a record a plugin keeps needs no edit here)
    .superworker/AGENTS.md        how this directory is to be used. The tool owns it, not the host:
                                  every project that runs sw gets the same discipline, on any harness
    .superworker/config.json      the preset's fields (`state/presets.py`), and only when the file
                                  is absent -- a fresh project is born stating them, decoupled from
                                  the machine's `starter_preset` from that moment on; a person and
                                  `config set` own it afterwards, so a re-run must not wipe out
                                  what they wrote

The first two are the init markers. Every file is written with LF on every platform, and is rewritten
only when its bytes differ from the constant -- so re-running `init` repairs a hand-broken file and
leaves an intact one alone.

The ignore line keeps the ending the file already uses, and another project's lines are left exactly
as they are.

`--own-repo` gives `.superworker/` a repository of its own, which buys local history and -- once it is
given a remote -- the trip between machines. That `git init` is the only git command that writes here,
and it is a setup act by construction: no runtime command ever touches a repository.

The merge driver is two keys in the project's git config, `merge.superworker.name` and
`merge.superworker.driver`; `register` is the door for a project that already has a ledger, and
`init` walks through it too. `migrate` re-registers the same pair through the same writer, because
the attribute the registration answers moved with the directory's name.
"""

import os
import subprocess
import sys
from pathlib import Path

from .store import CONFIG_NAME, LEDGER_NAME, _loader, _resolve_project_root
from .presets import (STARTER_PRESET_NAMES, effective_global_starter_fields,
                      match_starter_preset, starter_fields_body, starter_preset_body)

#: The three pieces of machinery under `.superworker/`. In the committed kind it keeps them out of the
#: project repository; with a repository of its own it keeps them out of that one.
GITIGNORE_BODY = """\
# This tool's own machinery: where dispatch lands, worktrees, the temp files a node produces.
meta/
worktrees/
temp/
"""

#: The patterns are relative to `.superworker/`, so the same file is right in both modes: the committed
#: kind governs `<project>/.superworker/…`, and the own-repo kind governs that repository's root. The
#: one `*.json` pattern covers every record that must not be merged line by line -- the core's own and
#: whatever an installed plugin keeps: a plugin record needs no edit here, and the driver knows it by
#: its shape (`ledger_merge/generic.py`), never by a name.
GITATTRIBUTES_BODY = """\
# The line endings of these files are ours: every record is written with LF, and no machine's
# core.autocrlf has any business rewriting that.
** -text

# Records merge entry-wise, not line by line; the driver lives in tools/conduct/ledger-merge.py,
# and the command is registered in each machine's git config (sw register). One pattern for every
# record, core or plugin -- the driver reads which record a file is off its shape.
*.json merge=superworker
"""

#: `.superworker/`'s own usage note, written by `init` and carried with the project: everyone who runs
#: sw sees the same discipline, with no hook hung on every tool call for it. To change it, ask the
#: user first.
LEDGER_AGENTS_BODY = """\
# .superworker usage note

> This file (`.superworker/AGENTS.md`) must not exceed 100 lines.
> This file is written and maintained by this tool at `init` time. **To change it, ask the user first** -- once they have said "go ahead", then touch it.

This directory is the superworker pipeline's ledger: `ideas.json`, `state.json`, `instructions.json` and
`signals/` are the pipeline's records, and `nodes/<uuid>/` holds the spec and the deliverable of
each slot (DAG node).

- Records are read and written only through `sw` (`sw dag …`, `sw plan`); hand-editing the JSON is forbidden, and so is reading `ideas.json` raw -- use the tool's `dag list` / `plan` output.
- Process artifacts belonging to one slot (probes, raw output, self-check scripts) go in `.superworker/nodes/<uuid>/temp/`, which is temporary and not committed: do not submit them as deliverables.
- Everything else temporary goes in `.tmp/` at the workspace root.
- `meta/`, `worktrees/` and `nodes/<id>/temp/` are kept out of the repository by `.gitignore`; do not move anything from inside them out by hand and commit it.
"""

#: `<project>/.superworker/config.json` as init hands it out: an empty object, LF, no trailing newline --
#: the record writer's own byte rule, so the file `init` lays down and the one `config set` rewrites are
#: the same bytes. A trailing newline here would give this one record two byte readings.
EMPTY_CONFIG_BODY = '{}'

#: The layout files, and the one table they come from: the name, the bytes, and whether the file lands
#: only when it is absent. `.superworker/config.json` is the one file with a rule of its own -- a person
#: edits it, so a re-run leaves it alone; the three constant files are repaired whenever their bytes
#: differ. The writing, the init gate and the migration's one-file repair all derive from here.
LAYOUT_FILES = (
    ('.gitignore', GITIGNORE_BODY, False),
    ('.gitattributes', GITATTRIBUTES_BODY, False),
    ('AGENTS.md', LEDGER_AGENTS_BODY, False),
    (CONFIG_NAME, EMPTY_CONFIG_BODY, True),
)

#: Where `sw` sits in this tool tree: three levels up from `<tools>/conduct/state/` is `<tools>`.
TOOLS = Path(__file__).resolve().parent.parent.parent

#: The merge driver's args, in git's own order, spelled once: the command string and the reader that
#: judges it are built from it, so a change of order cannot leave the two describing different lines.
MERGE_DRIVER_ARGS = '%O %A %B %P'

#: The attribute value the record files carry, and the two config keys that name its driver. One home
#: each: the layout template above, the registration below and `doctor` all read them from here.
MERGE_ATTRIBUTE = 'superworker'
MERGE_NAME_KEY = f'merge.{MERGE_ATTRIBUTE}.name'
MERGE_DRIVER_KEY = f'merge.{MERGE_ATTRIBUTE}.driver'
MERGE_NAME_TEXT = f'{MERGE_ATTRIBUTE} ledger three-way merge'

#: The command registered into `merge.superworker.driver` on a machine where `sw` is on PATH.
DRIVER_ON_PATH = f'sw merge-ledger {MERGE_DRIVER_ARGS}'


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    """Land one layout file whole: the write is `tools/shared/jsonio.py`'s, the same landing a record
    gets (temp file in the target's directory, fsync, a replace that tolerates a live reader)."""
    _loader().load_shared('jsonio').atomic_write_bytes(path, payload)


def write_layout_files(ledger, *, force: bool = False, config_body: bytes | None = None) -> list:
    """Land the layout files from the one table, and hand back the names this run wrote.

    The three constant files are written whenever their bytes differ, so a re-run repairs what was
    broken and leaves what is intact alone; `config.json` lands only when it is absent (or `force` was
    asked for), because it is a file humans and agents write into. `config_body` is the document a
    fresh (or force-reset) `config.json` lands with -- `init` hands in the starter preset's fields, so
    a workspace is born with them stated and stays decoupled from the machine's default afterwards;
    absent, the table's own empty object lands. Every file is LF: the body constants carry LF, and
    the landing is binary, so no platform translates it.
    """
    ledger = Path(ledger)
    written = []
    for name, body, only_when_absent in LAYOUT_FILES:
        path = ledger / name
        payload = (config_body if name == CONFIG_NAME and config_body is not None
                   else body.encode('utf-8'))
        if only_when_absent:
            if not force and path.is_file():
                continue
        elif path.is_file() and path.read_bytes() == payload:
            continue
        _atomic_write_bytes(path, payload)
        written.append(name)
    return written


def repair_layout_file(ledger, name: str) -> bool:
    """Bring one constant layout file's bytes current: True when this run wrote it.

    The same rule `write_layout_files` applies to the whole table, for the one file `migrate` needs:
    the record directory's `.gitattributes`, whose driver attribute moves with the rename. The body
    constant is the only spelling of the new attribute there is, and the file `config.json` is not
    repairable (`only_when_absent`) — asking for it answers False.
    """
    for entry_name, body, only_when_absent in LAYOUT_FILES:
        if entry_name != name:
            continue
        if only_when_absent:
            return False
        path = Path(ledger) / name
        payload = body.encode('utf-8')
        if path.is_file() and path.read_bytes() == payload:
            return False
        _atomic_write_bytes(path, payload)
        return True
    return False


# ── the starter preset a fresh config.json carries ──────────────────────────

def starter_landing_for(preset: str | None = None) -> tuple:
    """The starter configuration this init lands: the named preset when `--preset` was passed, else
    the machine's actual effective global starter fields (which may be a built-in preset or custom).

    The answer is `(name, body)`: `name` is the landing's own reading -- the preset whose whole
    field table lands, or the word `custom` when the machine's effective fields match no table --
    and `body` is the document in the record writers' byte rule. A named preset that is not one of
    the two is a caller's mistake and is refused on the spot (the word's own parser narrows it to
    the two already; this gate is the engine's half of the same rule).
    """
    if preset is not None:
        if preset not in STARTER_PRESET_NAMES:
            raise TypeError(f'unknown starter preset {preset!r}: the presets are '
                            f'{", ".join(STARTER_PRESET_NAMES)}')
        return preset, starter_preset_body(preset)
    fields = effective_global_starter_fields()
    return match_starter_preset(fields) or 'custom', starter_fields_body(fields)


# ── the exclude line ─────────────────────────────────────────────────────────

def split_exclude_lines(text: str) -> list:
    """The exclude text as `(line, its own ending)` pairs.

    Each line keeps the ending it arrived with -- `\\r\\n`, `\\n`, a lone `\\r`, or none on the last
    line -- so a write never half-normalizes a file it did not author.
    """
    lines = []
    index = 0
    while index < len(text):
        end = index
        while end < len(text) and text[end] not in '\r\n':
            end += 1
        if end < len(text) and text[end] == '\r' and text[end + 1:end + 2] == '\n':
            lines.append((text[index:end], '\r\n'))
            index = end + 2
        elif end < len(text):
            lines.append((text[index:end], text[end]))
            index = end + 1
        else:
            lines.append((text[index:end], ''))
            index = end
    return lines


def with_exclude_line(text: str, line: str, keep: bool) -> tuple:
    """Put this project's line into the exclude text (`keep`), or take it out; say whether it was there.

    Exactly one line per project root: a duplicate of this project's line is dropped, and a line
    spelling the same project root is replaced in place, so a repeated write never leaves two lines
    behind. Lines belonging to **other** project roots are left exactly as they are -- taking one away
    would silently un-ignore another project's records. A line this run adds takes the ending the file
    already shares, and LF otherwise.
    """
    out, had, placed = [], False, False
    for current, ending in split_exclude_lines(text):
        if current.strip() == line:
            had = True
            if keep and not placed:
                out.append((line, ending))
                placed = True
            continue
        out.append((current, ending))
    if keep and not placed:
        shared = out[0][1] if out else '\n'
        endings = {ending for _current, ending in out}
        out.append((line, shared if len(endings) == 1 and shared else '\n'))
    if not out:
        return '', had
    pieces = []
    for index, (current, ending) in enumerate(out):
        if ending == '' and index < len(out) - 1:
            ending = '\n'                      # only the last line may end without an ending
        pieces.append(current + ending)
    return ''.join(pieces), had


def read_exclude_text(path) -> str | None:
    """The exclude file's text, or None when the file is not there.

    The reader is strict: bytes that are not valid UTF-8 raise rather than decode leniently, because
    rewriting such a file from a replacement-character reading would destroy lines this tool did not
    write. Any other read failure raises too — folding it to an empty file would drop every other
    project's line.
    """
    path = Path(path)
    if not path.exists():
        return None
    return path.read_bytes().decode('utf-8')


def resolve_exclude_path(project) -> Path | None:
    """This project's repository ignore list (`info/exclude`), or None when there is none to write.

    None when this is not a git project, or when git is not at hand: that kind of project has
    nowhere to be swept into, so the ignore line has nothing to say there either.
    """
    if _git(project, 'rev-parse', '--git-dir').returncode != 0:
        return None
    common = _git(project, 'rev-parse', '--git-common-dir').stdout.strip()
    if not common:
        return None
    gitdir = Path(common)
    if not gitdir.is_absolute():
        gitdir = (Path(project) / gitdir).resolve()
    return gitdir / 'info' / 'exclude'


def exclude_line_for(project, dir_name: str | None = None) -> str | None:
    """The line one directory name gets for this project, or None when git will not say where it sits.

    Anchored at the repository root, so several record directories in one repository each get their
    own. The directory name is a parameter because `migrate` asks for the old name's line -- the one
    it has to take out -- through the same probe that writes the new name's.
    """
    name = dir_name if dir_name is not None else LEDGER_NAME
    if _git(project, 'rev-parse', '--git-dir').returncode != 0:
        return None
    shown = _git(project, 'rev-parse', '--show-prefix')
    if shown.returncode != 0:
        return None
    prefix = shown.stdout.strip().replace('\\', '/').strip('/')
    return f'/{name}/' if prefix == '' else f'/{prefix}/{name}/'


def _write_exclude(path: Path, line: str) -> str:
    """Plant this project's line in `info/exclude`, and return one sentence saying what was done."""
    try:
        current = read_exclude_text(path)
    except (OSError, UnicodeDecodeError) as failure:
        return (f'Warning: {path} was found but could not be read ({failure}), so rewriting it could '
                f'drop another project\'s line; nothing was written.')
    next_text, had = with_exclude_line(current or '', line, True)
    if next_text == (current or ''):
        return f'wrote into {path}: {line}'
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_bytes(path, next_text.encode('utf-8'))
    return f'wrote into {path}: {line}' + (' (replaced the old pattern)' if had else '')


# ── the merge driver ────────────────────────────────────────────────────────

def driver_command() -> str:
    """The command registered into `merge.superworker.driver`.

    `sw` on PATH is preferred: that command carries no absolute path, so moving the checkout elsewhere
    or switching machines keeps the line already registered in the project valid, with no per-project
    redo. When `sw` is not on PATH yet, fall back to the absolute form and ask a human to fix PATH --
    after that, one more `sw register` makes the registered line location-independent.
    """
    for entry in os.environ.get('PATH', '').split(os.pathsep):
        if entry and (Path(entry) / 'sw').is_file():
            return DRIVER_ON_PATH
    return (f'"{sys.executable}" -X utf8 "{TOOLS / "bin" / "sw.py"}" '
            f'merge-ledger {MERGE_DRIVER_ARGS}')


def register_driver(project: Path) -> str:
    """Register one project's merge driver, and return the command that was registered."""
    command = driver_command()
    _git(project, 'config', MERGE_NAME_KEY, MERGE_NAME_TEXT)
    _git(project, 'config', MERGE_DRIVER_KEY, command)
    return command


def registered_driver(project) -> str:
    """The driver string this project's git config holds, or '' when nothing is registered."""
    result = _git(project, 'config', '--local', '--get', MERGE_DRIVER_KEY)
    return result.stdout.strip() if result.returncode == 0 else ''


def cmd_register(project: str | None = None) -> None:
    """`register`: register the merge driver, and print the command that was registered.

    `init` already does this along the way; the verb is here so that a project already init-ed can
    top the driver up on its own (re-running it once is enough after a new machine or a new
    checkout location), and so that `sw register` has something to forward to.
    """
    root = Path(project).expanduser().resolve() if project else _resolve_project_root(Path.cwd())
    print(register_driver(root))


def _git(project: Path, *args: str) -> subprocess.CompletedProcess:
    """`tools/shared/gitcmd.py`: the tree's one way of asking git (cwd, decoding, no-raise all live there)."""
    return _loader().load_shared('gitcmd').git(project, *args)


def tracked_record_sentence(project) -> str | None:
    """The one sentence for a record directory the project's git tracks, or `None`.

    This is the one gate `init` refuses on: the records belong to the machine that runs the
    pipeline, and taking them back out of a repository's history is a person's decision -- so the
    sentence hands the job to an agent instead of naming git's own commands, and `init` lands no
    byte. A git that cannot be asked (no checkout here, git missing) is not this gate: there is
    nothing to track with, and the doctor's tracked cell names the state where one appears.
    """
    root = Path(project)
    ledger = _loader().load_shared('ledger').ledger_dir_for(root)
    listing = _git(root, 'ls-files', '--', LEDGER_NAME)
    if listing.returncode == 0 and listing.stdout.strip():
        return (f'{ledger} is tracked by this project\'s git: the records belong to the machine '
                f'that runs the pipeline, and taking them back out of the repository\'s history '
                f'is not this tool\'s call -- consult an agent. Nothing was written.')
    return None


def cmd_init(project: str | None = None, own_repo: bool = True, preset: str | None = None) -> None:
    """Lay `.superworker/` out as a usable evidence directory, and keep it out of the project's
    repository.

    Idempotent: the three constant files are rewritten from their constants only when their bytes
    differ, the settings file is left alone once it is there -- a fresh one carries the starter
    preset's fields (`--preset code|general`, else the machine's `starter_preset` setting) -- and
    the ignore line is planted (a repeated write never leaves two lines behind). Re-running on an
    already init-ed project has no side effect. A record directory the project's git tracks is the
    one refusal: it stops `init` before a byte lands.
    """
    root = Path(project).expanduser().resolve() if project else _resolve_project_root(Path.cwd())
    sentence = tracked_record_sentence(root)
    if sentence is not None:
        print(f'Error: {sentence}', file=sys.stderr)
        sys.exit(1)
    ledger = _loader().load_shared('ledger').ledger_dir_for(root)
    ledger.mkdir(parents=True, exist_ok=True)
    landing_name, config_body = starter_landing_for(preset)
    written = write_layout_files(ledger, config_body=config_body)
    config_file = ledger / CONFIG_NAME

    print(f'Ledger: {ledger}')
    print(f'Layout files: {"wrote " + ", ".join(written) if written else "all current, nothing written"}')
    if CONFIG_NAME in written:
        print(f'Config file: {config_file} (written with the {landing_name} starter preset; '
              f'`sw config set` is how to change one)')
        print(f'Starter preset: {landing_name} (landed into config.json; later changes of the '
              f'global starter preset never reach back)')
    else:
        print(f'Config file: {config_file} (already there, left alone; '
              f'`sw config set` is how to change one)')
        print('Starter preset: not landed (config.json was already there — re-init and global '
              'starter-preset changes never overwrite it)')

    exclude_path = resolve_exclude_path(root)
    line = exclude_line_for(root)
    if exclude_path is None or line is None:
        print('This project is not a git checkout: there is no ignore line to speak of, and the '
              'whole pull / push story does not apply either.')
    else:
        print(_write_exclude(exclude_path, line))

    if own_repo and not (ledger / '.git').exists():
        done = _git(ledger, 'init', '--quiet')
        if done.returncode == 0:
            print(f'Gave {ledger} a repository of its own: local history starts here, and once a '
                  f'remote is attached to it, it can travel to another machine on its own.')
        else:
            print(f'Warning: `git init` failed: {done.stderr.strip()}', file=sys.stderr)
    elif own_repo:
        print(f'{ledger} already has a repository of its own; it was left alone.')

    print('A reminder: `.superworker/` is ignored, so `git clean -xdf` deletes it, history and '
          'all. Attaching a remote is the only way to get it back.')

    if _git(root, 'rev-parse', '--git-dir').returncode == 0:
        command = register_driver(root)
        print(f'Merge driver registered: {MERGE_DRIVER_KEY} = {command}')
        if not command.startswith('sw '):
            print('  Note: `sw` is not on PATH yet, so the absolute form was registered instead. '
                  'Put its bin directory on PATH, run `sw register` once more, and this line '
                  'becomes location-independent.')
