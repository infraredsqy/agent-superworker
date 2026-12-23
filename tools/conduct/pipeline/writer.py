"""The writing half: `apply` runs what `plan` decided; `settle`, `dispatch`, `advance` are the words.

`settle` is one node's end (plan's closing reading, written down, the whole round behind one
rollback); `dispatch` opens the sessions of the cells a line holds; `advance` is claim + material +
session in one word. Also `_snapshot`, `resolve_spawner`, `spawn_session`, `clean_launch_dir`, and
`_color_insertion` -- the coloring half of a plugin's insertion, which makes a landed node this
line's own work in the same pass that lands it.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from . import insertion, seam
from .store import (_holding_ids, _loader, cycle_policy, find_cycle, ledger_dir, load_signal,
                    load_state, meta_dir, note_session)
from .prompts import (launch_dir, launch_prompt_path, started_marker, write_prompt_file)
from .planner import plan

#: How long a spawn claim may sit before it counts as stale: a spawn takes seconds (the spawner's
#: own ceiling is 300), and a claim left behind by a killed process must not wedge the retry
#: forever. A live claim is removed by `clean_launch_dir` together with the launch directory.
SPAWN_CLAIM_STALE_SECONDS = 30 * 60

#: The one place an argv for `dsh-spawn.ps1` is built. It sits next to the entry scripts rather than
#: inside this package so that the spawner stays reachable without loading the pipeline.
SPAWN_PY = Path(__file__).resolve().parent.parent / 'spawn' / 'conduct_spawn.py'

#: The two spawners and the host's own answer about itself, next to those scripts for the same
#: reason.
HOST_PY = Path(__file__).resolve().parent.parent / 'spawn' / 'host.py'


def _spawner():
    """`conduct_spawn.py`, loaded by path -- the way every other file in this tree is loaded.

    One copy per process (`register` + `reuse`): one dispatch asks this module three times (the call,
    then the session id and the host of its last line), and `spawn/host.py` is asked for the same
    way. Which spawner SCRIPT it runs is not state here -- that arrives as an argument.
    """
    return _loader().load_by_path('conduct_spawn', SPAWN_PY, register=True, reuse=True)


def _host():
    """`spawn/host.py`, loaded by path -- the same copy the entry module asks for."""
    return _loader().load_by_path('conduct_spawn_host', HOST_PY, register=True, reuse=True)


def resolve_spawner(project, cycle_id: str | None, cli_value: str | None = None) -> Path:
    """Which spawner opens this dispatch's session: the most specific answer wins.

    `--spawner` (whatever the caller names this once) > this line's own `spawner` policy
    (`sw config set spawner <dsh|zcode> --cycle <cycle>`, which rides on the line's record) >
    `DSH_CONDUCT_SPAWNER` (this machine) > the host's own answer > `dsh`. A line with no policy and a
    call with no flag fall back to `SPAWNER_SCRIPT` -- an unconfigured line behaves unchanged.
    `SPAWNER_SCRIPT` rather than working out the host now: it is the replaceable seam at the entry
    (the `seam.bind` convention), so a caller that replaces it is still honoured when a line policy
    is absent.
    """
    host = _host()
    if cli_value:
        return host.spawn_path(cli_value)
    if cycle_id:
        cycle = find_cycle(load_state(project), cycle_id)
        word = cycle_policy(cycle).get('spawner') if cycle else None
        if word:
            return host.SPAWN_SCRIPTS[word]
    return seam.spawner_script()


# ── the writer ───────────────────────────────────────────────────────────────

def _snapshot(project: Path, cycle_id: str) -> tuple:
    """Everything an action is allowed to be "progress" on: `(hand, path)`.

    The cycle's hand (which nodes, collectively) and the path it has walked -- in a
    one-node-per-slot pipeline those are the only things a command may move, and a line's own
    record has no third movable cell (a stop writes nothing). One shape for both answers: when the
    line is not on disk the two positions are still there, each answering "nothing" (`None`) -- a
    caller reading by position always reads the same thing, and never the cell of another shape
    whose meaning has shifted.
    """
    state = load_state(project)
    cycle = find_cycle(state, cycle_id)
    if cycle is None:
        return (None, None)
    sigs = tuple((node, (load_signal(project, cycle_id, node) or {}).get('status'))
                 for node in _holding_ids(cycle))
    return (sigs, bool(cycle.get('path')))


#: `_snapshot`'s positions, by name: `progress` reports them under these keys, in this order.
_SNAPSHOT_FIELDS = ('hand', 'path')


def _snapshot_bytes(path: Path) -> bytes | None:
    """One record file's bytes, for the rollback; a missing file is `None` and skipped on restore."""
    try:
        return path.read_bytes()
    except OSError:
        return None


def _children(directory: Path) -> set:
    """The names of one directory's entries, for "what did this round create"; a missing directory
    reads as empty (there was nothing there to create beside)."""
    try:
        return {entry.name for entry in directory.iterdir()}
    except OSError:
        return set()


def _rmdir_with_retry(directory: Path, attempts: int = 4) -> None:
    """One directory tree gone, retried while the disk briefly refuses it (a reader of a file
    inside it still closing).

    A rollback that throws on its first busy reading would stop the restore round and mask the
    error that caused it, so this one primitive exists beside the file removal the tree shares
    (`jsonio.unlink_with_retry`): the shared door answers a plain file, and a directory needs its
    own loop here.
    """
    import shutil
    for attempt in range(attempts):
        try:
            shutil.rmtree(directory)
            return
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.05 * (attempt + 1))


def _restore(project: Path, before: dict) -> list:
    """Put the round's records back the way they were: the two record files by their bytes, and the
    directories this round laid down (node directories, session notes) by removal -- the snapshots
    do not carry them, and left behind they would name nodes no record holds.

    The rollback is a round of its own: every snapshot's restore and every discarded name is
    attempted, each one on its own -- a step that fails is collected and the round goes on, so one
    stuck file cannot leave the transaction standing half-rolled-back. The collected lines are the
    answer: an empty list is a rollback that finished cleanly, and the caller turns a non-empty one
    into the aggregate error (the round's own error stays the cause either way).
    """
    failures = []
    unlink_with_retry = _loader().load_shared('jsonio').unlink_with_retry
    for path, data in before['files'].items():
        if data is None:
            continue                      # the file was not there before: nothing to put back
        try:
            path.write_bytes(data)
        except OSError as e:
            failures.append(f'restore {path}: {e}')
    for directory, names in before['dirs']:
        current = _children(directory)
        for name in current - names:
            target = directory / name
            try:
                if target.is_dir():
                    _rmdir_with_retry(target)
                else:
                    unlink_with_retry(target)
            except OSError as e:
                failures.append(f'discard {target}: {e}')
    return failures


def _applied_transaction(project: Path, action: dict) -> dict:
    """`apply`, with the whole round behind one rollback.

    A settle is a transaction the way its plan reads: the verdict, the graph mark, every insertion
    the seams landed and their coloring are one round, and a failure in the middle must leave no
    half record. The snapshot is taken before anything moves -- the two record files' bytes
    (`state.json`, `ideas.json`), plus the listings of the directories the round may lay down
    (the graph's `nodes/`, the session notes) -- and a failure puts all of it back before the
    error travels on. What the plan promised but never applied (its commands still in hand) is
    not here: this is the writing word's guarantee, not the reader's.

    A rollback that completes cleanly hands the body's error on as it is. When the rollback itself
    could not finish, one aggregate error travels instead, with the body's own error as its cause:
    the reason the transaction rolled back is the error a reader needs first, and a disk failure of
    the rollback must never take its place -- the aggregate names every step that failed so a
    person knows the record is not byte-clean.
    """
    ledger = ledger_dir(project)
    before = {
        'files': {ledger / 'state.json': _snapshot_bytes(ledger / 'state.json'),
                  ledger / 'ideas.json': _snapshot_bytes(ledger / 'ideas.json')},
        'dirs': [(ledger / 'nodes', _children(ledger / 'nodes')),
                 (meta_dir(project) / 'sessions', _children(meta_dir(project) / 'sessions'))],
    }
    try:
        return apply(project, action=action)
    except Exception as error:
        failures = _restore(project, before)
        if failures:
            raise RuntimeError(
                'the round failed, and its rollback did not finish cleanly -- the original '
                'failure is the cause, and these rollback steps failed too:\n'
                + '\n'.join(f'  - {line}' for line in failures)) from error
        raise


def _color_insertion(project: Path, action: dict, node_id: str):
    """The `cycle add` command that colors one landed insertion into the acting line's subgraph.

    A close-time or pick-time plugin puts a node on the graph, and the node is **this line's work
    from the first byte it exists** -- coloring is what makes it schedulable by this line instead of
    leaving it unowned, and there is no second moment it could be done: the landing and the coloring
    are one action, run in one pass. The write goes through the line record's own word (`cycle add`,
    via the command seam), so the state side keeps its one writer; the command is returned so the
    caller can run it in order (and count it), and `None` when the action names no line to color
    into.
    """
    cycle_id = action.get('cycle')
    if not cycle_id:
        return None
    return seam.cmd('cycle', 'add', cycle_id, node_id)


def _claim_pid(body: str) -> int | None:
    """The pid a claim body opens with (`<pid> started <iso>`); None when there is none to read.

    A body without a parseable leading int (an empty read, a hand-touched file) has no liveness to
    check, and the caller falls back to the staleness rule for it -- the pid check is a tightening
    of the takeover rule, never a replacement that needs the pid to exist.
    """
    try:
        pid = int(body.split()[0])
    except (IndexError, ValueError):
        return None
    return pid if pid > 0 else None


def _read_claim_body(claim: Path) -> str:
    """One existing claim's body, as the claim gate reads it.

    Its own door so the failure shapes stay judgeable in one place: a claim that vanished before it
    could be read raises `FileNotFoundError`, and any other read failure raises as it is -- the
    gate answers each in its own way.
    """
    return claim.read_text(encoding='utf-8', errors='replace')


def _claim_spawn(project: Path, cycle_id: str, node_id: str) -> tuple[bool, Path | None]:
    """Claim the right to start this node's session, exclusively.

    Two dispatches of the same node -- a retry racing the in-flight one, a rescue running while the
    first queue row is still alive -- must not both reach the spawner: two sessions would boot onto
    the same node. `O_CREAT | O_EXCL` is the one atomic primitive here; a losing caller gets the
    claim's path and a message. An EXISTING claim is judged by its writer before its age: a live pid
    refuses the dispatch however old the claim looks (a spawn can legitimately run for minutes, so
    mtime alone would take the claim over mid-flight), and only a dead writer falls through to the
    `SPAWN_CLAIM_STALE_SECONDS` takeover.

    The claim is taken under the project's ledger lock, and the cell is re-read on the disk as it
    stands now inside it: a `started` stamp that landed while this call was preparing its material
    is a cell already spoken for -- the same inside-the-lock re-read a settle judges its gates by.
    Nothing else writes these two names while the record lock is held, so the exclusive creation
    below cannot lose a race between two dispatches that both took the lock first; the EEXIST
    reading stays for a claim left behind by a killed process all the same.

    Two takers in the window between an unlink and a rebuild would delete each other's FRESH claim,
    so the unlink is followed by the create itself as the re-check: the replacement is built with
    `O_CREAT | O_EXCL` again, and if it loses -- someone rebuilt the claim between the unlink and the
    open -- the loop re-reads THAT claim's pid and mtime and judges it from the top. Three rounds,
    then give up with the refusal; a caller that really is alone will win one of them, and a caller
    that is not must not win any.

    A claim that cannot be READ fails closed: only a claim that vanished before it could be judged
    (`FileNotFoundError` -- whoever wrote it gave up mid-write) sends the gate around for another
    create; any other read failure keeps the cell spoken for, the rule a dispatching placeholder
    answers by -- a claim nobody can read cannot prove its writer dead, and a transient disk error
    must not open a duplicate session.
    """
    directory = launch_dir(project, cycle_id) / node_id
    directory.mkdir(parents=True, exist_ok=True)
    claim = directory / 'SPAWN.claim'
    marker = started_marker(project, cycle_id, node_id)
    lock = _loader().load_shared('ledgerlock')
    with lock.ledger_lock(ledger_dir(project)):
        # The one re-read under the lock: a session that opened while this call was preparing its
        # material is a cell already spoken for, whatever the dispatch list read outside it said.
        if marker.is_file():
            return False, claim
        for _ in range(3):
            try:
                fd = os.open(claim, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
                    f.write(f'{os.getpid()} started '
                            f'{time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}')
                return True, claim
            except FileExistsError:
                try:
                    body = _read_claim_body(claim)
                except FileNotFoundError:
                    continue          # the claim vanished before it could be judged: create again
                except OSError:
                    return False, claim   # fail closed: unreadable keeps the cell spoken for
                pid = _claim_pid(body)
                if pid is not None and _host().pid_alive(pid):
                    return False, claim
                try:
                    age = time.time() - claim.stat().st_mtime
                except OSError:
                    age = 0.0
                if age <= SPAWN_CLAIM_STALE_SECONDS:
                    return False, claim
                try:
                    claim.unlink()
                except OSError:
                    return False, claim
                # The re-check and the rebuild are one step: the next round creates again with
                # O_CREAT|O_EXCL, which only succeeds once the path is really gone; if another taker
                # rebuilt it first, open raises FileExistsError on the spot, and that round re-reads
                # the new claim's pid and mtime and walks the whole judgement again from the top.
                # Three rounds and it returns with the refusal.
    return False, claim


class SpawnClaimMissing(RuntimeError):
    """A session that opened while its claim could not be written: that cell's own failure.

    The claim (`started` stamp) is what keeps the next dispatch off a cell whose session is already
    out, so success is never handed back without it. A stamp that cannot be written is therefore
    not a warning riding a success -- it is this cell's failure, carrying the session it opened, so
    a person can find the session and write the claim by hand.
    """


def _claim_missing_error(node_id: str, line: str, error: OSError | None) -> SpawnClaimMissing:
    """The refusal of a claim that would not land: it names the session that is out already."""
    session = _spawner().session_id_of(line)
    opened = f'session {session}' if session else 'the session'
    reason = f' ({error})' if error is not None else ''
    return SpawnClaimMissing(
        f'the `started` claim for {node_id[:8]} could not be written{reason}. '
        f'{opened} is out already, but the claim that says so is missing: dispatching this cell '
        f'again would open a second session. Write the claim before anything else.')


class SpawnClaimed(RuntimeError):
    """A dispatch that ran into a spawn already in flight: the double-dispatch gate's own refusal.

    Its own class so `dispatch_cells`' per-cell isolation can let it through: the claim is a
    judgement about THIS call (a second dispatch would boot a second session onto a node whose
    first is still flying), not one cell's answer, so it refuses the call the way it always did
    -- loudly, on stderr, at the caller's own tier.
    """


def spawn_session(project: Path, cycle_id: str, prompt_file: str | None = None,
                  dry_run: bool = False, spawner: Path | None = None) -> str:
    """Open the next session for a node. `prompt_file` is what it will be told to do.

    This is the one place the pipeline starts a session, and `prompt_file` is REQUIRED in practice:
    the spawner on the other end refuses a call without one, because a session with nothing to load
    is not a thing the pipeline has. A `None` here is a caller bug and surfaces as the spawner's own
    loud failure, not as a silent second kind of session.

    The callers are the two spellings of one call: `dispatch <cycle>` (open the sessions of the
    cells a line holds) and `advance` (claim, land the material, open them); both go through
    `dispatch_cells`, and nobody hand-rolls the API calls.

    The call is guarded by a spawn claim (`_claim_spawn`), taken under the project's ledger lock
    with the cell re-read inside it, so a double dispatch -- cron rescue against an in-flight spawn,
    or a cell whose session opened while this call was preparing -- is refused instead of booting
    two sessions onto one node. A successful spawn leaves the claim in place for `clean_launch_dir`
    to remove with the launch directory; a failed one releases it, because the prompt file is
    exactly what a human retries. Only a PIPELINE dispatch is claimed: the prompt must sit in the
    launch directory it belongs to (`meta/launch/<cycle>/<node_id>/prompt.txt`).

    The argv, the ceiling and the wording of a failure live in `conduct_spawn.py` -- this function is
    the pipeline's half of that seam (which spawner, and nothing else). `spawner` is how a caller
    answers "which one" outright; left out, the entry's `SPAWNER_SCRIPT` answers, and that default is
    the host's own (`spawn/host.py`'s `default_spawner`).
    """
    claim = None
    if not dry_run and prompt_file:
        prompt_path = Path(prompt_file)
        node_id = prompt_path.parent.name
        node_dir = launch_dir(project, cycle_id) / node_id
        if prompt_path.parent == node_dir:
            got, claim = _claim_spawn(project, cycle_id, node_id)
            if not got:
                raise SpawnClaimed(
                    f'this node is already spoken for ({claim} or its `started` stamp): a '
                    f'dispatch in flight, or a session already out. A live pid refuses every '
                    f'retry however old the claim looks (only a dead pid falls back to the '
                    f'{SPAWN_CLAIM_STALE_SECONDS // 60}-min staleness rule). A recycled pid can '
                    f'trip this by mistake: if you are sure nothing is running, delete the claim '
                    f'file and dispatch again')
    chosen = Path(spawner) if spawner else seam.spawner_script()
    try:
        line = _spawner().spawn_session(project, cycle_id, prompt_file,
                                        spawner=chosen, dry_run=dry_run)
    except (RuntimeError, ValueError, OSError):
        if claim is not None:
            try:
                claim.unlink()
            except OSError:
                pass
        raise
    if not dry_run:
        _note_run(project, chosen, prompt_file, line)
    return line


def _note_run(project: Path, spawner: Path, prompt_file: str | None, line: str) -> None:
    """Note the session this dispatch just opened, next to the node it will run.

    Best effort, for one reason worth stating: the session is ALREADY RUNNING by the time this
    returns, so a note that cannot be written must not turn a finished dispatch into a failure --
    what it costs is a conversation that is harder to open, not a node that never ran.

    The node id comes from the prompt file's own directory (`meta/launch/<cycle>/<node id>/prompt.txt`,
    the same reading the spawn claim makes), the session id and the host from the spawner's last line
    through `conduct_spawn.py` -- the only place either exists at all. A spawner that is not one of
    the two shipped scripts (a caller's own, a test's stand-in) states no host; the note then takes
    the id's own shape as the answer, which is what a reader would do with it anyway.
    """
    if not prompt_file:
        return
    spawner_module = _spawner()
    session = spawner_module.session_id_of(line)
    if not session:
        return
    try:
        note_session(project, Path(prompt_file).parent.name, 'run', session,
                     host=spawner_module.host_of(spawner))
    except (OSError, ValueError):
        pass


def clean_launch_dir(project: Path, cycle_id: str, node_id: str) -> None:
    """Mark one node's launch dir as taken: its session is running.

    Called ONLY after a successful spawn. The `started` stamp is the CLAIM, and it lands first: a
    session is out already by the time this runs, so a stamp that cannot be written raises
    (`SpawnClaimMissing`) instead of reporting a success the next dispatch would answer with a
    second session -- this cell's failure row names what opened. The removals behind it -- the
    prompt (the session has it) and the spawn claim (that dispatch is over) -- are best effort:
    each runs on its own, and one the disk briefly refuses stays behind as the inert leftover it
    is, never as a fault of a session that opened.

    A failed spawn is the other case: the prompt file is what a human retries by hand, so it has to
    survive -- which is why this runs only on the success path. The directory itself stays as the
    stamp's home and is reaped by `_prune_launch_dirs` once the node leaves the line.
    """
    directory = launch_dir(project, cycle_id) / node_id
    marker = started_marker(project, cycle_id, node_id)
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        # Text under `.superworker/` lands LF on every platform (the records' one byte rule):
        # without the newline named, Windows translates the one `\n` into CRLF.
        marker.write_text(
            f'{os.getpid()} started {time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}\n',
            encoding='utf-8', newline='\n')
    except OSError as e:
        raise SpawnClaimMissing(
            f'the `started` claim for {node_id[:8]} could not be written: {e}') from e
    for name in ('prompt.txt', 'SPAWN.claim'):
        try:
            f = directory / name
            if f.exists():
                f.unlink()
        except OSError:
            pass                  # best effort: a leftover the disk briefly refuses stays inert
    _prune_launch_dirs(project, cycle_id)


def _prune_launch_dirs(project: Path, cycle_id: str) -> None:
    """Drop the launch dirs of the nodes this cycle no longer holds.

    A node whose session is running needs its footprint kept (that is where the stamp lives), so the
    directory outlives the spawn and is reaped here instead. A node leaves the hand on the close
    beat, and the dispatch follows right after it: the moment to sweep is exactly here.
    """
    import shutil
    try:
        cycle = find_cycle(load_state(project), cycle_id)
    except (RuntimeError, ValueError):
        return
    keep = set(_holding_ids(cycle)) if cycle else set()
    try:
        dirs = [d for d in launch_dir(project, cycle_id).iterdir()
                if d.is_dir()]
    except OSError:
        return
    for d in dirs:
        if d.name not in keep:
            shutil.rmtree(d, ignore_errors=True)


def apply(project, cycle_id: str | None = None, action: dict | None = None) -> dict:
    """plan() + carry out the writing half, then enforce the contract invariant.

    The `commands` are RUN HERE and stripped from the returned action. A caller that reads
    `commands` and runs them itself is doing the v1 double-step; the field simply is not there to
    read.

    `action` is for a caller that ALREADY planned (`settle` and `advance` do): handing it in is what
    keeps the executed package the one that was planned -- re-planning here would build a second
    action for the same state, and anything the first plan carried outside `commands` (a multi-node
    dispatch's per-node prompt list, for one) would be planned twice differently.
    """
    project = Path(project).resolve()
    if action is None:
        action = plan(project, cycle_id)
    kind = action['action']
    commands = action.get('commands') or []
    # Built separately by the planner, run first and then dropped from the list (see the marker slot
    # below); popped so it never reaches a caller as something to run.
    add_command = action.pop('add_command', None)
    spec_of = action.pop('spec_of', None)
    # An insertion action may carry SEVERAL nodes (one per source that asked for one). Each has its
    # own `add`, its own text and its own commands; the first one's list already carries the close
    # this they all ride on, so the order a caller sees is the order they run in.
    insertions = [item for item in (action.get('insertions') or []) if isinstance(item, dict)]

    prompts = ([{'node_id': action['node_id'], 'prompt': action['prompt'],
                 'prompt_text': action['prompt_text']}] if action.get('prompt_text')
               else [n for n in (action.get('nodes') or []) if isinstance(n, dict)])
    if prompts:
        # Every dispatch carries one prompt per node in hand; writing them is not conditional on
        # there being commands to run (a multi-node dispatch has none -- the pins already ran).
        # Skip the slot that is already running: the prompt is the "waiting to be opened" stamp, and
        # putting it back says it has not opened yet.
        for item in prompts:
            if not item.get('prompt_text'):
                continue
            if started_marker(project, action['cycle'], item['node_id']).is_file():
                continue
            write_prompt_file(project, action['cycle'], item['node_id'], item['prompt_text'])
    if not commands and add_command is None:
        action['applied'] = False
        return action

    before_state = _snapshot(project, action['cycle'])
    # What runs, in order: one list per insertion (a singular action is one list too). The marker
    # slot is where `add` belongs: the close commands ahead of it have to land first (the dedup
    # judgement reads the graph, and `add`'s uuid is what the rest of the list is written in terms
    # of), so `done` counts what has already run when it fires.
    runs = ([{'commands': list(item.get('commands') or []), 'add': item.get('add_command'),
              'spec_of': item.get('spec_of'), 'spec': item.get('spec_path'),
              'steps': list(item.get('steps') or [])} for item in insertions]
            if insertions else
            [{'commands': list(commands), 'add': add_command, 'spec_of': spec_of,
              'spec': action.get('spec'), 'steps': list(action.get('steps') or [])}])
    # An index loop, not `for cmd in commands`: the marker step REBINDS a run's command list
    # (placeholder substituted), and a `for` would go on iterating the pre-substitution list it
    # captured.
    ran: list = []
    done = 0
    total = sum(len(run['commands']) for run in runs)
    filled_lists: list = []
    for index, run in enumerate(runs):
        cmds = run['commands']
        add = run['add']
        i = 0
        while i < len(cmds):
            cmd = cmds[i]
            try:
                # The marker slot is where `add` belongs: run it there (its stdout carries the uuid
                # the rest of the list is written in terms of), read the uuid, substitute it in.
                if add is not None and insertion.is_add_slot(cmd):
                    try:
                        node_id, cmds = insertion.mint(project, add, run['spec_of'], cmds)
                    except insertion.HalfLandedInsertion as half:
                        # The aftermath of a half-landed insertion: the node is on the graph but
                        # uncolored, so the recovery colors it in anyway -- a landed node is this
                        # line's work, never left to read as unowned (the subgraph would read
                        # finished over work nobody owns). The recovery coloring is tolerance too:
                        # it runs, but its own failure folds into one WARNING line and never
                        # replaces the landing's error this round is already reporting -- a
                        # recovery that threw over it would hide the reason the landing failed.
                        # The landing's own failure still raises.
                        try:
                            recovery = _color_insertion(project, action, half.node_id)
                            if recovery is not None:
                                seam.run(recovery, project)
                        except (Exception, SystemExit) as color_error:   # noqa: BLE001 -- tolerant at runtime
                            print(f'WARNING: coloring landed node {half.node_id[:8]} into cycle '
                                  f'{action.get("cycle")!r} failed: {color_error}',
                                  file=sys.stderr)
                        raise
                    ran.append(insertion.fill_all(list(add), node_id))
                    # The inserted node colors into this line's subgraph: it is this line's work
                    # now, and the write goes through the one writer of the line's record -- the
                    # same `cycle add` word a human spells, run in place. It lands right behind the
                    # add, ahead of the edges, so the node is never an unowned row on the graph.
                    color_cmd = _color_insertion(project, action, node_id)
                    if color_cmd is not None:
                        cmds.append(color_cmd)
                        total += 1
                    # The uuid did not exist when this action was built: the paths it reports and the
                    # steps it shows a reader were written against the placeholder. The action's own
                    # `node_id` is the node the action settles, so the new node is reported in
                    # `inserted_node` instead.
                    action['inserted_node'] = node_id
                    if insertions:
                        # Each insertion reports the node it became, next to the first one's mirror.
                        insertions[index]['node_id'] = node_id
                    if run.get('spec'):
                        run['spec'] = insertion.fill(run['spec'], node_id)
                    if run.get('steps'):
                        run['steps'] = insertion.fill_all(run['steps'], node_id)
                    add = None
                    done += 1
                    continue              # the rebind moved every later command: re-read this slot
                seam.run(cmd, project)
            except RuntimeError as e:
                if done:
                    raise RuntimeError(f'{e}\n(commands {done}/{total} of action {kind!r} '
                                       f'already ran: the state is half-applied, look before '
                                       f'retrying)') from e
                raise
            done += 1
            i += 1
        if add is not None:
            raise RuntimeError(f'action {kind!r} carried an `add` command that never ran: the '
                               f'inserted node cannot be created')
        filled_lists.append(cmds)
    commands = [cmd for cmds in filled_lists for cmd in cmds]
    # The uuid did not exist when this action was built, so the fields a reader is shown were written
    # against the placeholder; they now carry the first insertion's real one (a singular action's only
    # one is its own).
    head = runs[0]
    if action.get('spec'):
        action['spec'] = head['spec']
    if action.get('steps'):
        action['steps'] = head['steps']
    if insertions:
        # An insertion's own `add`, text builder and command list are the writer's half of the
        # mechanism, never the caller's: they are what `apply` just consumed.
        for item, run in zip(insertions, runs):
            item['spec_path'] = run['spec']
            item['steps'] = run['steps']
            for key in ('add_command', 'spec_of', 'commands'):
                item.pop(key, None)
        action['insertions'] = insertions
    after_state = _snapshot(project, action['cycle'])

    if before_state == after_state:
        raise RuntimeError(
            f'contract violation: action {kind!r} ran {len(commands)} command(s) but nothing '
            f'changed (before={before_state}, after={after_state})')
    action['applied'] = True
    action['did'] = [seam.as_text(c) for c in ran + commands]
    action['progress'] = {'before': dict(zip(_SNAPSHOT_FIELDS, before_state)),
                          'after': dict(zip(_SNAPSHOT_FIELDS, after_state))}
    action.pop('commands', None)
    # An open_node is a dispatch in disguise: run the follow-up too, so callers have exactly one
    # shape to handle ("spawn a session with this prompt"). An insertion riding a settle is the
    # other shape: the graph grew a node, no session was opened and the inserted node is not
    # pinned, so the settle answers and stops -- what picks the node up is the next dispatch
    # (`_pick_next` and the ranking), exactly as for any other node.
    if kind == 'open_node':
        follow = apply(project, action['cycle'])
        follow['applied'] = True
        follow['opened_node'] = action.get('node_id')
        follow['did'] = action.get('did', []) + follow.get('did', [])
        # The sentence the open carried rides along: what the caller gets is the re-planned dispatch,
        # and the open_node action itself never reaches him, so anything left there would be read by
        # nobody (for one, "the node named to run is not in the filter set").
        spoken = (action.get('follow') or {}).get('note') or action.get('note')
        if spoken:
            follow['note'] = spoken
        return follow
    return action


def settle(project, cycle_id: str | None = None, node: str | None = None) -> dict:
    """Record one node's end: `plan(after=node)` and the writing half of it, in one call.

    The settle is the whole of a worker's close, and the whole of it: the plan behind it is
    `plan(project, cycle_id, after=node)` -- the same reading `sw plan --after` prints as a
    rehearsal -- and `apply` runs the steps it names (the step into the line's `path`, the graph
    mark, the close-time plugin seam and, on a line the settle drains, the drain seam). It pins
    nothing, lands no prompt and opens nothing, and it writes nothing about the line itself: a
    stop is a gate the line now stands behind (`planner.line_stop_gate`), and the note names the
    one move that clears it.

    The round is one transaction: the record files' bytes and the directories the round may lay
    down are snapshotted before `apply` runs, and a failure in the middle puts all of it back --
    no half record, no node directory naming a node no record holds (`_applied_transaction`).

    `node` is required in practice (a line holding several needs to know which close this is); with
    it absent the plan takes the one node in hand, which is unambiguous only when the line holds
    exactly one.
    """
    project = Path(project).resolve()
    action = plan(project, cycle_id, after=node)
    if action.get('action') != 'settle':
        # `wait` (no ticket yet, or not this line's node) and `ask_user` (the line does not hold it)
        # carry no commands: handing them back as they stand is the honest answer, and writing
        # nothing is what they promise.
        return action
    return _applied_transaction(project, action)


def dispatch_cells(project, cycle_id: str, spawner=None, dry_run: bool | None = None) -> dict:
    """Open one session per cell this line is holding, and nothing else.

    The session half of both `dispatch` and `advance`: every cell in hand whose `started` stamp is
    absent and whose prompt is on disk is handed to the spawner, in the line's own order. A cell
    whose session already ran is skipped (`skipped`), and a cell with no prompt is reported
    (`unprompted`) rather than guessed at -- landing material is the dispatch's own step, and
    `advance` has already run it.

    One cell's refusal is that cell's answer, not the wave's: each hand-over is isolated, and a
    cell whose spawner turns it away is collected into `failures` (`{'node_id', 'error'}` rows,
    present only when there is something to report) while its ready siblings still open. One
    host's refusal does not abort the cells standing ready beside it. The one exception is the
    spawn claim (`SpawnClaimed`): a call that runs into a dispatch already in flight is refused
    whole -- that is the double-dispatch gate, a judgement about THIS call, not one cell's answer.
    A claim that cannot be written after a session opened (`SpawnClaimMissing`) is the other
    reading again: it is that cell's own failure row, naming the session that is out already, and
    the wave carries on without it.

    `dry_run` left as `None` reads `DSH_CONDUCT_SPAWN_DRY_RUN` (the machine-wide drill): the call is
    made and answered, no session opens, and the `started` stamp does not land either.
    """
    project = Path(project).resolve()
    cycle = find_cycle(load_state(project), cycle_id)
    holding = _holding_ids(cycle) if cycle else []
    if dry_run is None:
        # The drill switch reads like every other switch on the chain: trimmed first, a blank value
        # is no value at all (the switch says nothing, so the default answers -- off), then the off
        # words. An outer script injecting the switch with surrounding whitespace no longer turns a
        # plain run into a drill, and an on-word still is one with whitespace around it.
        stated = (os.environ.get('DSH_CONDUCT_SPAWN_DRY_RUN') or '').strip()
        dry_run = bool(stated) and stated not in ('0', 'false', 'False')
    ready, skipped, unprompted = [], [], []
    for node_id in holding:
        if started_marker(project, cycle_id, node_id).is_file():
            skipped.append(node_id)
            continue
        prompt = launch_prompt_path(project, cycle_id, node_id)
        if not prompt.is_file():
            unprompted.append(node_id)
            continue
        ready.append((node_id, prompt))
    receipt = {'spawned': [], 'skipped': skipped, 'unprompted': unprompted}
    if not ready:
        return receipt
    # One answer for the whole dispatch: CLI naming > line policy > env var > the host's own guess.
    chosen = resolve_spawner(project, cycle_id, spawner)
    failures = []
    for node_id, prompt in ready:
        try:
            line = spawn_session(project, cycle_id, str(prompt),
                                 dry_run=dry_run, spawner=chosen)
        except SpawnClaimed:
            raise
        except Exception as exc:     # noqa: BLE001 -- one refusal is that cell's answer, not the wave's
            failures.append({'node_id': node_id, 'error': str(exc)})
            continue
        receipt['spawned'].append(line)
        if not dry_run:
            try:
                clean_launch_dir(project, cycle_id, node_id)
            except SpawnClaimMissing as exc:
                # The session opened; the claim that says so did not land. That cell's failure row,
                # never a second error covering the success beside it -- and the spawn claim stays
                # where it is, so the next dispatch answers to the gate, not to the absent stamp.
                cause = exc.__cause__ if isinstance(exc.__cause__, OSError) else None
                failures.append({'node_id': node_id,
                                 'error': str(_claim_missing_error(node_id, line, cause))})
                continue
    if failures:
        receipt['failures'] = failures
    return receipt


def advance(project, cycle_id: str | None = None, spawner=None,
            dry_run: bool | None = None) -> dict:
    """The composed word: claim, land the material, open the sessions. One call, three moves.

    Every move in it is a word of its own -- `hold`, `dispatch` -- and this is only their order:

      1. **claim**: the plan's `open_node` (the head of the ranking, as many cells as this line has
         free slots for), applied -- the pins land, and `apply` re-plans into the dispatch;
      2. **material**: that dispatch's prompt files, which `apply` writes on the way through;
      3. **session**: `dispatch_cells`, one session per cell in hand.

    Nothing else. It **settles nothing** -- a node whose work ended is recorded by `settle` -- and
    it writes no status, on a node or on the line: a stop is a reading (`line_stop_gate`, or no
    ready node), so there is nothing to write down -- the next `advance` answers the same stop
    until a human clears what stands behind it. The session half is `dispatch_cells`' wave: one
    cell the opener refuses is that cell's answer (`failures` on the receipt), and its ready
    siblings still open.
    """
    project = Path(project).resolve()
    receipt = {'cycle': cycle_id, 'pinned': [], 'plan': None, 'acted': None,
               'spawned': [], 'skipped': [], 'unprompted': []}
    action = plan(project, cycle_id)
    # What this word found and did, kept beside the fresh plan below: a caller reads both -- the
    # action it executed, and the state as it stands after it.
    receipt['acted'] = action
    if action.get('action') == 'open_node':
        # `open_node` names the cells as ids; the dispatch `apply` re-plans into names them as
        # entries (one prompt file each), so the claim is read here, before the re-plan.
        receipt['pinned'] = list(action.get('nodes') or [])
        action = apply(project, cycle_id, action=action)
        receipt['acted'] = action
    cycle_id = action.get('cycle') or cycle_id
    receipt['cycle'] = cycle_id
    if action.get('action') == 'dispatch' and cycle_id:
        # The material first (`apply` writes each cell's prompt and returns the same action); no
        # session is opened by `apply` itself.
        action = apply(project, cycle_id, action=action)
        receipt['acted'] = action
        cells = dispatch_cells(project, cycle_id, spawner=spawner, dry_run=dry_run)
        receipt.update(cells)
    receipt['plan'] = plan(project, cycle_id) if cycle_id else action
    return receipt
