#!/usr/bin/env python3
"""Manage a dependency graph (DAG) of project ideas/plugins.

The verbs, their flags and their values are this file's parser: `dag-manage.py --help` and
`dag-manage.py help` print them.

Weight:
    A node's weight governs "who does this leg", orthogonal to mode (which governs whether the loop
    runs and whether the close stops): a `light` node is implemented by the conductor itself, which
    only dispatches the review out; `standard` takes the standard path (dispatch Execute).

        add --weight light                        too light to be worth dispatching an executor
        update <uuid> --weight light|standard     change it; writing standard back drops the key

    **Not writing this key means standard**: old graphs and old machines need no migration, and only
    a node that really was given light lands the key.

Approval:
    A node may carry the moment a human approved what it delivered, and that moment belongs to ONE
    delivery: it counts only at or after the node's own completion moment (see `delivery_approved`).
    Delivering the node again pushes the completion moment past it, so the old approval lapses by
    itself -- nothing here has to be deleted, and no caller has to remember to clean it up.

        approve <uuid> [--at <moment>]   record the approval; the moment defaults to now, and
                                         repeating the call moves it to the new one

Ownership:
    Which line owns which node lives in the cycle book (`state.json`): a line's `nodes` subgraph is
    the set it schedules from, and only work colored into some line ever runs. This tool reads that
    record for `list` / `info` (marking what no line owns as `unassigned`) and writes it for
    `add --cycle` (a node colored in at birth; with `--from-file`, the whole batch into one line),
    `split` (a replaced node's slot passes to the whole batch) and `rm` (the removed id leaves
    every subgraph, roster and `path` step that named it -- with the graph write, as one
    transaction). The readings are the conduct side's own (`conduct/state/cycles.py`), borrowed, so
    the two tools cannot disagree about who owns what.

    Node-level tags are retired: the graph record carries no filter vocabulary, and ownership is the
    subgraph above. A `tags` key an older tool left on a node record is an unknown cell -- the
    readers here skip it, no verb of this tool writes it, and a batch row carrying it is refused as
    the typo it is.
"""

import argparse
import contextlib
import importlib.util
import json
import os
import shutil
import sys
import types
import uuid as uuid_mod
from datetime import datetime
from pathlib import Path


# ═══════════════════════════════════════════════════════════════════════════════
#  Paths & Constants
# ═══════════════════════════════════════════════════════════════════════════════

# Bootstrap: the loader is fetched by path too, so every file has to carry this paragraph itself
# (see `shared/loader.py`).
HERE = Path(__file__).resolve().parent
SHARED = HERE.parent / 'shared'

_LOADER = None


def _loader():
    """`tools/shared/loader.py`: the one loader, for the modules this tree keeps outside `shared/`."""
    global _LOADER
    if _LOADER is None:
        spec = importlib.util.spec_from_file_location('sw_shared_loader', SHARED / 'loader.py')
        _LOADER = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_LOADER)
    return _LOADER


def _ledger():
    """`tools/shared/ledger.py`: where `.superworker/` lands, the worktree-to-main-tree rule, the init gate
    -- one source."""
    return _loader().load_shared('ledger')

# One directory per project: `.superworker/` holds the graph, each node's own text (`spec.md`, reports), and
# the cycle book the conduct side keeps. A project either commits it or keeps it to itself -- the
# tool does not care which. The pipeline's plumbing (launch prompts, worktree, a node's temp files)
# sits under `.superworker/meta/`, `.superworker/worktrees/` and `.superworker/nodes/<id>/temp/`, all three ignored by
# `.superworker/.gitignore`.
#
# A `.superworker/` the tool created by itself, never init'ed, is the one state that must stay unreachable:
# the lock's `mkdir` would otherwise leave a directory that is neither tracked nor ignored for the
# next `git add -A` to sweep up. `_require_initialized` closes that door, and the judgement behind it
# (the two markers, and the sentence a refused write is told) is `tools/shared/ledger.py`'s.


def _resolve_project_root(cwd: Path) -> Path:
    """cwd is the root; the one exception: when cwd is a linked worktree's checkout root, go back to
    the main tree (the rule lives in the ledger)."""
    return _ledger().resolve_project_root(cwd)


#: Which project this module points at right now: `configure()` fixes it once, and the CLI resolves
#: it from cwd once in `main()`. Importing this file binds no project -- the caller says which one.
LEDGER_DIR = None
DATA_DIR = None
NODES_DIR = None
IDEAS_JSON = None
STATE_JSON = None


def configure(project_root) -> None:
    """Pin the ledger to one project: `<root>/.superworker/`, with its `nodes/`, `ideas.json` and
    `state.json` under it.

    This is the door paths enter this module through: the CLI calls it once from cwd inside `main()`,
    and in-process callers name the project themselves.
    """
    global LEDGER_DIR, DATA_DIR, NODES_DIR, IDEAS_JSON, STATE_JSON
    LEDGER_DIR = _ledger().ledger_dir_for(project_root)
    DATA_DIR = LEDGER_DIR
    NODES_DIR = _ledger().nodes_dir_of(DATA_DIR)
    IDEAS_JSON = DATA_DIR / 'ideas.json'
    STATE_JSON = DATA_DIR / 'state.json'


def _project_root() -> Path:
    """One level above the ledger: the `<root>` of `<root>/.superworker`; a note's landing place is computed
    from it."""
    return LEDGER_DIR.parent


def _require_configured() -> None:
    """Say it plainly when nothing was named: which project's records to read is the caller's word."""
    if IDEAS_JSON is None:
        print('Error: this module points at no project yet; call configure(project root) first.',
              file=sys.stderr)
        sys.exit(1)


#: Where the Node spec lands: `pipeline/nodes.py` computes it in one place, and this tool takes it
#: from there.
CONDUCT_IMPL = HERE.parent / 'conduct' / 'pipeline'


def _spec_path(uid: str) -> str:
    """`<root>/.superworker/nodes/<uid>/spec.md`, whose landing place is given by `nodes.node_spec_path`.

    This path is computed in one place only: what `add` reports, what `open` prints, and where the
    pipeline writes the spec are all this same value. That package is loaded by path under a name of
    its own (`pf_dag_pipeline`), so another copy loaded in the same process does not disturb this
    one.
    """
    pkg_dir = CONDUCT_IMPL
    pkg = _loader().load_by_path('pf_dag_pipeline', pkg_dir / '__init__.py',
                                 package_dir=pkg_dir, register=True, reuse=True)
    return pkg.nodes.node_spec_path(_project_root(), uid)


def _session_note():
    """`tools/shared/session-note.py` -- one module for every caller in this process.

    The conduct side writes every run's id to the same file; this side writes the discussion a node
    was born in, and reads both back for `info`.
    """
    return _loader().load_shared('session-note')


# ── the session note: best effort, both ways ──────────────────────────────────
# The note is plumbing: failing to write it or to remove it warns on one line, and the change
# already landed on the graph is not rolled back for it. The node is the real thing, and the note
# can be rebuilt by hand from the session at hand.

def _note_session(node_id: str, session: str) -> None:
    """Note the session this node was born in -- best effort, and never in the way.

    It is the discussion the node was routed in, which is what makes "is this the user's own words,
    or did the spec drift" answerable later. Failure to write it must not undo an `add`: the node is
    the point, and the note is plumbing that can be rebuilt by hand.
    """
    try:
        _session_note().append(_project_root(), node_id, 'discussion', session)
    except (OSError, ValueError) as e:
        print(f'Warning: the session note for {node_id} was not written: {e}', file=sys.stderr)


def _forget_session(node_id: str) -> None:
    """Forget a node's note after `rm` took the node off the graph -- same best effort as writing one.

    The node is already gone by the time this runs, so the command has done what the caller asked;
    a note this module cannot remove is a stray file, and failing over it would turn a completed
    removal into a failed command.
    """
    try:
        _session_note().drop(_project_root(), node_id)
    except (OSError, ValueError) as e:
        print(f'Warning: the session note for {node_id} was not removed: {e}', file=sys.stderr)


# ── the line account (`state.json`): borrowed readings, one write ────────────
# Ownership of a node lives in the cycle book: a line's `nodes` set (its subgraph) and its
# `holding` claims are what "this work belongs to that line" means, so three verbs of this tool
# read that record (`list` / `info` mark what no line owns; `add --cycle` and `split` write it).
# The readings are never re-spelled here: `conduct/state/cycles.py` owns them (`cycle_nodes_of`,
# `color_conflict`, `assigned_node_ids`, `_set_nodes`) and is borrowed the way
# `pipeline/store.py` borrows it -- by path, under a package name of this tool's own, so
# `cycles.py`'s own `from .store import ...` resolves. The write is this tool's one hand on the
# record: it lands as `jsonio` writes every record (the state side's own format, unsorted), with
# the seconds-shape moment the state records carry.

_STATE_DIR = HERE.parent / 'conduct' / 'state'
_STATE_PKG = 'sw_dag_state_source'
_STATE_SIDE = {}


def _state_side() -> tuple:
    """(`conduct/state/store.py`, `conduct/state/cycles.py`), loaded by path, one copy per process.

    The store file has to be in place first: `cycles.py` opens with `from .store import ...`, and
    a registered package with its own `__path__` is what makes that resolve (the same dance
    `pipeline/store.py` does for the same reason).
    """
    if not _STATE_SIDE:
        loader = _loader()
        if _STATE_PKG not in sys.modules:
            package = types.ModuleType(_STATE_PKG)
            package.__path__ = [str(_STATE_DIR)]
            sys.modules[_STATE_PKG] = package
        _STATE_SIDE['store'] = loader.load_by_path(f'{_STATE_PKG}.store', _STATE_DIR / 'store.py',
                                                   register=True, reuse=True)
        _STATE_SIDE['cycles'] = loader.load_by_path(f'{_STATE_PKG}.cycles', _STATE_DIR / 'cycles.py',
                                                    register=True, reuse=True)
    return _STATE_SIDE['store'], _STATE_SIDE['cycles']


def _knobs():
    """`conduct/state/knobs.py` -- the settings chain's own table and its gate, loaded by path
    under the state side's package name (the same dance `_state_side` does; the store file has
    to be in place first, because knobs opens with `from .store import ...`)."""
    _state_side()
    if 'knobs' not in _STATE_SIDE:
        _STATE_SIDE['knobs'] = _loader().load_by_path(f'{_STATE_PKG}.knobs',
                                                      _STATE_DIR / 'knobs.py',
                                                      register=True, reuse=True)
    return _STATE_SIDE['knobs']


def _read_state() -> dict:
    """The line account, read the one way the whole tree reads it: the whole document, its `cycles`
    table normalized in place; an absent file is an empty account.

    The reading is `state/store.py`'s `_normalize_state`, borrowed -- a record that cannot be read
    ends the command, never silently as "no lines".
    """
    jsonio = _loader().load_shared('jsonio')
    _require_configured()
    store, _cycles = _state_side()
    try:
        data = jsonio.read_json_strict(STATE_JSON, 'state.json')
        return store._normalize_state(data, refuse=False)
    except jsonio.JsonReadError as e:
        print(f'Error: {e}', file=sys.stderr)
        sys.exit(1)
    except ValueError as e:
        print(f'Error: {e}', file=sys.stderr)
        sys.exit(1)


def _write_state(data: dict) -> None:
    """Land the line account: the state side's own write (`jsonio`, no key sorting), one call."""
    _loader().load_shared('jsonio').atomic_write_json(STATE_JSON, data)


def _state_now() -> str:
    """The moment a state record is written with: the seconds shape the state side uses."""
    return _loader().load_shared('clock').now_seconds()


def _assigned_ids(state: dict) -> set:
    """Every node id some line has a claim on -- colored into a subgraph or held right now.

    The one membership reading (`state/cycles.py`'s `assigned_node_ids`): a node outside this set
    and not delivered is `unassigned`.
    """
    _store, cycles = _state_side()
    return cycles.assigned_node_ids(state.get('cycles', []))


def _held_ids(state: dict) -> set:
    """Every node id some line holds right now -- the claim, read through the state side's own
    reader (`cycles._holding_ids`). The listing prints it because a node's persisted status cannot
    say it: a claimed node is still `todo` on the graph, and "is somebody already on this" is the
    one thing a reader must not get wrong."""
    _store, cycles = _state_side()
    held = set()
    for record in state.get('cycles', []):
        held.update(cycles._holding_ids(record))
    return held


def _split_coloring_of(state: dict, node_id: str) -> tuple:
    """One node's standing in the line account, as a replacement reads it before changing anything:
    the lines holding it right now, and the lines whose `path` already walked it. The two readings
    come off the same readers every other consumer uses, so a split refuses exactly what the rest
    of the engine reads as "started"."""
    _store, cycles = _state_side()
    cycles_list = state.get('cycles', [])
    holding = [c.get('id') or '' for c in cycles_list
               if node_id in cycles._holding_ids(c)]
    walked = [c.get('id') or '' for c in cycles_list
              if any((step or {}).get('node') == node_id for step in (c.get('path') or []))]
    return holding, walked


def _swap_colored_node(state: dict, old_id: str, new_ids: list) -> list:
    """Swap one node id for the batch that replaced it, in the subgraph of every line that colored
    it in: the batch lands where the old id stood (the order the line already had is kept), and
    nothing else about the line moves. Hands back the ids of the lines it changed -- the caller
    writes the record when that list is not empty, so the swap and its own change are one landing."""
    _store, cycles = _state_side()
    changed = []
    for record in state.get('cycles', []):
        colored = cycles.cycle_nodes_of(record)
        if old_id not in colored:
            continue
        replacement = []
        for colored_id in colored:
            if colored_id == old_id:
                replacement.extend(new_ids)
            else:
                replacement.append(colored_id)
        cycles._set_nodes(record, replacement)
        record['updated_at'] = _state_now()
        changed.append(record.get('id') or '')
    return changed


def _color_into(cycle_id: str, node_id: str, row: dict) -> None:
    """The birth coloring behind `add --cycle`: color one fresh node into a line's subgraph.

    The same gates every coloring passes (`color_conflict`; a delivered node refuses every door),
    read off the same borrowed readings. The graph write has already landed by the time this runs,
    so a refused coloring leaves the node on the graph, plainly `unassigned`, to be taken in later
    with `cycle add`.
    """
    _store, cycles = _state_side()
    state = _read_state()
    record = next((c for c in state.get('cycles', []) if c.get('id') == cycle_id), None)
    if record is None:
        print(f'Error: cycle "{cycle_id}" not found in state.json', file=sys.stderr)
        sys.exit(2)
    if (row.get('status') or 'todo') == 'completed':
        print(f'Error: node "{node_id[:8]}" is already delivered; coloring is for work, and a '
              f'delivered node cannot enter cycle "{cycle_id}"\'s subgraph.', file=sys.stderr)
        sys.exit(1)
    hit = cycles.color_conflict(state['cycles'], cycle_id, node_id)
    if hit is not None:
        how, other = hit
        if how == 'colored':
            print(f'Error: node "{node_id[:8]}" is already colored into cycle "{other}" -- '
                  f'one unfinished node belongs to one cycle at a time. '
                  f'Run it there, or take it in there first.', file=sys.stderr)
        else:
            print(f'Error: node "{node_id[:8]}" is already held by cycle "{other}" -- '
                  f'one node belongs to one cycle at a time. '
                  f'Close it there first, or pick another node.', file=sys.stderr)
        sys.exit(1)
    cycles._set_nodes(record, cycles.cycle_nodes_of(record) + [node_id])
    record['updated_at'] = _state_now()
    _write_state(state)


#: A node's status has only three words, and these three are what goes out: `todo` in play and not
#: delivered, `shelved` out of play waiting for a human, `completed` delivered. A word outside the
#: vocabulary is read exactly as it stands; this never guesses a word for it.
#: "Being run by a cycle" is not a status (such a node is still `todo`) -- it lives in state.json's
#: holding relation.
VALID_STATUSES = {'todo', 'shelved', 'completed'}
# A blocked node is never recommended and never "ready": `shelved` is out of play until a human
# puts it back in (the round ran and the verdict was no, or it was shelved on purpose).
# It comes back with `status <uuid> todo`.
BLOCKED_STATUSES = {'shelved'}
#: Three tiers of node execution mode, from "the human is in it a lot" to "the human is barely in
#: it":
#:   manual      -- no execute→review→fix loop; it is a discussion slot: the owner proposes, the AI
#:                   proposes, it is rejected, propose again.
#:   checkpoint  -- the loop runs as usual, but the close stops and waits for the owner to say
#:                   "continue" before the next node opens.
#:   auto        -- the loop runs as usual, and the close opens the next node itself (no human gate;
#:                   only a stuck run or a conflicting requirement is reported to the owner).
VALID_MODES = {'manual', 'checkpoint', 'auto'}
DEFAULT_MODE = 'auto'
#: Node weight, two tiers, orthogonal to mode: mode governs whether it stops, this governs who does
#: it. **Not writing the key means standard**, so only light ever lands the key.
VALID_WEIGHTS = ('light', 'standard')
DEFAULT_WEIGHT = 'standard'
# Node-level tags are retired: the graph record carries no filter vocabulary, and ownership is the
# line's explicit subgraph (`state.json`, the cycle book -- see the Ownership block in the module
# docstring). A node record written by an older tool may still carry a `tags` key: the readers here
# take the cells they know and skip the rest, so the key reads as unknown -- never refused, never
# migrated, and no verb of this tool writes it again.


# ═══════════════════════════════════════════════════════════════════════════════
#  Low-level helpers
# ═══════════════════════════════════════════════════════════════════════════════

def _ensure_dirs() -> None:
    """Create data directories if they do not exist."""
    NODES_DIR.mkdir(parents=True, exist_ok=True)


def _now() -> str:
    """`tools/shared/clock.py`: the moment a record is written with, in the tree's one shape."""
    return _loader().load_shared('clock').now()


def _read() -> dict:
    """Read ideas.json; auto-create on first use.

    The read itself -- absent file, bytes that are not UTF-8, text that is not JSON, and the words
    each of those gets -- is `tools/shared/jsonio.py`'s. This layer is the CLI, so a record that
    cannot be read ends the command with that message, plus the one hint this tool has for it.
    """
    jsonio = _loader().load_shared('jsonio')
    _require_configured()
    try:
        data = jsonio.read_json_strict(IDEAS_JSON, 'ideas.json') or {'nodes': {}}
    except jsonio.JsonReadError as e:
        print(f'Error: {e}', file=sys.stderr)
        if isinstance(e.__cause__, json.JSONDecodeError):
            print('Hint: run "validate" for details.', file=sys.stderr)
        sys.exit(1)
    data.setdefault('nodes', {})
    return data


def ideas_bytes(data: dict) -> bytes:
    """The bytes `ideas.json` lands as: this tool gives the format, and elsewhere takes it from here.

    What writes them is `tools/shared/jsonio.py` (indent 2, non-ASCII passed through as it is, no
    trailing newline); `sort_keys=True` is this file's own habit, so a rewritten graph reads the same
    way every time. The merge driver compares these bytes with the copy on disk, so there is one
    criterion only: if both sides wrote the format out themselves, one byte of difference makes every
    merge look like a change.
    """
    return _loader().load_shared('jsonio').json_bytes(data, sort_keys=True)


def write_ideas_bytes(path, payload: bytes) -> None:
    """Land these bytes at this path: `ideas_bytes`'s criterion and this write come from one tree.

    The merge driver asks the same writer through both doors (this tree's `tools/shared/jsonio.py`),
    so it never judges with one tree's format and then lands bytes in another tree's spelling. Who
    holds the lock and what happens after the write is the caller's business; all that happens here
    is this one write.
    """
    _loader().load_shared('jsonio').atomic_write_bytes(path, payload)


def _write(data: dict) -> None:
    """Atomically write ideas.json: temp file, fsync, a replace that tolerates a live reader.

    The write is `tools/shared/jsonio.py`'s, the same one every other record in this tree goes
    through; `sort_keys` is this file's own habit, so a rewritten graph reads the same way twice.
    """
    _require_configured()
    _ensure_dirs()
    _loader().load_shared('jsonio').atomic_write_json(IDEAS_JSON, data, sort_keys=True)


# ── the cross-process ledger lock ─────────────────────────────────────────────
# ideas.json is whole-file read-modify-write; two processes walking that at once means the later
# write erases the earlier one. Every MUTATING command body holds the project's one lock across
# its read → write -- the same `.superworker/meta/ledger.lock` file conduct and a session note's own writer
# use, and every plugin tool that keeps a record here, so writes exclude each other across all of
# them. Reentrant per process
# (this body writes a node's note inside its own read-modify-write).


def _require_initialized() -> None:
    """A `.superworker/` that was never init-ed may have nothing written to it: the lock's `mkdir` is the one
    thing that would create it.

    It reads `LEDGER_DIR`, the ledger `configure()` named; the criterion and that sentence live in
    `tools/shared/ledger.py`.
    """
    if _ledger().is_initialized(LEDGER_DIR):
        return
    print(f'Error: {_ledger().init_message(LEDGER_DIR)}', file=sys.stderr)
    sys.exit(1)


@contextlib.contextmanager
def _ledger_lock(timeout: float | None = None):
    """Hold the project's ledger lock for the duration of one read-modify-write.

    The lock itself is `tools/shared/ledgerlock.py`. A caller that cannot get it within `timeout` is
    told loudly and exits 1 -- wedging silently is the one failure this must not have.
    """
    lock = _loader().load_shared('ledgerlock')
    kwargs = {} if timeout is None else {'timeout': timeout}
    try:
        with lock.ledger_lock(LEDGER_DIR, gate=_require_initialized, **kwargs):
            yield
    except TimeoutError as e:
        print(f'Error: {e}', file=sys.stderr)
        sys.exit(1)


def _resolve_uuid(uid: str, data: dict) -> str:
    """`uid` (a full id, or a prefix of one) → the full id in the record; a miss stops right here.

    A prefix counts only when it matches uniquely: an ambiguous prefix is refused at once, and the
    caller is asked to write the id out in full -- letting the tool guess one slot for you; a wrong
    guess corrupts another slot's record. Every command uses this return value as the key into
    `data['nodes']`, so one prefix reaches the same verdict on every verb.
    """
    if uid in data['nodes']:
        return uid
    # Prefix matching for convenience (e.g. "7a6aab2c" → full UUID)
    matches = [k for k in data['nodes'] if k.startswith(uid)]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        print(f'Error: "{uid}" matches multiple nodes ({", ".join(matches)})',
              file=sys.stderr)
        sys.exit(1)
    print(f'Error: node {uid} not found', file=sys.stderr)
    sys.exit(1)


def _node_weight(node: dict) -> str:
    """One node's weight; a missing key, or a word this does not recognize, both read as standard.

    The conservative direction is **to put one more person on the work**: when the reading is not
    certain, follow the standard path rather than letting a node fall to the conductor itself over
    one mistyped word in the record.
    """
    return 'light' if node.get('weight') == 'light' else DEFAULT_WEIGHT


def _short(uid: str) -> str:
    """An id as a receipt writes it: the first segment, enough to tell one slot from another."""
    return str(uid).split('-', 1)[0]


# ═══════════════════════════════════════════════════════════════════════════════
#  Graph
# ═══════════════════════════════════════════════════════════════════════════════

def _graph():
    """`tools/dag/graph.py`: this tool's graph algorithms, loaded by path like every neighbour.

    Pure functions, no IO, so that file can be imported whole and tested on its own
    (`tests/test_graph.py`).
    """
    return _loader().load_by_path('pf_dag_graph', HERE / 'graph.py', register=True, reuse=True)


def _nc_nodes(data: dict) -> dict:
    """Return sub-dict of non-completed nodes."""
    return {k: v for k, v in data['nodes'].items()
            if v.get('status') != 'completed'}


# ── dependency edits ──────────────────────────────────────────────────────────

def _try_add_dep(data: dict, uid: str, dep: str) -> None:
    """Add dep to uid's dependencies; check cycles. Exits on failure."""
    graph = _graph()
    if dep == uid:
        print('Error: self-dependency is not allowed', file=sys.stderr)
        sys.exit(1)
    deps = data['nodes'][uid]['dependencies']
    if dep in deps:
        return              # already present -- no-op
    deps.append(dep)
    adj = graph._adjacency(data['nodes'])
    found, path = graph._can_reach(adj, dep, uid)
    if found:
        cycle_str = ' → '.join([uid] + path)
        print(f'Error: cycle detected: {cycle_str}', file=sys.stderr)
        deps.remove(dep)
        sys.exit(1)


# ═══════════════════════════════════════════════════════════════════════════════
#  Approval: "a human passed this delivery"
# ═══════════════════════════════════════════════════════════════════════════════
# The `checkpoint` mode is what this exists for: there the tool stops with its own sentence, "the
# next node opens only once you say continue", and that "continue" IS an approval of the delivery the
# line stopped on. Written down, it lets a reader outside this tool tell "a human let this go" from
# "the line happened to move one more step" -- the path alone cannot say which of the two it was.
#
# The moment belongs to ONE delivery, and the two moments on the node decide it: an approval counts
# only at or after that delivery's completion moment. Delivering again writes the completion moment
# afresh, so the old approval lapses by itself -- nothing is deleted, and no reader has to know that
# a cleanup step exists.


def _moment(value) -> datetime | None:
    """One recorded moment read back, or `None` when it is in neither of the tree's two shapes.

    Both shapes are UTC with a literal `Z`, differing only in whether the seconds carry a fraction
    (`tools/shared/clock.py`), so ordering two of them as strings is right for a pair of one shape and
    wrong across the two: `'...44Z'` sorts after `'...44.160813Z'` while meaning earlier. Reading them
    as moments first is what makes one verdict out of either pair; a value in neither shape has no
    order to give, and the caller falls back to comparing the strings it was handed.
    """
    if not isinstance(value, str):
        return None
    for shape in (_loader().load_shared('clock').ISO_FMT,
                  _loader().load_shared('clock').ISO_FMT_SECONDS):
        try:
            return datetime.strptime(value, shape)
        except ValueError:
            pass
    return None


def delivery_approved(node: dict) -> bool:
    """Did a human approve THIS delivery? The approval's moment at or after the delivery's says yes.

    A node with no completion moment has no delivery for an approval to be about -- it never
    delivered, or it was taken back out of `completed` (which drops that moment) -- so it answers no
    whatever it carries.
    """
    approved, completed = node.get('approved_at'), node.get('completed_at')
    if not approved or not completed:
        return False
    approved_at, completed_at = _moment(approved), _moment(completed)
    if approved_at is not None and completed_at is not None:
        return approved_at >= completed_at
    return str(approved) >= str(completed)


def approve_delivery(node: dict, at: str) -> None:
    """Write the approval onto one node: the ONE place `approved_at` lands.

    `updated_at` moves with it -- the record changed, which is the habit every other edit here has.
    """
    node['approved_at'] = at
    node['updated_at'] = at


def _delivery_refusal(uid: str, node: dict) -> str | None:
    """Why this node has nothing to approve, in one sentence a human can act on; `None` when it has.

    An approval is about a delivery: a node still in play (or one shelved after a verdict of no) has
    not delivered, and saying yes to it would record a word about something that never happened.
    """
    if node.get('status') == 'completed' or node.get('completed_at'):
        return None
    title = node.get('title') or ''
    return (f'node {uid}{f" ({title})" if title else ""} has not been delivered yet '
            f'(status={node.get("status") or "todo"}, and no completion moment): there is nothing '
            f'here to approve. What an approval is about is a delivery, and that is what closing out '
            f'the round which delivered it writes down.')


# ═══════════════════════════════════════════════════════════════════════════════
#  Commands
# ═══════════════════════════════════════════════════════════════════════════════

def cmd_add(args):
    if args.from_file is not None:
        cmd_add_many(args)
        return
    with _ledger_lock():
        data = _read()
        if not args.title:
            print('Error: title cannot be empty', file=sys.stderr)
            sys.exit(1)

        uid = str(uuid_mod.uuid4())
        now = _now()
        mode = args.mode if args.mode is not None else DEFAULT_MODE
        # The title is the only text a node's record carries: its requirements live in `spec.md`,
        # which the caller writes next (`open` prints where).
        data['nodes'][uid] = {
            'title': args.title,
            'status': 'todo',
            'mode': mode,
            'dependencies': [],
            'created_at': now,
            'updated_at': now,
        }
        # weight lands only when it is not the default: a standard node has today's exact
        # shape on the graph, not one byte more.
        if args.weight == 'light':
            data['nodes'][uid]['weight'] = 'light'
        # The plugin signature lands when the caller carries one: a person-added node has no
        # `inserted_by` -- that cell is a plugin's alone (the insertion package hands the identity
        # over as `--inserted-by`).
        if args.inserted_by:
            data['nodes'][uid]['inserted_by'] = args.inserted_by
        # The session a node was born in does not land in the record: `ideas.json` is shared, and a
        # session only means anything on this machine -- elsewhere it is a dead value that can never
        # be opened, and it does not even tell "that was another machine" from "this run was
        # deleted". So it lands in `.superworker/meta/sessions/<uuid>.json` (`meta/` is kept out of the
        # version repository by `.superworker/.gitignore`), see `tools/shared/session-note.py`. The tool still
        # reads the environment variable; the caller does not copy it over -- the copy always misses
        # one.
        # Written after `_write(data)`: a failed dependency check calls `_rollback_add`, and a slot
        # that never landed on the graph should leave no note behind.
        session = os.environ.get('DSH_SESSION_ID')

        node_dir = NODES_DIR / uid
        node_dir.mkdir(parents=True, exist_ok=True)

        # Process --depends-on
        if args.depends_on:
            dep_uuids = [d.strip() for d in args.depends_on.split(',') if d.strip()]
            for dep in dep_uuids:
                if dep not in data['nodes']:
                    print(f'Error: dependency {dep} not found', file=sys.stderr)
                    _rollback_add(data, uid)
                    sys.exit(1)
                _try_add_dep(data, uid, dep)

        _write(data)
        # The note is written here: a failed dependency check calls `_rollback_add`, and a slot that
        # never landed on the graph should leave no note behind. It lands before the birth coloring:
        # a coloring that is refused does not undo the node, and the node was born in this session.
        if session:
            _note_session(uid, session)
        # `--cycle` colors the fresh node into a line's subgraph right at birth: explicit ownership
        # from the first byte. The two writes are the graph's and then the line account's -- a
        # coloring that is refused (an unknown cycle id, or the node already belonging to another
        # line) leaves the node on the graph, plainly `unassigned`, to be taken in later with
        # `cycle add`.
        if args.cycle:
            _color_into(args.cycle, uid, data['nodes'][uid])
    print(f'Node created: {uid}' + (f'  (cycle {args.cycle})' if args.cycle else ''))
    print(f'Node dir: {Path(_spec_path(uid)).parent.as_posix()}')


def _rollback_add(data: dict, uid: str) -> None:
    """Remove a freshly created node from ideas.json and filesystem."""
    data['nodes'].pop(uid, None)
    _write(data)
    node_dir = NODES_DIR / uid
    if node_dir.exists():
        shutil.rmtree(node_dir)


# ═══════════════════════════════════════════════════════════════════════════════
#  A batch: one graph write, every row or none
# ═══════════════════════════════════════════════════════════════════════════════
# A line of work arrives as several nodes that depend on each other, and registering them one call at
# a time is where a half-built graph comes from: the second call fails and the first node is already
# on disk, waiting for nobody. So a batch is ONE write -- every row checked, every edge checked
# against the graph the batch would produce, and only then does anything land. One bad row refuses
# the batch and leaves not a byte behind.
#
# A row may carry a `ref`, a name for use inside this batch only, so rows can point at each other
# before any uuid exists. The ref never lands in the record: it resolves to the uuid at the moment
# the row is taken in, and the edges are written with that uuid.
#
# A row may also carry a `config` object of node-layer settings: judged against the settings
# chain's own table before anything is wired (`_judge_row_configs`), and the values that pass
# land in the node's own `config.json` inside the batch's one transaction. The cell never lands
# in the record: a node's own settings live in its own file, not in ideas.json.

#: The cells one batch row may carry; any other key is a typo, and the batch is refused for it.
#: Node-level tags are retired, so a row carrying `tags` is one typo of that kind.
BATCH_ROW_KEYS = ('ref', 'title', 'mode', 'weight', 'depends_on', 'config')


def _batch_rows(path: str) -> list:
    """The rows of one `--from-file`, or a refusal: an unreadable file, bad JSON, or not an array."""
    try:
        text = Path(path).read_text(encoding='utf-8')
    except OSError as e:
        print(f'Error: --from-file {path} could not be read ({e.strerror or e})', file=sys.stderr)
        sys.exit(2)
    try:
        rows = json.loads(text)
    except json.JSONDecodeError as e:
        print(f'Error: --from-file {path} is not valid JSON ({e.msg}: line {e.lineno} '
              f'column {e.colno})', file=sys.stderr)
        sys.exit(2)
    if not isinstance(rows, list):
        print(f'Error: --from-file {path} must hold a JSON array of rows (one object per node)',
              file=sys.stderr)
        sys.exit(2)
    return rows


def _string_list_cell(value, field: str, row: int) -> list:
    """One row's list cell: an array of strings, and nothing else is a usable row."""
    if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
        print(f'Error: row {row}: {field} must be an array of strings', file=sys.stderr)
        sys.exit(2)
    return value


def _batch_node(row: dict, at: int, now: str, status: str = 'todo') -> tuple:
    """One validated row as the record's own shape: the cells the row carries, and nothing else.

    Everything here is checked before any node lands, so a batch that fails leaves no partial graph.
    The optional cells follow the single-node path's habit: `weight` lands only for light -- a
    standard node keeps the shape it has always had. `status` is what every row lands as: `todo` for
    a batch of new work, and the replaced node's own word when the batch is a split's subgraph.
    The `config` cell is handed back raw, not folded into the record -- it is the node layer's
    settings, and `_judge_row_configs` is the one that judges it.
    """
    if not isinstance(row, dict):
        print(f'Error: row {at}: expected an object with a title', file=sys.stderr)
        sys.exit(2)
    unknown = [k for k in row if k not in BATCH_ROW_KEYS]
    if unknown:
        print(f'Error: row {at}: unknown field {", ".join(repr(k) for k in unknown)} '
              f'(allowed: {", ".join(BATCH_ROW_KEYS)})', file=sys.stderr)
        sys.exit(2)
    if row.get('ref') is not None and (not isinstance(row['ref'], str) or row['ref'] == ''):
        print(f'Error: row {at}: ref must be a non-empty string', file=sys.stderr)
        sys.exit(2)
    title = row.get('title')
    if not isinstance(title, str) or title == '':
        print(f'Error: row {at}: title cannot be empty', file=sys.stderr)
        sys.exit(2)
    mode = row.get('mode')
    if mode is not None and mode not in VALID_MODES:
        print(f'Error: row {at}: mode must be one of {", ".join(sorted(VALID_MODES))}',
              file=sys.stderr)
        sys.exit(2)
    weight = row.get('weight')
    if weight is not None and weight not in VALID_WEIGHTS:
        print(f'Error: row {at}: weight must be one of {", ".join(VALID_WEIGHTS)}',
              file=sys.stderr)
        sys.exit(2)
    wanted = [] if row.get('depends_on') is None else _string_list_cell(row['depends_on'],
                                                                       'depends_on', at)
    if 'config' in row and not isinstance(row['config'], dict):
        print(f'Error: row {at}: config must be a JSON object (key -> value)', file=sys.stderr)
        sys.exit(2)
    config = row.get('config')
    node = {
        'title': title,
        'status': status,
        'mode': mode if mode is not None else DEFAULT_MODE,
        'dependencies': [],
        'created_at': now,
        'updated_at': now,
    }
    if weight == 'light':
        node['weight'] = 'light'
    return node, wanted, config


def _shape_rows(rows: list, now: str, data: dict, status: str = 'todo') -> tuple:
    """Shape and validate a whole batch in memory: the planned rows (uuid, record, wanted
    dependencies, ref), the batch's own ref table, and the rows' `config` cells keyed by uuid --
    `(row number, raw cell)` pairs, shaped here and judged by `_judge_row_configs`.

    The one reading of a batch row: `add --from-file` and `split --from-file` both come through
    here, so the two words take the same cells, refuse the same rows with the same sentences and
    write the same node shape -- the only difference is the `status` every row lands as (a split
    hands the replaced node's own status down). Nothing is inserted into the graph here: the
    caller decides when the batch becomes part of it, and every row is judged before any of it
    lands.
    """
    planned = []            # (uid, record, wanted dependencies, ref)
    by_ref = {}
    configs = {}            # uid -> (row number, the row's raw `config` cell)
    for at, row in enumerate(rows, start=1):
        node, wanted, config = _batch_node(row, at, now, status)
        ref = row.get('ref')
        if ref is not None:
            if ref in by_ref:
                print(f'Error: row {at}: ref {ref!r} is carried by an earlier row',
                      file=sys.stderr)
                sys.exit(2)
            if ref in data['nodes']:
                print(f'Error: row {at}: ref {ref!r} is already a node id on the graph',
                      file=sys.stderr)
                sys.exit(2)
            by_ref[ref] = str(uuid_mod.uuid4())
        uid = by_ref.get(ref) or str(uuid_mod.uuid4())
        if config is not None:
            configs[uid] = (at, config)
        planned.append((uid, node, wanted, ref))
    return planned, by_ref, configs


def _node_config_path(uid: str) -> Path:
    """One node's layer of the settings chain: `nodes/<uid>/config.json` -- the file
    `config set --node` writes and `config get --node` reads. The file's name is the ledger's
    one (`shared/ledger.py`'s CONFIG_NAME); this tool spells the path from the directory it
    already keeps, and no second spelling of the chain's home appears here."""
    return NODES_DIR / uid / _ledger().CONFIG_NAME


def _judge_row_configs(configs: dict) -> dict:
    """Judge every row's `config` cell against the settings chain's own table, before anything
    is wired. Hands back `{uid: values}` -- the cells that pass, keyed for the landing.

    The table is the one every layer of the chain reads (`knobs.specs`), so a value this door
    accepts is a value `config get --node` can read back. A key the table does not know, a key
    whose knob takes no node layer, and a value that does not pass the knob gate (the kind's own
    rule, then a count's own floor) are each refused with the whole batch -- the same
    all-or-nothing a bad row, a dangling dependency and a cycle get, and not a byte is written.
    An empty object states nothing, so it lands no file.
    """
    if not configs:
        return {}
    knobs = _knobs()
    specs = knobs.specs()
    out = {}
    for uid, (at, raw) in configs.items():
        judged = {}
        for key, value in raw.items():
            spec = specs.get(key)
            if spec is None:
                print(f'Error: row {at}: unknown key {key!r}; configurable: '
                      f'{", ".join(sorted(specs))}', file=sys.stderr)
                sys.exit(2)
            allowed = knobs.layers_of(spec)
            if 'node' not in allowed:
                print(f'Error: row {at}: {key} does not take the node layer (it takes: '
                      f'{", ".join(allowed)}); nothing was written', file=sys.stderr)
                sys.exit(2)
            parsed = knobs._parse_cell(spec, value)
            if parsed is None:
                print(f'Error: row {at}: invalid {key}: {value!r}', file=sys.stderr)
                sys.exit(2)
            judged[key] = parsed
        if judged:
            out[uid] = judged
    return out


def cmd_add_many(args):
    """`add --from-file`: register a batch as one graph write.

    The rows are read and checked first (fields, refs, edges, cycles), then every node and its edges
    land in one `_write`. A refusal happens before the write, so a batch that cannot stand leaves
    the graph exactly as it was -- no partial set of nodes for a later step to trip over.

    A row may carry a `config` object of node-layer settings: judged against the settings chain's
    own table before anything is wired (an unknown key, a key that takes no node layer and a value
    that fails the kind gate each refuse the batch whole, like any bad row), and the values that
    pass land in each node's own `config.json` inside the same transaction.

    With `--cycle`, the whole batch is born into one line's subgraph: the line is this call's
    operand and not a row's cell (one batch names one line, the way one `add` names one line), it is
    resolved before anything lands -- an unknown cycle id refuses the batch with not one byte
    written -- and the two records land as one transaction (`jsonio.record_transaction`): the graph
    write, then the line account's own write under the same lock, so a batch is never on the graph
    while its line still reads the rows as `unassigned`.
    """
    rows = _batch_rows(args.from_file)
    if not rows:
        print('Error: a batch needs a non-empty array of rows (one object per node)',
              file=sys.stderr)
        sys.exit(2)
    jsonio = _loader().load_shared('jsonio')
    with _ledger_lock():
        data = _read()
        now = _now()
        planned, by_ref, configs = _shape_rows(rows, now, data)
        # The rows' config cells are judged before the edges are wired: an invalid key or value
        # refuses the batch with the graph untouched, the same verdict a bad row gets.
        node_configs = _judge_row_configs(configs)

        # Edges resolve against the refs of this batch first, then the graph: a row may name a
        # sibling by its ref or an existing node by its id (or a prefix of one, the same verdict the
        # single-node path gives). Everything is checked before the write.
        #
        # An edge named twice in one row is the same edge: it is laid once, the same no-op the single
        # `depend` makes (`_add_dependency`), so a batch cannot write a record `validate` would then
        # call a duplicate.
        for uid, node, wanted, _ref in planned:
            for dep in wanted:
                target = by_ref.get(dep)
                if target is None:
                    target = _resolve_uuid(dep, data)
                if target == uid:
                    print('Error: self-dependency is not allowed', file=sys.stderr)
                    sys.exit(2)
                if target not in [p[0] for p in planned] and target not in data['nodes']:
                    print(f'Error: dependency {dep} not found', file=sys.stderr)
                    sys.exit(2)
                if target not in node['dependencies']:
                    node['dependencies'].append(target)

        # The batch as the graph would be: the cycle check reads the merged view, so an edge that
        # only closes a loop through a sibling is refused here, not after half of it has landed.
        upcoming = {uid: n for uid, n, _w, _r in planned}
        merged = {**data['nodes'], **upcoming}
        found, path = _graph()._detect_cycle(_graph()._adjacency(merged))
        if found:
            print(f'Error: cycle detected: {" → ".join(path)}', file=sys.stderr)
            sys.exit(2)

        # The line is read under this same lock and before anything lands: a batch born into a line
        # that is not on the account is refused whole, and the graph is not touched.
        cycle_id = (args.cycle or '').strip() or None
        if cycle_id is not None:
            _cycle_or_refuse(cycle_id)

        def land():
            # Only now does anything land: one directory per node, the node-layer settings the
            # rows carried (inside the transaction, so a write that fails later takes them back
            # with the directories they hang in), one write of the whole document, then -- when
            # the batch named a line -- that line account's own write.
            for uid, _n, _w, _r in planned:
                (NODES_DIR / uid).mkdir(parents=True, exist_ok=True)
            for uid, values in node_configs.items():
                jsonio.atomic_write_json(_node_config_path(uid), values)
            data['nodes'].update(upcoming)
            _write(data)
            # The line account's write, under this same lock and after the graph's: the batch
            # colors into the line resolved above, in row order.
            if cycle_id is not None:
                _color_batch_into(cycle_id, [p[0] for p in planned])

        # The two records land as one transaction (`jsonio.record_transaction`): a second write
        # that fails puts the graph back by byte and takes the directories this round set up away
        # with it. The session notes come after, best effort, as they always have.
        jsonio.record_transaction(
            [IDEAS_JSON, STATE_JSON],
            land,
            dirs=[NODES_DIR],
            discard=lambda name: _discard_node_artifacts(name),
        )

        session = os.environ.get('DSH_SESSION_ID')
        if session:
            for uid, _n, _w, _r in planned:
                _note_session(uid, session)

    lines = []
    if cycle_id is not None:
        lines.append(f'Colored into cycle: {cycle_id}  ({len(planned)} node(s))')
    for uid, node, _wanted, ref in planned:
        line = f'Node created: {uid}'
        if ref is not None:
            line += f'  (ref {ref})'
        lines.append(line)
        lines.append(f'Node dir: {Path(_spec_path(uid)).parent.as_posix()}')
    print('\n'.join(lines))


def _cycle_or_refuse(cycle_id: str) -> dict:
    """One line by the exact id the caller named, or the refusal: an unknown cycle id ends the
    command with exit 2 -- the same coded refusal the single-node birth coloring gives. The record
    is not written here; the caller that found this line writes it."""
    state = _read_state()
    record = next((c for c in state.get('cycles', []) if c.get('id') == cycle_id), None)
    if record is None:
        print(f'Error: cycle "{cycle_id}" not found in state.json', file=sys.stderr)
        sys.exit(2)
    return record


def _color_batch_into(cycle_id: str, node_ids: list) -> None:
    """The batch coloring behind `add --from-file --cycle`: color the whole batch into one line's
    subgraph, in row order. The line was resolved before the graph landed (`_cycle_or_refuse`), so
    this only appends -- every node of a batch is freshly minted, so the exclusivity gate has
    nothing to hit."""
    _store, cycles = _state_side()
    state = _read_state()
    record = next((c for c in state.get('cycles', []) if c.get('id') == cycle_id), None)
    if record is None:
        print(f'Error: cycle "{cycle_id}" not found in state.json', file=sys.stderr)
        sys.exit(2)
    cycles._set_nodes(record, cycles.cycle_nodes_of(record) + list(node_ids))
    record['updated_at'] = _state_now()
    _write_state(state)


def _discard_node_artifacts(name: str) -> None:
    """Take one node's directory and session note away on a transaction's rollback: the round set
    them up, the round's records went back by byte, so nothing that names them is left. A directory
    and whatever hangs beside it are not records -- the caller that knows the shape of its own tree
    removes them."""
    node_dir = NODES_DIR / name
    if node_dir.exists():
        shutil.rmtree(node_dir, ignore_errors=True)
    _forget_session(name)


def _link_once(nodes: dict, uid: str, dep: str) -> None:
    """Push one edge in memory if it is not there yet, and refuse a self-edge.

    This is the seam-wiring spelling of a batch: `split` decides the whole seam before anything
    lands, and the edge-level cycle check of `_try_add_dep` cannot judge a graph that is
    only half rewired -- the whole-graph check (`_detect_cycle`) does that once, after the seam is
    complete.
    """
    if dep == uid:
        print('Error: self-dependency is not allowed', file=sys.stderr)
        sys.exit(2)
    deps = nodes[uid].setdefault('dependencies', [])
    if dep not in deps:
        deps.append(dep)


def _prefix_resolves_to(uid: str, dep: str, data: dict) -> bool:
    """Does this dependency spelling name exactly this node? A full id counts, and so does a
    prefix that matches one node and only that one -- the same verdict `_resolve_uuid` gives,
    asked without stopping the command (the caller spells its own refusal)."""
    if dep == uid:
        return True
    matches = [k for k in data['nodes'] if k.startswith(dep)]
    return matches == [uid]


def cmd_split(args):
    """`split --from-file`: replace one not-yet-started node with a whole subgraph.

    The rows are `add --from-file`'s -- one reading of a batch row (`_shape_rows`), the same
    `ref` / `depends_on` grammar and the same bad-row refusals -- and the seam is decided from the
    old node's own record: the rows that wait on no other row of the batch (the entries) inherit
    the old node's upstream dependencies, the rows nothing in the batch waits on (the exits) take
    over its downstream dependents, and the old node leaves the table in the same write. The batch
    lands with the old node's status (todo or shelved); a node that has already started --
    delivered, held by a line, or walked in a line's `path` -- is refused before a byte moves.
    The whole seam is wired in memory and checked for cycles as a whole, because the edge-level
    check cannot judge a half-rewired graph; then both records land as one transaction under this
    one lock (`jsonio.record_transaction`, the same guarantee `rm` gives): the graph first, then
    the line account (the lines that colored the old node in color the batch in instead), and the
    old node's directory and session note go with it only once both records are on disk, the way
    `rm` takes them.
    """
    graph = _graph()
    rows = _batch_rows(args.from_file)
    if not rows:
        print('Error: a batch needs a non-empty array of rows (one object per node)',
              file=sys.stderr)
        sys.exit(2)
    with _ledger_lock():
        data = _read()
        uid = _resolve_uuid(args.uuid, data)
        old = data['nodes'][uid]
        title = old.get('title') or ''
        # The line account is read under this same lock: whether the node has started is a fact of
        # the lines (a claim, a walked step), and the subgraph it is colored into is rewritten below.
        state = _read_state()
        holding, walked = _split_coloring_of(state, uid)
        status_now = old.get('status') or 'todo'
        if status_now == 'completed':
            print(f'Error: node {uid}'
                  f'{f" ({title})" if title else ""} is already delivered (status=completed); '
                  f'dag split replaces a node that has not started yet. Nothing was changed.',
                  file=sys.stderr)
            sys.exit(2)
        if holding:
            print(f'Error: node {uid}{f" ({title})" if title else ""} is held by cycle '
                  f'{json.dumps(holding)} right now: it is work in hand, and dag split replaces a '
                  f'node that has not started yet. Nothing was changed.', file=sys.stderr)
            sys.exit(2)
        if walked:
            print(f'Error: node {uid}{f" ({title})" if title else ""} has already been walked in '
                  f'cycle {json.dumps(walked)}\'s path; dag split replaces a node that has not '
                  f'started yet. Nothing was changed.', file=sys.stderr)
            sys.exit(2)

        # The batch is shaped and every row judged before anything is inserted: a bad row refuses
        # the call with the graph and the line account untouched -- the rows' config cells judged
        # by the same table `add --from-file` reads, with the same whole-call refusal. The batch
        # lands with the old node's status handed down (todo or shelved).
        now = _now()
        batch_status = 'shelved' if status_now == 'shelved' else 'todo'
        planned, by_ref, configs = _shape_rows(rows, now, data, status=batch_status)
        node_configs = _judge_row_configs(configs)
        # A row may name the graph's own ids as dependencies, but not the node that is leaving:
        # that node's upstreams are the entries' inheritance, not a dependency anybody may write.
        for at, (_row_uid, _node, wanted, _ref) in enumerate(planned, start=1):
            for dep in wanted:
                if dep in by_ref:
                    continue
                if _prefix_resolves_to(uid, dep, data):
                    print(f'Error: row {at}: depends_on names the node being split ({uid}); '
                          f'its upstream dependencies pass to the subgraph\'s entry nodes',
                          file=sys.stderr)
                    sys.exit(2)

        # The seam, read off the old record before it leaves the table: what it waited on and who
        # waits on it. A dangling upstream is not inherited (an edge to nothing was no edge).
        upstream = [dep for dep in old.get('dependencies', []) if dep in data['nodes']]
        downstream = [nid for nid, node in data['nodes'].items()
                      if uid in node.get('dependencies', [])]

        # The batch's two ends: a row no other row names is an exit (a row without a `ref` can be
        # named by nobody, so it is an exit too), and a row waiting on no other row is an entry.
        named_by_other = set()
        for _u, _node, wanted, _ref in planned:
            for dep in wanted:
                named = by_ref.get(dep)
                if named is not None:
                    named_by_other.add(named)
        entries = [p for p in planned if all(dep not in by_ref for dep in p[2])]
        exits = [p for p in planned if p[0] not in named_by_other]

        # The replacement, wired entirely in memory: the old node leaves, the batch arrives, every
        # dependent waits on every exit instead, every entry takes the upstreams over, and the
        # batch's own edges are wired last (a ref of this batch first, then the graph's ids, as
        # `add --from-file` reads).
        del data['nodes'][uid]
        for row_uid, node, _wanted, _ref in planned:
            data['nodes'][row_uid] = node
        for dependent in downstream:
            deps = data['nodes'][dependent].get('dependencies', [])
            if uid in deps:
                deps.remove(uid)
            for exit_row in exits:
                _link_once(data['nodes'], dependent, exit_row[0])
        for entry_row in entries:
            for dep in upstream:
                _link_once(data['nodes'], entry_row[0], dep)
        for row_uid, _node, wanted, _ref in planned:
            for dep in wanted:
                target = by_ref.get(dep)
                if target is None:
                    target = _resolve_uuid(dep, data)
                _link_once(data['nodes'], row_uid, target)
        # One whole-graph check, now that the seam is complete: an edge-level one would judge a
        # graph that is half rewired, and a cycle that only the whole seam makes visible is exactly
        # the one this check is here for.
        found, cycle_path = graph._detect_cycle(graph._adjacency(data['nodes']))
        if found:
            print(f'Error: cycle detected: {" → ".join(cycle_path)}', file=sys.stderr)
            sys.exit(2)

        # Only now does anything land: the batch's directories, then the two records as one
        # transaction (`jsonio.record_transaction`, the same guarantee `rm` gives) -- the graph
        # write, then the lines that colored the old node in color the batch in instead (in
        # place, keeping the order they had). The graph lands first, so nobody is ever pointed at
        # a node that is not on the table; a second write that fails puts both records back by
        # byte and takes the directories this round set up away with it. The old node's directory
        # and session note go only once both records are on disk -- the same departure `rm` gives
        # a node.
        changed: list = []
        jsonio = _loader().load_shared('jsonio')

        def land():
            # The node-layer settings the rows carried land inside the transaction too: a write
            # that fails later takes them back with the directories they hang in.
            for row_uid, _node, _wanted, _ref in planned:
                (NODES_DIR / row_uid).mkdir(parents=True, exist_ok=True)
            for row_uid, values in node_configs.items():
                jsonio.atomic_write_json(_node_config_path(row_uid), values)
            _write(data)
            changed[:] = _swap_colored_node(state, uid, [row[0] for row in planned])
            if changed:
                _write_state(state)

        jsonio.record_transaction(
            [IDEAS_JSON, STATE_JSON],
            land,
            dirs=[NODES_DIR],
            discard=lambda name: _discard_node_artifacts(name),
        )
        old_dir = NODES_DIR / uid
        if old_dir.exists():
            shutil.rmtree(old_dir)
        _forget_session(uid)
        # The session this batch was born in is noted per node, best effort (as `add --from-file`
        # does).
        session = os.environ.get('DSH_SESSION_ID')
        if session:
            for row_uid, _n, _w, _r in planned:
                _note_session(row_uid, session)

    lines = [f'Replaced: {uid}  ({title})  →  {len(planned)} node(s)']
    for row_uid, _node, _wanted, ref in planned:
        line = f'Node created: {row_uid}'
        if ref is not None:
            line += f'  (ref {ref})'
        lines.append(line)
        lines.append(f'Node dir: {Path(_spec_path(row_uid)).parent.as_posix()}')
    lines.append('Inherited upstream: none' if not upstream
                 else f'Inherited upstream: {len(upstream)} node(s) → {len(entries)} entry node(s)')
    lines.append('Took over downstream: none' if not downstream
                 else f'Took over downstream: {len(downstream)} node(s) → {len(exits)} exit node(s)')
    for cycle_id in changed:
        lines.append(f'Cycle {cycle_id} colors the batch in instead')
    print('\n'.join(lines))


def cmd_rm(args):
    """Take one node off the graph, and let the line account let go with it.

    The two records land as one transaction (`jsonio.record_transaction`) under the one lock: the
    graph first, then the line account -- the id out of every subgraph, roster and `path` step
    that still names it (`drop_node_from_cycles`, borrowed from the readings this tool already
    reads ownership by). A second write that fails puts both records back by byte, so the node is
    never removed from one record and left standing in the other; the node's own directory and
    session note are not records, and go only once both writes are done. The line account is read
    before a byte moves: taking the id out of the lines is part of taking the node away, and a
    record that cannot be read refuses the whole call here.
    """
    jsonio = _loader().load_shared('jsonio')
    with _ledger_lock():
        data = _read()
        uid = _resolve_uuid(args.uuid, data)

        # Check for dependents
        dependents = []
        for nid, node in data['nodes'].items():
            if uid in node.get('dependencies', []):
                dependents.append((nid, node.get('title', '')))

        if dependents and not args.force:
            print('Error: the following nodes depend on this node:',
                  file=sys.stderr)
            for did, dtitle in dependents:
                print(f'  {did}  {dtitle}', file=sys.stderr)
            print('Use --force to remove anyway.', file=sys.stderr)
            sys.exit(1)

        # The lines are read under this same lock, before anything lands: a node removed with its
        # lines still naming it is a dangling record `sw doctor` would go on reporting.
        state = _read_state()

        # Remove this UUID from every other node's dependencies
        for node in data['nodes'].values():
            deps = node.get('dependencies', [])
            if uid in deps:
                deps.remove(uid)

        del data['nodes'][uid]

        def land():
            _write(data)
            # The line account lands with the graph write, under the same lock, as one
            # transaction: the id leaves every subgraph, roster and `path` step that still names
            # it (a step pointing at a node the graph no longer has is a reference to nothing).
            _store, cycles = _state_side()
            if cycles.drop_node_from_cycles(state, uid):
                _write_state(state)

        jsonio.record_transaction([IDEAS_JSON, STATE_JSON], land)

        node_dir = NODES_DIR / uid
        if node_dir.exists():
            shutil.rmtree(node_dir)
        # The note goes with the node: once the node is off the graph, that discussion is no longer
        # "this slot's" discussion.
        _forget_session(uid)

        print(f'Removed {uid}')


def cmd_update(args):
    with _ledger_lock():
        data = _read()
        uid = _resolve_uuid(args.uuid, data)
        node = data['nodes'][uid]
        changed = False
        if args.title is not None:
            node['title'] = args.title
            changed = True
        if args.mode is not None:
            node['mode'] = args.mode
            changed = True
        if args.weight is not None:
            # Writing standard back drops the key: only light ever lands it in the record (see the
            # DEFAULT_WEIGHT block).
            if args.weight == 'light':
                node['weight'] = 'light'
            else:
                node.pop('weight', None)
            changed = True
        if changed:
            node['updated_at'] = _now()
            _write(data)
            print(f'Updated {_short(uid)}')
        else:
            # A call that names no change is a line this word cannot take, and it answers like one:
            # the sentence on stderr, and the refusal's own code (never a success code beside it).
            print('No changes: provide --title, --mode and/or --weight', file=sys.stderr)
            sys.exit(2)


def cmd_depend(args):
    with _ledger_lock():
        data = _read()
        uid = _resolve_uuid(args.uuid, data)
        dep = _resolve_uuid(args.on, data)
        _try_add_dep(data, uid, dep)
        data['nodes'][uid]['updated_at'] = _now()
        _write(data)


def _dependency_to_remove(dep: str, deps: list, data: dict) -> str | None:
    """The full id of the edge to take off; `None` = this edge was never there, nothing to take off.

    The verdict follows the same rule as the node side (a unique match is used, an ambiguous one
    lists the candidates and stops, a miss says it is a miss), only it looks in this edge's list
    first: a node someone already deleted from the graph leaves its edge written in the record, and
    that is exactly what the merge driver's repair hint calls a human in to take off. If none of the
    three roads works it is an error -- silently taking no edge off is the worst this command ever
    looked: the caller thinks the edge is gone while the record still carries it.
    """
    if dep in deps:
        return dep
    named = [d for d in deps if str(d).startswith(dep)]
    if len(named) > 1:
        print(f'Error: "{dep}" matches multiple dependencies ({", ".join(named)})',
              file=sys.stderr)
        sys.exit(1)
    if len(named) == 1:
        return named[0]
    # This id is not in the list: there is nothing to take off only when it is recognized as a slot
    # in the graph (and that slot simply has no such edge); an unrecognized one -- a typo, or neither
    # on the graph nor in this edge's list -- is stopped loudly by `_resolve_uuid`.
    _resolve_uuid(dep, data)
    return None


def cmd_undepend(args):
    with _ledger_lock():
        data = _read()
        uid = _resolve_uuid(args.uuid, data)
        dep_uuid = args.from_
        if args.dep:
            dep_uuid = args.dep
        if not dep_uuid:
            print('Error: specify dependency to remove via positional arg or --from', file=sys.stderr)
            sys.exit(1)
        deps = data['nodes'][uid].get('dependencies', [])
        target = _dependency_to_remove(dep_uuid, deps, data)
        if target is not None:
            deps.remove(target)
            data['nodes'][uid]['updated_at'] = _now()
            _write(data)


def cmd_status(args):
    with _ledger_lock():
        data = _read()
        uid = _resolve_uuid(args.uuid, data)
        node = data['nodes'][uid]
        status = args.status
        if status not in VALID_STATUSES:
            print(
                f'Error: invalid status "{args.status}". '
                f'Valid: {", ".join(sorted(VALID_STATUSES))}',
                file=sys.stderr,
            )
            sys.exit(1)
        node['status'] = status
        node['updated_at'] = _now()
        # The completion moment is the node's own fact and does not hide inside some cycle's path:
        # it is what orders "finished most recently". updated_at cannot serve here -- a title or
        # mode change bumps it.
        # It is taken off when the node leaves completed: a node that is not completed should not
        # carry a completion moment.
        if status == 'completed':
            node['completed_at'] = node['updated_at']
        else:
            node.pop('completed_at', None)
        _write(data)
    # The receipt is what a caller confirms the write with: `status` used to land silently, so a
    # script could not tell an accepted word from one it never ran.
    print(f'STATUS: {_short(uid)} → {status}')


def cmd_approve(args):
    """Record that a human approved one node's delivery: the moment lands at or after its completion.

    Repeating the call is allowed, and it moves the moment to the new one -- a human saying yes again
    is saying yes about the delivery on the disk right now. An approval nobody repeats lapses on its
    own when the node is delivered again, so nothing here has to be undone.
    """
    with _ledger_lock():
        data = _read()
        uid = _resolve_uuid(args.uuid, data)
        node = data['nodes'][uid]
        refusal = _delivery_refusal(uid, node)
        if refusal:
            print(f'Error: {refusal}', file=sys.stderr)
            sys.exit(1)
        approve_delivery(node, args.at or _now())
        _write(data)
    print(f'APPROVED: {uid} at {node["approved_at"]}')


def approve_node(project_root, uid: str, at: str | None = None) -> str | None:
    """`cmd_approve`'s read-verdict-write, for another tool's command rather than this CLI.

    The conduct side comes through here at a checkpoint gate: the human putting a line back in service
    is that gate's "continue", and this is where that word becomes a record. The body is the verb's,
    so the two cannot disagree about what an approval is or where it lands; the only difference is
    that this door configures the module for the project it was handed (the module points at one
    project at a time), and that it answers instead of printing.

    `None` means there was nothing to approve -- the node is not on this graph, or it has not
    delivered. That is not an error to raise at a caller whose own command has already done what was
    asked: the ledger lock is held here for the read and the write, and the moment written comes back.
    """
    configure(project_root)
    with _ledger_lock():
        data = _read()
        node = data['nodes'].get(uid)
        if node is None or _delivery_refusal(uid, node):
            return None
        approve_delivery(node, at or _now())
        _write(data)
        return node['approved_at']


def cmd_revive(args):
    with _ledger_lock():
        """Put a shelved node back to todo so a later round can pick it up again.

        Without this, a node left `shelved` is stuck forever: nothing in the pipeline picks a node
        that is not `todo`, and the conductor is forbidden from editing ideas.json by hand.

        A node is `shelved` either because a round ran and the verdict was no, or because it was
        shelved on purpose (machine busy, waiting on the owner). `revive` is the "put it back in
        play" command for both -- a plain release with nothing to weigh is `status <uuid> todo`.
        """
        data = _read()
        node = data['nodes'][_resolve_uuid(args.uuid, data)]
        status = node.get('status')
        if status != 'shelved':
            print(f'Error: node is not shelved (status={status!r}); '
                  f'use "status <uuid> todo" to change it', file=sys.stderr)
            sys.exit(1)
        node['status'] = 'todo'
        node['updated_at'] = _now()
        _write(data)
        print(f'REVIVED: {node.get("title", "")} -> todo')


def cmd_list(args):
    """What is on the graph: thin lines under a status heading by default, the whole structured
    rows with `--verbose`.

    The default listing is one line per node under its status heading -- the id a verb takes, the
    title, and the marks that change what a reader would do with it. `--verbose` is the other
    answer entirely: the structured row per node, dependencies and dependents included, for a
    caller that means to compute rather than look.
    """
    graph = _graph()
    data = _read()
    state = _read_state()
    assigned = _assigned_ids(state)
    held = _held_ids(state)

    # The listing opens on the unfinished graph: `completed` nodes are history, they only pile up,
    # and a bare listing of a graph holding hundreds of them pours all of it into the caller's
    # context. `--all` puts the history back, and an explicit `--status` names its own answer,
    # outranking both the default and that flag.
    if args.status:
        status_set = set(args.status)
        nodes = {k: v for k, v in data['nodes'].items()
                 if v.get('status') in status_set}
        unfinished_only = False
    else:
        nodes = data['nodes']  # all
        unfinished_only = not args.all

    rev = graph._reverse_adj(graph._adjacency(nodes))

    # Compute urgency/importance on non-completed subgraph (philosophy rule)
    nc = _nc_nodes(data)
    adj = graph._adjacency(nc)
    urgency_scores = graph._urgency_scores(adj)
    imp_scores = graph._importance_scores(adj)

    result = []
    for uid, node in nodes.items():
        deps = list(node.get('dependencies', []))
        status = node.get('status', 'todo')
        is_blocked = status in BLOCKED_STATUSES

        entry = {
            'id': uid,
            'title': node.get('title', ''),
            'status': status,
            'mode': node.get('mode', DEFAULT_MODE),
            # `ready` is exactly _node_ready's rule: it is todo itself and every dependency is done.
            # This field and the `--ready` filter have to say the same thing, or the filter is
            # bypassed in one word.
            'ready': graph._node_ready(node, data['nodes']),
        }
        # weight is echoed only for light: a graph with no light node prints byte-for-byte today's
        # output. (A `tags` key an older tool left on the record is an unknown cell to this listing:
        # skipped, never echoed.)
        if _node_weight(node) == 'light':
            entry['weight'] = 'light'
        # The ownership reading: an unfinished node no line colors in and no line holds is
        # `unassigned` -- named so a listing says it as plainly as `info` does. Pure derivation:
        # nothing lands on disk, and the engine never schedules it on its own.
        if status != 'completed' and uid not in assigned:
            entry['unassigned'] = True

        # Only runnable nodes get urgency/importance scores
        if status != 'completed' and not is_blocked:
            entry['urgency_level'] = urgency_scores.get(uid, 0)
            entry['importance_score'] = imp_scores.get(uid, 0)

        if args.verbose:
            entry['deps'] = deps
            entry['dependents'] = rev.get(uid, [])

        result.append(entry)

    if args.ready:
        # Only todo nodes are in ready (`e['ready']` has already said so): shelved is waiting for a
        # human, completed has been delivered, and one whose dependencies are unmet is still waiting
        # -- a root node with no dependencies is not automatically ready either.
        result = [e for e in result if e['ready']]

    # What the default keeps back, counted here: after the filters above, so the line names the rows
    # this very call would have shown. Every row not yet finished stays; `completed` history goes.
    hidden = 0
    if unfinished_only:
        hidden = sum(1 for e in result if e['status'] == 'completed')
        result = [e for e in result if e['status'] != 'completed']

    # Eisenhower matrix: importance first, then urgency.
    # Completed and blocked nodes have no scores → sort to bottom (0, 0). Blocked must
    # sink: sw-route's global scan is `list --limit N`, so a blocked node left with real
    # scores would be re-recommended every round and blow up again.
    result.sort(key=lambda e: (-e.get('importance_score', 0),
                                -e.get('urgency_level', 0)))

    if args.limit > 0:
        result = result[:args.limit]

    if args.verbose:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(_thin_listing(result, held, unfinished_only))
    if hidden:
        # One line on the other stream: stdout is the answer a caller reads or parses, and the
        # count of what the default kept back belongs beside it, never inside it.
        print(f'({hidden} completed node(s) hidden; pass --all or --status completed, or run '
              f'search, to see them)', file=sys.stderr)


def _thin_listing(entries: list, held: set, unfinished_only: bool) -> str:
    """The graph as thin lines: one block per status the rows carry, `todo` first (the state a
    reader acts on), then `shelved`, then `completed` when `--all` put the history back -- each
    non-empty block a `status (count)` heading, its rows indented two spaces, cells two spaces
    apart, empty cells dropped. The order inside a block is the one the sort above answered
    (urgency × importance, or whatever filter the caller named), so the grouping never reorders
    the ranking, it only puts a heading over rows that already stood together.

    A row is the short id a verb takes, the title, and whatever changes what a reader would do
    with it -- `unassigned` (no line owns this work), `in flight` (a line holds it), `light`,
    a non-auto `mode` -- in that fixed order, each its own cell: a mark is one word a reader
    scans for, so the common row stays two cells. Nothing to show answers the sentence that
    names which view came back empty, because `--all` on a graph with nothing on it and the
    default view on a graph whose work is all delivered are two different facts.
    """
    lines = []
    for status in ('todo', 'shelved', 'completed'):
        rows = [e for e in entries if e['status'] == status]
        if not rows:
            continue
        lines.append(f'{status} ({len(rows)})')
        for e in rows:
            marks = []
            if e.get('unassigned'):
                marks.append('unassigned')
            if e['id'] in held:
                marks.append('in flight')
            if e.get('weight') == 'light':
                marks.append('light')
            if e['mode'] != 'auto':
                marks.append(e['mode'])
            cells = [c for c in [_short(e['id']), e['title'], *marks] if c]
            if cells:
                lines.append('  ' + '  '.join(str(c) for c in cells))
    if not lines:
        return 'No unfinished nodes.' if unfinished_only else 'No nodes.'
    return '\n'.join(lines)


def cmd_info(args):
    graph = _graph()
    data = _read()
    all_nodes = data['nodes']
    uid = _resolve_uuid(args.uuid, data)
    node = all_nodes[uid]

    deps_list = []
    for dep_uid in node.get('dependencies', []):
        dep_node = all_nodes.get(dep_uid, {})
        entry = {'id': dep_uid, 'title': dep_node.get('title', '(unknown)')}
        if args.verbose:
            entry['status'] = dep_node.get('status', '(unknown)')
        deps_list.append(entry)

    dep_by_list = []
    for nid, n in all_nodes.items():
        if uid in n.get('dependencies', []):
            entry = {'id': nid, 'title': n.get('title', '')}
            if args.verbose:
                entry['status'] = n.get('status', '')
            dep_by_list.append(entry)

    nc = _nc_nodes(data)
    adj = graph._adjacency(nc)
    urgency_scores = graph._urgency_scores(adj)
    imp_scores = graph._importance_scores(adj)

    blocked = node.get('status', 'todo') in BLOCKED_STATUSES
    result = {
        'id': uid,
        'title': node.get('title', ''),
        'status': node.get('status', 'todo'),
        'mode': node.get('mode', DEFAULT_MODE),
        'depends_on': deps_list,
        'depended_by': dep_by_list,
        # It has to say the same thing as list (see _node_ready): it is todo itself and every
        # dependency is done.
        'ready': graph._node_ready(node, all_nodes),
        # A shelved node is not ranked (it is not in the runnable set), so both scores read zero.
        'urgency_level': 0 if blocked else urgency_scores.get(uid, 0),
        'importance_score': 0 if blocked else imp_scores.get(uid, 0),
    }

    if _node_weight(node) == 'light':
        result['weight'] = 'light'

    # The ownership reading, next to the graph's own: an unfinished node no line colors in and no
    # line holds waits to be taken in -- a query says it as plainly as the listing does.
    if ((node.get('status') or 'todo') != 'completed'
            and uid not in _assigned_ids(_read_state())):
        result['unassigned'] = True

    if args.verbose:
        result['created_at'] = node.get('created_at', '')
        result['updated_at'] = node.get('updated_at', '')

    # Session notes (the discussion run / the execution run) are echoed only when they exist. `list`
    # gives the skeleton, `info` is this slot's detail -- callers may not read ideas.json raw, so a
    # key that does not appear here was never written.
    note = _session_note().read(_project_root(), uid)
    if note['discussion'] or note['run']:
        result['sessions'] = {role: note[role] for role in ('discussion', 'run')}
    if node.get('completed_at'):
        result['completed_at'] = node['completed_at']
    # Echoed like the completion moment, and for the same reason: callers may not read ideas.json raw,
    # so a key that does not appear here was never written. Whether an approval still counts is
    # `delivery_approved`'s verdict, not this echo's.
    if node.get('approved_at'):
        result['approved_at'] = node['approved_at']

    print(json.dumps(result, ensure_ascii=False))


def cmd_context(args):
    """Show full upstream/downstream transitive context of a node."""
    graph = _graph()
    data = _read()
    all_nodes = data['nodes']
    uid = _resolve_uuid(args.uuid, data)
    node = all_nodes[uid]

    adj = graph._adjacency(all_nodes)
    rev = graph._reverse_adj(adj)

    # Upstream: BFS on dependency edges
    upstream = []
    visited_up = {uid}
    queue = [(dep, 1) for dep in node.get('dependencies', [])]
    while queue:
        dep_id, depth = queue.pop(0)
        if dep_id in visited_up:
            continue
        visited_up.add(dep_id)
        dep_node = all_nodes.get(dep_id, {})
        upstream.append({
            'id': dep_id,
            'title': dep_node.get('title', '(unknown)'),
            'status': dep_node.get('status', '(unknown)'),
            'depth': depth,
        })
        for gdep in dep_node.get('dependencies', []):
            if gdep not in visited_up:
                queue.append((gdep, depth + 1))

    # Downstream: BFS on reverse edges
    downstream = []
    visited_down = {uid}
    queue = [(did, 1) for did in rev.get(uid, [])]
    while queue:
        did, depth = queue.pop(0)
        if did in visited_down:
            continue
        visited_down.add(did)
        dep_node = all_nodes.get(did, {})
        downstream.append({
            'id': did,
            'title': dep_node.get('title', '(unknown)'),
            'status': dep_node.get('status', '(unknown)'),
            'depth': depth,
        })
        for gdep in rev.get(did, []):
            if gdep not in visited_down:
                queue.append((gdep, depth + 1))

    result = {
        'id': uid,
        'title': node.get('title', ''),
        'status': node.get('status', ''),
        'upstream': upstream,
        'downstream': downstream,
    }

    print(json.dumps(result, ensure_ascii=False))


def cmd_search(args):
    """Search nodes by regex; titles by default, spec bodies with --verbose.

    The default tier matches the title only, in memory: nothing under the node directories is
    opened, so no `spec.md` is read. `--verbose` is the deep tier: each candidate's `spec.md` is read
    too, every hit says which cell matched, and a body hit carries a short excerpt around the match
    -- never the whole spec, because reading it in full is `open`'s business once the node is found.
    A candidate whose `spec.md` is not written yet is skipped in the deep tier, not an error.
    """
    import re
    graph = _graph()
    data = _read()
    nodes = data['nodes'] if not args.active_only else _nc_nodes(data)
    query = args.query

    try:
        pattern = re.compile(query, re.IGNORECASE)
    except re.error as e:
        print(f'Error: invalid regex: {e}', file=sys.stderr)
        sys.exit(1)

    #: Width of the window a body hit hands back either side of the match.
    SNIPPET_PAD = 40

    def _snippet(text: str) -> str:
        """A short window around the first match, whitespace flattened onto one line."""
        found = pattern.search(text)
        if found is None:
            return ''
        start = max(0, found.start() - SNIPPET_PAD)
        end = min(len(text), found.end() + SNIPPET_PAD)
        excerpt = ' '.join(text[start:end].split())
        if start > 0:
            excerpt = '...' + excerpt
        if end < len(text):
            excerpt = excerpt + '...'
        return excerpt

    hits = []
    for uid, node in nodes.items():
        cells = {
            'id': uid,
            'title': node.get('title', ''),
            'status': node.get('status', 'todo'),
            # The same thing `list`/`info` say (see _node_ready).
            'ready': graph._node_ready(node, data['nodes']),
        }
        if pattern.search(cells['title']):
            hits.append({**cells, 'match': 'title'} if args.verbose else cells)
            continue
        if not args.verbose:
            continue
        # A node's requirements live in its spec.md, so this is where "what a node is for" is
        # searchable; the path is the one `open` prints, never a second spelling.
        try:
            body = Path(_spec_path(uid)).read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            continue
        if not pattern.search(body):
            continue
        hits.append({**cells, 'match': 'spec', 'snippet': _snippet(body)})

    limit = args.limit if args.limit > 0 else len(hits)
    print(json.dumps(hits[:limit], ensure_ascii=False))


def cmd_open(args):
    data = _read()
    uid = _resolve_uuid(args.uuid, data)
    print(_spec_path(uid))


def cmd_validate(args):
    graph = _graph()
    data = _read()
    nodes = data['nodes']
    total = len(nodes)

    status_counts = {}
    for n in nodes.values():
        s = n.get('status', 'unknown')
        status_counts[s] = status_counts.get(s, 0) + 1

    # -- Check 1 : no cycles --
    adj = graph._adjacency(nodes)
    has_cycle, cycle_path = graph._detect_cycle(adj)
    if has_cycle:
        print('FAIL  check=no_cycles  '
              f'reason="cycle detected: {" → ".join(cycle_path)}"  '
              f'nodes={total}')
    else:
        print(f'PASS  check=no_cycles  nodes={total}')

    # -- Check 2 : no dangling references, and no edge written twice --
    # Both are read in one pass over the same cells: an edge is `uid -> dep`, and the second
    # appearance of one is a record a hand edit or a merge produced, so it is named rather than
    # silently collapsed.
    dangling = []
    duplicate = []
    seen_edges = set()
    for uid, node in nodes.items():
        for dep in node.get('dependencies', []):
            if dep not in nodes:
                dangling.append((uid, dep))
            edge = (uid, dep)
            if edge in seen_edges:
                duplicate.append((uid, dep))
            seen_edges.add(edge)
    if dangling:
        for src, dep in dangling:
            print(f'FAIL  check=no_dangling  node={src}  references={dep}')
    else:
        print('PASS  check=no_dangling')
    if duplicate:
        for src, dep in duplicate:
            print(f'FAIL  check=no_duplicate_edges  node={src}  references={dep}')
    else:
        print('PASS  check=no_duplicate_edges')

    # -- isolated, named and not judged: a node with no dependencies and no dependents is legal
    # (a graph of one is one), so this is a reading, not a verdict --
    isolated = []
    depended_on = set()
    for node in nodes.values():
        depended_on.update(node.get('dependencies', []))
    for uid, node in nodes.items():
        if node.get('dependencies') or uid in depended_on:
            continue
        isolated.append(uid)

    print(f'Total nodes: {total}')
    for s in sorted(status_counts.keys()):
        print(f'  {s}: {status_counts[s]}')
    if isolated and total > 1:
        # A graph of one node is an isolated node and nothing is wrong with it; the reading is
        # printed only when there is a graph around it to be isolated from.
        print(f'Isolated nodes ({len(isolated)}): ' + ', '.join(isolated))

    if has_cycle or dangling or duplicate:
        sys.exit(1)


# ═══════════════════════════════════════════════════════════════════════════════
#  CLI entry point
# ═══════════════════════════════════════════════════════════════════════════════

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='dag-manage.py',
        description='Manage a dependency graph (DAG) of project ideas/plugins.',
    )
    subs = parser.add_subparsers(dest='command', metavar='<command>')
    subs.required = True

    # add
    p = subs.add_parser('add', help='Add a new idea node (or a batch with --from-file)')
    # The title is one word: a node's name describes itself, and the rest of what it is for lives in
    # the spec.md the caller writes next. A second word here is a mistyped call, so the parser takes
    # it as one (`unrecognized arguments`) instead of folding it into a cell the record no longer has.
    p.add_argument('title', nargs='?', default=None, help='Node title')
    p.add_argument('--from-file', default=None, metavar='FILE',
                   help='Register a batch from a JSON file instead of a title: one node per row. '
                        'A row may carry a `ref` (a name for use inside this batch, so rows can '
                        'depend on each other), `title`, `mode`, `weight`, `depends_on` and an '
                        'optional `config` object of node-layer settings: every key is judged by '
                        'the settings chain\'s own table (it must exist, take the node layer and '
                        'pass the kind gate). The whole batch is one graph write: any bad row, '
                        'unknown dependency, invalid config key/value or cycle refuses all of it '
                        'and not a byte is written. `--cycle` colors the whole batch into one '
                        'line\'s subgraph (the line is the call\'s, never a row\'s cell). Store '
                        'temporary batch files under '
                        '`.superworker/meta/batch/` and delete them after running')
    p.add_argument('--depends-on', default=None,
                   help='Comma-separated dependency UUIDs')
    p.add_argument('--mode', choices=VALID_MODES, default=None,
                   help='Node execution mode: manual/checkpoint/auto (default: auto). '
                        'manual = a discussion node, no execute-review-fix loop; '
                        'checkpoint = the loop runs, then stops for your go-ahead; '
                        'auto = the loop runs and the line carries on by itself')
    p.add_argument('--weight', choices=VALID_WEIGHTS, default=None,
                   help='Node weight: light/standard (default: standard; the key is written only '
                        'for light). light = the conductor implements it itself and dispatches '
                        'review alone; standard = it dispatches Execute as usual')
    p.add_argument('--cycle', default=None, metavar='CYCLE',
                   help='Color the fresh node into this cycle\'s subgraph right at birth (its '
                        '`nodes` set). With a title: two serial writes, the graph first -- a '
                        'refused coloring (an unknown cycle id, or the node already belonging to '
                        'another line) leaves the node on the graph, reading `unassigned`, taken '
                        'in later with `cycle add`. With `--from-file`: the whole batch, one '
                        'lock, the graph first, and an unknown cycle id refuses the batch with '
                        'not one byte written. A node added without the flag stays `unassigned` '
                        'too: visible in `list`, scheduled by nothing')
    p.add_argument('--inserted-by', dest='inserted_by', default=None, metavar='IDENTITY',
                   help='The dedupe identity a plugin-inserted node carries (its `inserted_by` '
                        'cell): the insertion package hands it over; a person-added node lands '
                        'no such cell')
    p.set_defaults(func=cmd_add)

    # split
    p = subs.add_parser('split', help='Replace one not-yet-started node with a subgraph')
    p.add_argument('uuid', help='Node UUID (the node being replaced)')
    p.add_argument('--from-file', required=True, metavar='FILE',
                   help='The replacement subgraph as a JSON file: one row per node in the same '
                        'shape `add --from-file` takes (a row may carry a `ref` this file\'s own '
                        '`depends_on` can name, ids already on the graph for anything else, and '
                        'an optional `config` object of node-layer settings, judged by the same '
                        'table `add --from-file` reads). Only a node that has not started yet can '
                        'be replaced (todo or shelved, '
                        'held by no line, walked in no line\'s path): the rows that wait on no '
                        'other row of the file inherit the old node\'s upstreams, the rows nothing '
                        'in the file waits on take over its downstreams, the rows land with the '
                        'old node\'s status, and a line that colored the old node in colors the '
                        'batch in instead. The node being replaced leaves the graph the way `rm` '
                        'takes a node: its node directory and its `spec.md` (when one was written) '
                        'are removed with it, and no spec.md is written for the new nodes. One '
                        'graph write and one line-account write under the one lock; any bad row, '
                        'unknown dependency, invalid config key/value or cycle refuses the whole '
                        'call with not one byte written. Store temporary subgraph files under '
                        '`.superworker/meta/batch/` and delete them after running')
    p.set_defaults(func=cmd_split)

    # rm
    p = subs.add_parser('rm', help='Remove an idea node')
    p.add_argument('uuid', help='Node UUID')
    p.add_argument('--force', action='store_true',
                   help='Force removal even if depended on')
    p.set_defaults(func=cmd_rm)

    # update
    p = subs.add_parser('update', help='Update the title, mode or weight')
    p.add_argument('uuid', help='Node UUID')
    p.add_argument('--title', default=None, help='New title')
    p.add_argument('--mode', choices=VALID_MODES, default=None,
                   help='New execution mode: manual/checkpoint/auto')
    p.add_argument('--weight', choices=VALID_WEIGHTS, default=None,
                   help='New weight: light/standard (standard drops the key)')
    p.set_defaults(func=cmd_update)

    # depend
    p = subs.add_parser('depend', help='Add a dependency edge')
    p.add_argument('uuid', help='Node UUID that depends on --on')
    p.add_argument('--on', required=True, help='Dependency UUID')
    p.set_defaults(func=cmd_depend)

    # undepend
    p = subs.add_parser('undepend', help='Remove a dependency edge')
    p.add_argument('uuid', help='Node UUID')
    p.add_argument('dep', nargs='?', default=None,
                   help='Dependency UUID to remove (positional)')
    p.add_argument('--from', dest='from_', default=None,
                   help='Dependency UUID to remove (flag, alternative to positional)')
    p.set_defaults(func=cmd_undepend)

    # status
    p = subs.add_parser('status', help='Set node status')
    p.add_argument('uuid', help='Node UUID')
    p.add_argument('status', metavar='{todo,shelved,completed}',
                   choices=VALID_STATUSES,
                   help='New status: todo | shelved | completed. todo = in play, not delivered '
                        '(a node a cycle is working on is still todo); shelved = out of play, '
                        'waiting for a human (never ready, never recommended; release with '
                        'status <uuid> todo); completed = delivered')
    p.set_defaults(func=cmd_status)

    # approve
    p = subs.add_parser('approve',
                        help="Record that a human approved one node's delivery")
    p.add_argument('uuid', help='Node UUID')
    p.add_argument('--at', default=None,
                   help='The moment of the approval (default: now). Written as given, in the record '
                        'timestamp shape: 2026-10-16T15:13:44.160813Z')
    p.set_defaults(func=cmd_approve)

    # revive
    p = subs.add_parser('revive',
                        help='Put a shelved node back to todo so it can run again')
    p.add_argument('uuid', help='Node UUID')
    p.set_defaults(func=cmd_revive)

    # list
    p = subs.add_parser('list', help='List the graph as thin lines under status headings')
    p.add_argument('--ready', action='store_true',
                   help='Only show ready nodes (todo, with every dependency completed)')
    p.add_argument('--status', nargs='+', metavar='{todo,shelved,completed}',
                   choices=VALID_STATUSES,
                   help='Filter by status(es): --status todo shelved completed')
    p.add_argument('--all', '-a', action='store_true',
                   help='Include completed nodes; without it the listing is the unfinished graph '
                        '(todo, shelved). An explicit --status names its own answer and outranks '
                        'both')
    p.add_argument('--verbose', '-v', action='store_true',
                   help='The whole structured row per node, dependencies and dependents '
                        'included, instead of the thin lines')
    p.add_argument('--limit', '-n', type=int, default=0,
                   help='Max items to output (0 = unlimited)')
    p.set_defaults(func=cmd_list)

    # info
    p = subs.add_parser('info', help='Show node details')
    p.add_argument('uuid', help='Node UUID')
    p.add_argument('--verbose', action='store_true',
                   help='Extended fields')
    p.set_defaults(func=cmd_info)

    # context
    p = subs.add_parser('context', help='Show full upstream/downstream context of a node')
    p.add_argument('uuid', help='Node UUID')
    p.set_defaults(func=cmd_context)

    # search
    p = subs.add_parser('search',
                        help='Search nodes by regex; titles by default, spec bodies with --verbose')
    p.add_argument('query',
                   help="Regex pattern (case-insensitive). Always quote: search 'IYL|loading'")
    p.add_argument('--limit', '-n', type=int, default=5,
                   help='Max results (0 = unlimited)')
    p.add_argument('--verbose', action='store_true',
                   help='Deep tier: also read each candidate\'s spec.md and match its body; hits '
                        'say where they matched (title / spec) and body hits carry an excerpt. The '
                        'default tier matches titles only and opens no file under the node '
                        'directories')
    p.add_argument('--active-only', action='store_true',
                   help='Exclude completed nodes from results')
    p.set_defaults(func=cmd_search)

    # open
    p = subs.add_parser('open', help='Print absolute spec.md path')
    p.add_argument('uuid', help='Node UUID')
    p.set_defaults(func=cmd_open)

    # validate
    p = subs.add_parser('validate', help='Validate graph integrity')
    p.set_defaults(func=cmd_validate)

    # help
    subs.add_parser('help', help='Show the full usage reference')

    return parser


def main():
    # Node titles go out as JSON, and this script's stdout encoding follows the console code page
    # (GBK by default on this machine). The caller (conduct_pipeline.py) decodes as UTF-8, and a GBK
    # byte stream makes its reader thread throw UnicodeDecodeError and stdout become None -- the
    # pipeline's first round boundary dies right there. Every entry point does the same reconfigure
    # itself (stderr too: the error text carries non-ASCII as well).
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    # The project is recognized here once: `configure()` pins the ledger, and this run of the
    # command reads and writes by it.
    configure(_resolve_project_root(Path.cwd()))
    parser = _build_parser()
    args = parser.parse_args()
    if args.command == 'help':
        # `help` and `--help` print the same body: the verbs, flags and values are the ones in this
        # parser.
        parser.print_help()
        return
    if args.command == 'add':
        # A batch carries the rows' own fields, so a per-node option alongside it has nothing to
        # shape: one title or one file, and the rows' cells instead of the flags. The one exception
        # is `--cycle`, which is not a row cell but the line the whole batch is born into -- one
        # batch names one line, exactly as one `add` names one line.
        if args.from_file is not None and args.title is not None:
            p = parser._subparsers._group_actions[0].choices['add']
            p.error('give either a title or --from-file')
        if args.from_file is not None:
            alongside = [flag for flag, value in (
                ('--depends-on', args.depends_on), ('--mode', args.mode),
                ('--weight', args.weight),
                ('--inserted-by', args.inserted_by))
                if value is not None]
            if alongside:
                p = parser._subparsers._group_actions[0].choices['add']
                p.error(f'--from-file takes the rows\' own fields; drop {", ".join(alongside)}')
    args.func(args)


if __name__ == '__main__':
    main()
