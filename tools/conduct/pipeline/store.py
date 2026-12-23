"""The read layer over one project's `.superworker/`.

State, signals, the DAG, the instructions and each node's own text all live in `<project>/.superworker/`,
and they are read here. A project either commits that directory or keeps it to itself; nothing in

this module cares which. The settings are read here as well, and they are the one thing on this page
that is not this tool's own record: `sw config` owns the chain that resolves them, and what this side
takes is its result -- one knob's effective value, or the layer it came from (the doors are at the
bottom of this file, borrowed from `state/knobs.py`). What is not part of the record is the dispatch
plumbing -- `meta/launch/`, the session notes, the claim/started markers, the broken-chain marker
-- which is why `meta_dir()` is the other door this module offers. One loader per file, each
returning what is on disk, or an empty shape when the file is absent. The read itself, and the
wording a record that cannot be read gets, is `tools/shared/jsonio.py`'s: it raises
`JsonReadError` and the caller handles it.


A cycle record in `state.json` is the whole of a cycle -- its identity, where it is now, and the
path it has walked:

    {"id": ..., "title": ...,
     "holding": [{"id": "<uuid>", "since": "..."}],
     "path": [{"node": "<uuid>", "started_at": "...", "ended_at": "...", "result": "completed"}],
     "nodes": ["<uuid>", ...], "kind": "art",
     "policies": {"when_shelved": "stop", "parallel": 2}}

`holding` is how many nodes this line carries at once: the claim goes in there and the line's
`parallel` decides how many fit (`_holding_of` / `_holding_ids`, borrowed from `state/store.py`, are
the one reading of it). `nodes` is the line's **subgraph** -- the work it owns, colored in
explicitly (`cycle start --nodes` / `cycle add` / `hold`); only nodes in the set are ever picked.
`kind` is the line's declared work kind (`code` is the default and writes no key). A line carries no
status: it runs while it holds nodes, and waits while a stop gate stands -- the five-state reading
(`cycle_derived_state`) is derived, and the record's only stored flag is the explicit `paused` bit.

How a node's own work is split never was the pipeline's business, and neither is how many sessions a
node took.

The graph has three statuses, `todo` / `shelved` / `completed`. Two labels are DERIVED and never
stored: `ready` (a `todo` node whose dependencies are all `completed` and which no cycle holds) and
`running` (a `todo` node a cycle holds). The graph tool stays single-table, so the join that turns
"a node some cycle holds" into `running` lives here, in the readers that know both records.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

# Bootstrap: the loader is fetched by path too, so each file has to carry this bit itself (see
# `shared/loader.py`).
SHARED = Path(__file__).resolve().parents[2] / 'shared'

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
    """`tools/shared/ledger.py`: where `.superworker/` lands and where those two settings files land -- one
    source."""
    return _loader().load_shared('ledger')

#: The settings file's name: its one source is `tools/shared/ledger.py`, and this package only
#: receives that value (the package's `__all__` takes it).
_FROM_LEDGER = {'CONFIG_NAME': 'CONFIG_NAME'}


def __getattr__(name: str):
    """The few names this module takes from their one source (see `_FROM_LEDGER`)."""
    if name in _FROM_LEDGER:
        return getattr(_ledger(), _FROM_LEDGER[name])
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


# ── the writer package's own files, borrowed ─────────────────────────────────
# A cycle's policy table and algorithms live in `state/cycles.py` (that side owns writing the
# record's `policies` cell), and holding's canonical reading lives in `state/store.py` (that side
# owns the claim's reads and writes). This side only reads them, so it takes them from the one
# source rather than keeping its own copy: two copies drifting apart is how "a line is configured
# for `zcode` but read as unconfigured" and "two lines grab the same slot" come about.
#
# Both packages are loaded by path, and importing each other would wind a cycle, so what is taken is
# the **file**: through this tree's one loader (`tools/shared/loader.py`), giving the two files a
# package name of this package's own in `sys.modules` -- the `from .store import ...` opening
# `cycles.py` needs a package to resolve against, and `state/__init__.py` need not run (it pulls in
# every layer of the writing side, and here only two files are wanted).
#
# The boundary of this borrowing: **the two packages each load the same file** (registering it under
# their own name), so this process holds two module objects and the tables read out of them are
# **equal by value** (cases pin the `POLICY_*` tables with `==`), while a cross-package `is` does
# not hold -- nobody should compare these two with `is`. To change the table, change the file
# `state/cycles.py` itself and this side follows; copying it again here is the same drift in two
# places.

_STATE_DIR = Path(__file__).resolve().parent.parent / 'state'
_STATE_PKG = 'sw_pipeline_state_source'


def _state_module(name: str):
    """`state/<name>.py`, loaded by path, one copy of each file per process."""
    if _STATE_PKG not in sys.modules:
        package = types.ModuleType(_STATE_PKG)
        package.__path__ = [str(_STATE_DIR)]
        sys.modules[_STATE_PKG] = package
    loader = _loader()
    if name != 'store':                 # `cycles.py`'s first line is `from .store import ...`
        loader.load_by_path(f'{_STATE_PKG}.store', _STATE_DIR / 'store.py',
                            register=True, reuse=True)
    return loader.load_by_path(f'{_STATE_PKG}.{name}', _STATE_DIR / f'{name}.py',
                               register=True, reuse=True)


_STATE_CYCLES = _state_module('cycles')
_STATE_STORE = _state_module('store')
_STATE_KNOBS = _state_module('knobs')
_STATE_FORK = _state_module('fork')

#: The policy tables and algorithms: `state/cycles.py`'s one source, of which this is only another
#: door. The folded tables answer for the folded knobs; the subgraph, the kind, the pause bit, the
#: derived archive and the default-line pointer are that file's readings too.
POLICY_DEFAULTS = _STATE_CYCLES.POLICY_DEFAULTS
POLICY_VALUES = _STATE_CYCLES.POLICY_VALUES
POLICY_COUNTS = _STATE_CYCLES.POLICY_COUNTS
POLICY_NUMBERS = _STATE_CYCLES.POLICY_NUMBERS
POLICY_WORDS = _STATE_CYCLES.POLICY_WORDS
POLICY_WORD_CHOICES = _STATE_CYCLES.POLICY_WORD_CHOICES
cycle_policy = _STATE_CYCLES.cycle_policy
cycle_nodes_of = _STATE_CYCLES.cycle_nodes_of
cycle_unfinished = _STATE_CYCLES.cycle_unfinished
cycle_archived = _STATE_CYCLES.cycle_archived
cycle_drain_ready = _STATE_CYCLES.cycle_drain_ready
cycle_sink_ids = _STATE_CYCLES.cycle_sink_ids
cycle_empty_subgraph_reason = _STATE_CYCLES.cycle_empty_subgraph_reason
drop_node_from_cycles = _STATE_CYCLES.drop_node_from_cycles
cycle_paused = _STATE_CYCLES.cycle_paused
cycle_schedule_block = _STATE_CYCLES.cycle_schedule_block
default_cycle_id = _STATE_CYCLES.default_cycle_id
resolve_default_cycle = _STATE_CYCLES.resolve_default_cycle

#: Which line a node is held by right now: holding's canonical reading, whose one source is
#: `state/store.py`.
_holding_of = _STATE_STORE._holding_of
_holding_ids = _STATE_STORE._holding_ids

# ── the stored vocabularies, and the derived labels ──────────────────────────
# What is read in is the word on disk, and that is what is written out too: a word outside the
# vocabulary is read literally, and the tool never guesses one for it (the same convention as
# `dag-manage.py`).
#: Node status: `todo` is in play and not delivered (a node some cycle is running is still todo),
#: `shelved` is out of play waiting for a human, `completed` is delivered.
#: A line carries no status of its own: it runs while it holds nodes, and that is read off the
#: holding, not off a stored word.
#: Node execution mode: `manual` is a discussion slot (no execute→review→fix loop), `checkpoint`
#: runs the loop but the close stops and waits for a human to say continue, `auto` has the close
#: open the next node itself. Those three words are all of them.
#: The fallback for a node that does not write a mode, the same word as `dag-manage.py`'s
#: DEFAULT_MODE.
DEFAULT_MODE = 'auto'


def normalize_mode(mode: str | None) -> str:
    """The word on disk, or (when none is written) the `auto` fallback -- the one spelling of that
    fallback.

    Reading the disk back (`load_dag`), taking the value (`nodes.mode_for`) and the stop criterion
    (`planner.stop_criterion`) all come through here: adding a mode word is finished by changing
    this one place.
    """
    return mode or DEFAULT_MODE


# ── paths / read layer ───────────────────────────────────────────────────────

def ledger_dir(project: Path) -> Path:
    """`<project>/.superworker/`: everything this tool writes for one project lives under it."""
    return _ledger().ledger_dir_for(project)


def meta_dir(project: Path) -> Path:
    """The dispatch plumbing under the ledger, `<project>/.superworker/meta/`.

    Launch prompts, claim/started markers, the broken-chain marker and the session notes live here
    -- none of them is part of the record `.superworker/` keeps, which is why this is its own door.
    `.superworker/.gitignore` keeps `meta/` out of both the project's history and the ledger's own.
    """
    return _ledger().meta_dir_for(project)


def host_capability_path(project: Path) -> Path:
    """Where this machine's host states what it can do for a dispatch: `<record>/meta/host.json`.

    The writing half is the other tree's host (an acceptance review forked from a routing
    conversation is a move only that side can make); the shape both trees judge alike, and the
    plugin that reads the grounds of a fork takes the file from here, never spelled a second time.
    """
    return meta_dir(project) / 'host.json'


def route_session_path(project: Path, cycle_id: str) -> Path:
    """One line's route-session anchor: `<record>/meta/routes/<line>.json`.

    Machine-local like the capability statement above: it records which conversation routed that
    line, and only the host that wrote it can say so.
    """
    return meta_dir(project) / 'routes' / f'{cycle_id}.json'


def read_cycles(project: Path) -> list:
    """The line records of one project, each `holding` normalized to the canonical `[{id, since}]`
    shape: the one reading of `state.json` for a plugin that judges lines.

    The document is read the way this side always reads it (`load_state`: absent or malformed cells
    fall back, entries that are not line records drop), and the claim's two on-disk shapes are
    normalized once here (`_holding_of`, whose one source is `state/store.py`) -- a plugin takes the
    table and judges neither the document's shape nor a claim's spelling a second time.
    """
    state = load_state(project)
    out = []
    for cycle in state.get('cycles') or []:
        if isinstance(cycle, dict):
            out.append({**cycle, 'holding': _holding_of(cycle)})
    return out


def worktree_dir(project: Path, node_id: str | None):
    """One node's parallel worktree checkout (`state/fork.py`'s one spelling:
    `<record>/worktrees/<short id>`), or `None` when no id is in hand -- no id names no area."""
    if not node_id:
        return None
    return _STATE_FORK.worktree_path(project, node_id)


# ── the settings: the knob chain, read through its one table ─────────────────
# A project's and a machine's settings are not this pipeline's: `sw config` owns the chain that
# resolves them (node -> cycle -> project -> global -> factory default), and the pipeline only reads
# cells of it. So the table and the resolution stay on the writing side (`state/knobs.py`), and this
# side takes five doors onto them -- another copy of the kinds or of the precedence here is how "it is
# configured but read as unconfigured" starts.
#
# The two layer paths stay, as doors of their own: a caller that has to name *where* a value would be
# written asks them, and the answer comes from the ledger contract (`shared/ledger.py`).


def global_config_path() -> Path:
    """This machine's layer of settings, `~/.superworker/config.json` -- the same one `sw config set
    --global` writes.

    Where it lands is given by the one source (`shared/ledger.py`'s `home_config_path`, where the
    `SUPERWORKER_HOME_DIR` sandbox switch is read too): the reading side and the writing side therefore
    resolve the same "home".
    """
    return _ledger().home_config_path()


def project_config_path(project: Path) -> Path:
    return _ledger().config_path_for(project)


def knob_specs() -> dict:
    """Every knob the core and the installed plugins declare, from `state/knobs.py`'s one table."""
    return _STATE_KNOBS.specs()


def knob_shadows() -> list:
    """The declared knobs the built-in table already owns: one problem sentence per collision.

    The merge keeps the built-in cell, so a declaration that claims one of those names is unreachable
    and its own summary is misleading. Nothing else sees both tables, so the doctor asks this door:
    the runtime goes on (tolerance), and the report lands where a broken declaration belongs
    (strictness).
    """
    return _STATE_KNOBS.shadowed()


def resolve_knob(project, key: str, cycle=None, node: str | None = None):
    """One knob's effective value -- the bare value, `None` when no layer states it.

    `cycle` is the cycle record itself (not an id) and `node` is a node id: the chain's two narrowest
    layers hang on a record and on one node's run, and this side always holds the record already.
    """
    return _STATE_KNOBS.resolve_knob(project, key, cycle=cycle, node=node)


def knob_sources(project, cycle=None, node: str | None = None) -> dict:
    """Which layer each knob's effective value came from: `{key: source}` (the "value + layer" pair)."""
    return _STATE_KNOBS.knob_sources(project, cycle=cycle, node=node)


def ticket_readings(project, cycle, node: str | None = None) -> list:
    """The reading keys a worker is asked for: the declarations' `ticket` readings whose own threshold
    is in force on the chain -- some layer states it, or the declaration gives it a factory default.

    A threshold with neither would be measured for nothing, so the list narrows to the readings that
    are really in play. `node` is the node this ask is about, when the caller has one -- the form
    does, and the closing judgement resolves with it, so the two readers of one threshold agree on
    which layers count. The words each reading is asked with belong to its declaration, not here.
    """
    return _STATE_KNOBS.ticket_readings(project, cycle, node=node)


# ── session notes: which conversation produced a node, which ones ran it ──────
# `.superworker/meta/sessions/<node id>.json`. Machine-local by design: a session id is only meaningful on
# the machine that opened it, so it stays out of the shared record. The shape lives in
# `tools/shared/session-note.py`.

SESSION_NOTE_PY = SHARED / 'session-note.py'

#: This module's own "the caller left `at` out" marker: it means "let the note decide", which is
#: `tools/shared/session-note.py`'s NOW (the moment of the call). An importer that does not know when
#: a session was opened passes `at=None` instead, and the note keeps `null`.
_NOTE_NOW = object()


def _jsonio():
    """`tools/shared/jsonio.py`: the tree's one reader and atomic writer for these JSON records."""
    return _loader().load_shared('jsonio')


def _session_note():
    """`tools/shared/session-note.py` -- one module for every caller in this process.

    By path, like every other cross-file reference in this tree: nothing puts `tools/` on `sys.path`,
    so there is no name to import it by. The note keeps no state of its own, so callers share one.
    """
    return _loader().load_shared('session-note')


def session_note(project: Path, node_id: str) -> dict:
    """One node's note: the discussion it came from, and the sessions that ran it."""
    return _session_note().read(project, node_id)


def session_notes(project: Path) -> dict:
    """Every note under this ledger, keyed by node id -- the listing reader's door."""
    return _session_note().notes(project)


def note_session(project: Path, node_id: str, role: str, session: str, host: str | None = None,
                 at=_NOTE_NOW, source: str | None = None) -> bool:
    """Note one session under one role. True when the note changed; a repeat is a no-op.

    `at` left out records the moment of the call; `at=None` records "not known" (an import from a
    record that no longer carries the time). Raises on a real write error: each caller decides for
    itself whether a missing note is worth failing for (a spawn is not; an import is).
    """
    module = _session_note()
    extra = {} if at is _NOTE_NOW else {'at': at}
    return module.append(project, node_id, role, session, host=host, source=source, **extra)


def load_state(project: Path) -> dict:
    data = _jsonio().read_json_strict(ledger_dir(project) / 'state.json', 'state.json')
    # The one reading of state.json's shape (`state/store.py`'s): a document that is not an object
    # raises (this side's callers catch and report), table cells that are not line records drop.
    return _STATE_STORE._normalize_state(data, refuse=False)


def cycle_parallel(project, cycle=None) -> int:
    """The width one line claims at, read off the chain's one reading (`knobs.resolve`): the line's
    own slot when the record states one, then the project layer, the machine layer, and the factory
    default underneath. The knob's own gate has already judged every value the chain lays on, so
    the answer is always a number of at least one -- the callers read it and none of them guards
    the kind a second time. The readings that plan a line's moves (`cycle start`'s opening pin,
    the planner's slot count) read the width here, and nowhere else."""
    value = resolve_knob(project, 'parallel', cycle=cycle)
    return value if isinstance(value, int) and value >= 1 else 1


def cycle_when_shelved(project, cycle=None) -> str:
    """What one line does when a node comes back not delivered, read off the chain's one reading
    (`knobs.resolve`): the line's own slot when the record states one, then the project layer, the
    machine layer, and `stop` underneath. The knob's own gate has already judged every value the
    chain lays on, so the answer is always one of the two words -- the callers read it and none of
    them guards the kind a second time. The readings that judge a non-delivery (the stop gate, the
    close's carry-on decision, the policy sets the cycle group prints) read it here, and nowhere
    else."""
    value = resolve_knob(project, 'when_shelved', cycle=cycle)
    return 'continue' if value == 'continue' else 'stop'


def load_signal(project: Path, cycle_id: str, node_id: str) -> dict | None:
    return _jsonio().read_json_strict(ledger_dir(project) / 'signals' / cycle_id / f'{node_id}.json',
                                      f'signals/{cycle_id}/{node_id}.json')


def load_dag(project: Path) -> dict:
    """The graph, with every node's mode filled in when the record leaves it out.

    The STATUS word is read exactly as it is on disk: the words are the ones `dag-manage.py` writes,
    because two tools disagreeing about one word is the shape of bug this reader exists to prevent.
    """
    data = _jsonio().read_json_strict(ledger_dir(project) / 'ideas.json', 'ideas.json') or {'nodes': {}}
    for node in (data.get('nodes') or {}).values():
        if isinstance(node, dict):
            node['mode'] = normalize_mode(node.get('mode'))
    return data


def resolve_node_key(spelling: str, keys) -> str | None:
    """One id spelling resolved on the ids a gate judges -- the graph's unique-prefix reading,
    read over the set that reading acts on (the graph tool's `_resolve_uuid` is the same judgement
    at its own CLI, over the whole table).

    A full id is taken as it is, and a prefix long enough to be unique is taken too, so an
    eight-character citation lands everywhere below as the full id. A prefix matching several keys
    is refused (`ValueError`; letting the tool guess one slot would corrupt another slot's record),
    and one matching none comes back as `None`: the caller's gates then answer with the spelling as
    it came, which is what a refusal should name -- the caller's own word.
    """
    keys = [str(k) for k in (keys or {})]
    if spelling in keys:
        return spelling
    matches = [k for k in keys if k.startswith(spelling)]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ValueError(f'"{spelling}" matches multiple nodes ({", ".join(matches)})')
    return None


def running_cycles(state: dict) -> list:
    """The lines that hold at least one node right now -- the stateless reading of "is running".

    A line is not a status on a record: it runs while it has work in its hand. Why a line stopped
    is not worth keeping in the record (the reason at the moment it stopped is).
    """
    return [c for c in state.get('cycles', []) if _holding_ids(c)]


def find_cycle(state: dict, cycle_id: str | None) -> dict | None:
    """The line this call is about: the one named, or the default line.

    The named reading is exact: an id that is not on the record answers `None`. The unnamed reading
    is the default line (`state/cycles.py`'s one derivation, borrowed here): the explicit pointer
    first (`state.json`'s top-level `current`, what `cycle start` wrote), the single line holding
    nodes underneath it; none reads as "no default", and several is `None` here -- the plan folds
    that absence into its ask_user answer, naming the candidates."""
    cycles = state.get('cycles', [])
    if cycle_id:
        for c in cycles:
            if c['id'] == cycle_id:
                return c
        return None
    return resolve_default_cycle(state)


def cycle_path(cycle: dict) -> list:
    """The nodes this cycle has finished, in the order it walked them."""
    return cycle.get('path') or []
