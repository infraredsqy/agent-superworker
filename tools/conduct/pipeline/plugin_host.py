"""The generic plugin host: a folder's declaration, asked at one of the three timings.

A plugin is a folder under `plugins/` with two files in it: a declaration (`plugin.json`) and an
implementation (`impl.py`). The core knows the **kinds** only -- five knob kinds, three timings
(`close` / `cycle_drain` / `dispatch`) and two actions (`insert` / `block`) -- and every name comes
from a declaration, merged and de-duplicated by the registry (`plugin_registry.py`, loaded here by
path); the method a metric names points at a skill in the plugin's own folder, which this module
never reads.

Two questions are asked of a folder, and this module is the one place they are asked:

    insertions(timing, ctx)   "is there anything you want put into the graph now?" -> offer list
    gates(timing, ctx)        "may the next step run?"                            -> reason list

Both doors have a rehearsal face beside them (`offer_preview` / `check_preview`): a reading that
writes nothing (`Context.preview`) asks the face, and a plugin that ships none is skipped for that
rehearsal with one WARNING -- it still runs at the real timing.

**Runtime tolerance, doctor strictness.** A plugin that raises is not allowed to stop somebody's
project mid-pipeline: one `WARNING:` line goes to stderr, that plugin contributes nothing this
pass, and the pipeline carries on. `sys.exit()` is the same failure written differently -- a door
may not end the process -- so `SystemExit` is caught here too, which is what the validator's live
call (`plugin_registry._live_call_problems`) already asks of every door; `KeyboardInterrupt` is
not caught, because Ctrl-C stays the human's. Most of what breaks a plugin is deterministic, and
the doctor (`sw doctor`) is where it is reported -- the same split as everywhere else in this tree:
the write side is loud about what it can prove at the moment it happens, and the runtime never
guesses.

**Two gates stand in front of every door.** `enable_knob` is enforced here, for every plugin
alike: a switch that resolves to `off` skips that plugin at that timing, whatever its
implementation would have said -- turning a plugin off is a word knob on the resolution chain
(node -> line -> project -> global -> factory default), so it needs no second mechanism and the
plugin itself does not have to know it can be turned off. Beside it stands the **dependency**: a
declaration naming parent plugins (`requires`) is asked only while every parent -- and every
parent those name in turn, the whole ancestor chain -- is installed, usable, and on with its own
`enable_knob` at the level in force. The gate is silent -- a dependency that does not hold skips
the plugin this round without a word, because "the workspace does not carry the code suite" is a
shape of the workspace, not a fault of the plugin; only a parent switch that cannot be *read*
leaves a line. A declaration without `requires` has no parent and is asked on its own merits.

**What a plugin may look at is this module's `Context`, and nothing else.** It is handed the cycle,
the node, the ticket and the graph the caller already read -- never a path to the ledger and never
`load_dag`, so a plugin cannot read the project behind the pipeline's back. The doors it is given are
the ones a judgement needs: a knob's effective value (`knob`), a number one of its declared readings
answers (`reading`: the ticket's, or the one a source it claimed computes for it -- a key a
declaration names but nobody serves reads `None`, the claim `sw doctor` reports), the unresolved
nodes (`todo` or `shelved`) one identity inserted (`nodes_inserted_by`, the dedupe judgement over
the node record's `inserted_by` cell), and the two ways to a child process (`capture` / `run`).
`spec_path` is the sixth, and it is the tree's own layout (which only `nodes.py` spells), handed over
so a plugin's generated text can name where it will land.

Beside those stand the record-tree doors (`record_dir`, `project_settings`, `worktree_dir`,
`read_cycles`, `host_capability`, `read_route_session`, `declaration`): the layouts this tree owns --
where a plugin's own record hangs, where the settings file stands, where a parallel worktree and the
two machine-local files a review's fork grounds live -- and the reading of the plugin's own
declaration. Each is the engine's spelling, handed over so a plugin folder never spells
`.superworker` itself nor carries a second reader with its own tolerance: the same byte-format and
fall-back every door here gets.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from . import seam, store
from .nodes import node_spec_path

#: `plugin_registry.py`, beside this file: loaded by path like every other neighbour, one copy per
#: process (`register` + `reuse`) -- the doctor, the CLI and a close all ask the same registry.
PLUGIN_REGISTRY_PY = Path(__file__).resolve().parent / 'plugin_registry.py'

#: What the one tolerant path prints, once per plugin per pass. One line, on stderr: stdout belongs
#: to the action.
WARNING = 'WARNING: plugin {name} {what}: {error}'

#: The door each action is asked at, and the rehearsal each owes beside it: the real timing asks the
#: real door, a rehearsal (`Context.preview`) asks the same question through the preview face -- and
#: a plugin that ships no preview face is skipped for that rehearsal with one WARNING: it still runs
#: at the real timing, which is why the skip is never a fallback onto the real door (a real door may
#: write; a rehearsal may not).
DOORS = {'insert': ('offer', 'offer_preview'), 'block': ('check', 'check_preview')}

#: The migration's own door: the one a folder answers when a record it owns carries pointers into
#: the record directory (`plan_paths_moved(change, ctx)`). The name lives beside the timing doors
#: so the runtime and the plugin contract read one spelling, not two literals. It owes no rehearsal:
#: a migration has either run or not, so there is nothing to preview -- the real door is the only
#: face.
PLAN_PATHS_MOVED_DOOR = 'plan_paths_moved'


# ── the registry, as this module asks it ────────────────────────────────────

def registry():
    """`plugin_registry.py`, loaded by path -- the one reader of the `plugins/` folders."""
    return store._loader().load_by_path('pf_plugin_registry', PLUGIN_REGISTRY_PY,
                                        register=True, reuse=True)


def _registry_or_none():
    """The registry, or `None` when it cannot be loaded at all (a degraded tree: no plugins run)."""
    try:
        return registry()
    except (OSError, ImportError) as e:
        warn('<registry>', 'unavailable', e)
        return None


def _by_timing(timing: str) -> list:
    """The plugins declaring this timing; the caller narrows by the action (the other axis)."""
    found = _registry_or_none()
    if found is None:
        return []
    try:
        return found.by_timing(timing)
    except Exception as e:                       # noqa: BLE001 -- a broken registry is not fatal
        warn('<registry>', 'could not be read', e)
        return []


def _impl_of(plugin: dict):
    """One plugin's `impl.py`, or `None` when it cannot be loaded (skipped, with a warning)."""
    name = (plugin or {}).get('name') or '?'
    found = _registry_or_none()
    if found is None:
        return None
    try:
        impl = found.impl_of(name)
    except Exception as e:                       # noqa: BLE001
        warn(name, 'could not be loaded', e)
        return None
    if impl is None:
        warn(name, 'has no usable implementation', 'impl_of() answered None')
    return impl


def _decl(plugin: dict) -> dict:
    decl = (plugin or {}).get('decl')
    return decl if isinstance(decl, dict) else {}


def warn(name: str, what: str, error) -> None:
    """One tolerance line, on stderr (`actions` prints the same line when an offer explodes later).

    The format lives here, once: the two places that skip a plugin both speak it, so a reader sees
    one spelling of "this plugin contributed nothing this pass".
    """
    print(WARNING.format(name=name, what=what, error=error), file=sys.stderr)


# ── what a plugin is allowed to see ────────────────────────────────────────

def _number(value):
    """One reading as a number, or `None`: a number is a number and nothing else.

    A bool is the JSON spelling of a decision, never 1, and a string is not parsed -- guessing a
    number out of a worker's or a tool's prose is how a threshold fires on the wrong evidence. The one
    rule both roads to a number come through (`reading`'s note lookup and a source's own function).
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _from_note(sig, key: str):
    """The number one ticket reported under `outputs.reading.<key>`, or `None` (see `_number`)."""
    outputs = (sig or {}).get('outputs') or {}
    reading = outputs.get('reading') if isinstance(outputs, dict) else None
    if not isinstance(reading, dict):
        return None
    return _number(reading.get(key))


def _read_json_soft(path: Path):
    """One JSON file read tolerantly: the parsed value, or `None` when it is not there or does not
    read. The tolerance of the machine-local files and the hand-edited settings -- an absence or a
    typo is "nothing stated here", never a stopped close."""
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


#: The declarations already read, by implementation folder: a plugin's declaration is a static fact
#: of its folder, so a parsed one is kept for the process. A `None` reading leaves no entry -- the
#: next ask really reads the file again, which is what "a declaration repaired between two calls is
#: seen on the next one" means. Shared by every context; it holds nothing of a round.
_DECLARATIONS: dict[str, dict | None] = {}


class Context:
    """Everything a plugin is handed at one timing: the state, and the few doors to it.

    The caller passes what it already read -- the cycle, the node it is judging, that node's ticket,
    the graph and the node the close had picked. Nothing here reads the project: the pipeline hands
    the graph down so a close reads it once, and a plugin cannot read it a second time behind its
    back. The one thing this class goes and asks for is the declaration behind a reading key: where a
    number comes from is the declaration's statement, and the door reads it rather than restating it.
    """

    def __init__(self, project, cycle: dict | None = None, node_id: str | None = None,
                 sig: dict | None = None, dag: dict | None = None, target: dict | None = None,
                 preview: bool = False):
        self.project = Path(project)
        self.cycle = cycle if isinstance(cycle, dict) else {}
        self.node_id = node_id
        self.sig = sig
        self.dag = dag
        self.target = target
        # The rehearsal bit: True on a reading that writes nothing (`sw plan --after`,
        # `sw settle --dry-run`, `sw dispatch --dry-run`). A plugin's own writes hang off it -- the
        # bytes a real timing lands belong to the real timing -- and the door asked is the preview
        # face beside the real one (`DOORS`).
        self.preview = bool(preview)
        # `reading`'s memories: which declaration cell stands behind a key, the number a source's
        # own function answered this pass -- so a plugin that asks twice is computed once -- and the
        # raw side of the same scan (the keys some declaration names, served or not).
        self._cells: dict = {}
        self._numbers: dict = {}
        self._computing: set = set()
        self._declared_keys: set | None = None

    def knob(self, name: str):
        """One knob's effective value, from the whole chain (node -> line -> project -> global ->
        default), or `None` when nothing states it."""
        if not name:
            return None
        return store.resolve_knob(self.project, name, cycle=self.cycle, node=self.node_id)

    def reading(self, key: str) -> float | None:
        """One declared reading's number, or `None` when there is none this pass.

        Two kinds of source, one door. A `ticket` reading -- and any key no declaration names, which
        the note may carry all the same -- is the number the worker wrote under
        `outputs.reading.<key>`. A reading drawn on a source its own declaration claims is the number
        that source computes: the declaration names the implementation function (`by`), this calls it
        with this context, and the answer is handed on untouched. A key a declaration names but whose
        source nobody serves reads `None`: the claim is the doctor's sentence, and a judgement does
        not get a number the registry has taken off the table. The core reads neither number's
        meaning -- a number is a number and nothing else: a bool is a decision, not a measurement,
        and a string is not parsed, because guessing a number out of a tool's prose is how a
        threshold fires on the wrong evidence.
        """
        if not key:
            return None
        cell = self._cell(key)
        if cell is None:
            # The ticket's own number is the answer for a key no declaration names at all: the
            # caller is asking for the number the ticket carried under that name. A key some
            # declaration names is on the raw side of the same scan -- and if the merged table took
            # it off, its source is unserved and the answer is nothing.
            return None if self._declared(key) else _from_note(self.sig, key)
        if cell.get('source') == 'ticket':
            return _from_note(self.sig, key)
        return self._computed(key, cell)

    def _cell(self, key: str):
        """The declaration cell behind one reading key, or `None` (undeclared, unserved, or no
        registry)."""
        if key in self._cells:
            return self._cells[key]
        found = _registry_or_none()
        cell = None
        if found is not None:
            try:
                cell = next((entry for entry in found.readings() if entry.get('key') == key), None)
            except Exception as e:               # noqa: BLE001 -- a broken registry is not fatal
                warn('<registry>', 'could not be read', e)
        self._cells[key] = cell
        return cell

    def _declared(self, key: str) -> bool:
        """Whether some installed declaration names this reading key, served or not."""
        if self._declared_keys is None:
            keys = set()
            found = _registry_or_none()
            if found is not None:
                try:
                    keys = set(found.declared_reading_keys())
                except Exception as e:           # noqa: BLE001 -- a broken registry is not fatal
                    warn('<registry>', 'could not be read', e)
            self._declared_keys = keys
        return key in self._declared_keys

    def _computed(self, key: str, cell: dict):
        """The number the source's own implementation computes, or `None` (one `WARNING:` at most).

        The function the claim names is called with this context -- it needs the project and the two
        ways to a child process, exactly like the timing's own door -- once per key per pass. A
        function that is missing, one that raises, and one that answers something that is not a number
        all cost this number only, the same containment every other door of a plugin gets; a function
        that asks for the number it is computing is refused the same way rather than recursing.
        """
        if key in self._numbers:
            return self._numbers[key]
        by = cell.get('by') or ''
        name = cell.get('plugin') or '?'
        value = None
        if not by:
            self._numbers[key] = None
            return None
        if key in self._computing:
            warn(name, f'asked for {key!r} while computing it', 'the number stays unknown this pass')
        else:
            self._computing.add(key)
            try:
                impl = _impl_of({'name': name})
                call = getattr(impl, by, None) if impl is not None else None
                if impl is not None and not callable(call):
                    warn(name, f'has no {by}()', f'its source for {key!r} cannot be computed')
                elif callable(call):
                    value = _number(call(self))
            except (Exception, SystemExit) as e:     # noqa: BLE001 -- tolerant here, strict in doctor
                warn(name, f'failed to compute {key!r}', e)
                value = None
            finally:
                self._computing.discard(key)
        self._numbers[key] = value
        return value

    def nodes_inserted_by(self, identity: str) -> list:
        """The ids of the unresolved nodes (`todo` or `shelved`) one identity inserted, sorted.

        The `inserted_by` cell on a node record is the one landing place of a plugin's identity
        (who asked for this node), and it is what dedupe reads: one identity has one live node at a
        time, so "is there already one of mine open" is this question. "Not settled yet" is
        `todo` **or `shelved`** -- a shelved node of this metric is still an open obligation (it
        waits for a human to revive it), and a second insertion would park a duplicate beside it
        while the first debt stays out in the open. Only `completed` frees the metric.
        """
        nodes = (self.dag or {}).get('nodes') or {}
        out = []
        for uid, node in nodes.items():
            if not isinstance(node, dict) or node.get('status') not in ('todo', 'shelved'):
                continue
            if node.get('inserted_by') == identity:
                out.append(uid)
        return sorted(out)

    def capture(self, argv) -> str:
        """Run one command and hand back its stdout (the only road to a number a tool prints)."""
        return seam.capture(list(argv), self.project)

    def run(self, argv) -> None:
        """Run one command, its effect being the point."""
        return seam.run(list(argv), self.project)

    def spec_path(self, node_id: str) -> str:
        """Where a node's own text lands -- this tree's layout, which only `nodes.py` spells."""
        return node_spec_path(self.project, node_id)

    # ── the record-tree doors ────────────────────────────────────────────────
    # The layouts this tree owns, and the readings of the two machine-local files a plugin's own
    # judgement stands on. Each spelling lives in one place (the store's doors, `nodes.py`, the
    # registry's declaration name), and the tolerance each reading carries is decided HERE, once --
    # a plugin folder never spells `.superworker` itself, and never carries a second reader of a
    # file the engine already knows how to read.

    def record_dir(self) -> Path:
        """This project's record directory (`<project>/.superworker/`): where a plugin's own record
        hangs, and the lock beside it stays the plugin's own to name."""
        return store.ledger_dir(self.project)

    def project_settings(self) -> dict | None:
        """One project's settings file as it stands (`.superworker/config.json`), or `None` when it
        is absent, unreadable or not an object.

        The file is hand-edited, so a typo in it must not stop a close -- that tolerance is decided
        here, once, instead of in every plugin that reads its own fine-grained cells out of it.
        """
        return _read_json_soft(store.project_config_path(self.project))

    def worktree_dir(self, node_id: str | None) -> str | None:
        """One node's parallel worktree checkout (`<record>/worktrees/<short id>`, the layout
        `state/fork.py` owns), or `None` when no id is in hand: no id names no area. The short
        spelling is cut here (`fork.node_short_id` is the one width) -- a plugin hands the id as it
        has it and never slices one."""
        found = store.worktree_dir(self.project, node_id)
        return str(found) if found is not None else None

    def read_cycles(self) -> list:
        """The line records of this project, each `holding` normalized to the canonical
        `[{id, since}]` shape: the one reading of `state.json` a plugin judges lines from."""
        return store.read_cycles(self.project)

    def host_capability(self) -> dict:
        """What this machine's host states it can do for a dispatch (`<record>/meta/host.json`):
        `{'path': ..., 'fork': bool}`. Absent, unreadable, or any statement other than `fork: true`
        answers `fork: false` -- an absence, never a refusal."""
        path = store.host_capability_path(self.project)
        stated = _read_json_soft(path)
        stated = stated if isinstance(stated, dict) else {}
        return {'path': path.as_posix(), 'fork': stated.get('fork') is True}

    def read_route_session(self, cycle_id: str) -> dict:
        """One line's route-session anchor (`<record>/meta/routes/<line>.json`): `{'path': ...,
        'session': ...}`. A line this machine never routed, an absent file, and one that says
        nothing usable all read `session: None`. The anchor may also carry a `host` cell (the
        other implementation's addition, the host it binds the line to); this read takes the
        session and skips unknown cells -- the downgrade judgment is unchanged."""
        path = store.route_session_path(self.project, cycle_id)
        anchor = _read_json_soft(path)
        anchor = anchor if isinstance(anchor, dict) else {}
        session = anchor.get('session')
        session = session if isinstance(session, str) and session else None
        return {'path': path.as_posix(), 'session': session}

    def declaration(self, impl_path: str) -> dict | None:
        """The declaration beside the implementation file this path names (`plugin.json`, the name
        the registry owns): the parsed object, read once per process, or `None` when it is absent,
        unreadable or not an object.

        The caller hands its own implementation file (`__file__`), never a path it spelled: where a
        plugin's declaration is and what shape it must have is the engine's reading, so the folders
        that need their own declared names do not each carry a reader. A reading that came back
        `None` leaves nothing cached -- the folder is re-scanned every round, so a declaration
        installed or repaired between two calls is seen on the next one; a parsed one is kept, the
        file being a static fact of its folder.
        """
        folder = Path(impl_path).resolve().parent
        mark = str(folder)
        if mark in _DECLARATIONS:
            return _DECLARATIONS[mark]
        decl = _read_json_soft(folder / registry().DECLARATION)
        decl = decl if isinstance(decl, dict) else None
        if decl is not None:
            _DECLARATIONS[mark] = decl
        return decl


# ── the two questions ───────────────────────────────────────────────────────

def _enabled(plugin: dict, ctx: Context) -> bool:
    """Is this plugin switched on? A plugin with no `enable_knob` always is.

    The switch is an ordinary word knob on the resolution chain, so "off" can be stated at any layer
    and the widest thing it can be stated at is the project. A switch that cannot be worked out at
    all is read as off for this pass: a plugin whose own switch is broken is not one to act on.
    """
    key = _decl(plugin).get('enable_knob')
    if not key:
        return True
    try:
        return registry().plugin_gate_on(ctx.knob(key))
    except Exception as e:                       # noqa: BLE001
        warn(plugin.get('name') or '?', f'could not read its switch {key!r}', e)
        return False


def _dependencies_hold(plugin: dict, by_name: dict, ctx: Context) -> bool:
    """Whether this plugin's dependencies hold this round: a declaration without `requires` has no
    parent (asked on its own merits); one with it is asked only while every named parent is in the
    folder table (installed; a disabled parent is not loaded at all, so it reads as absent), usable
    (a broken declaration is no parent), and on with its own `enable_knob` at the level in force. A
    parent that states no switch of its own is always on. The gate is silent by design; a parent
    switch that cannot be *read* is the one anomaly that leaves a line, naming the child that
    stayed silent because of it.

    The whole ancestor chain is walked, not recursed, and every name is marked on the way in: a
    mutual `requires` between two declarations (the closed-set check refuses a self-reference, not
    a pair) ends the walk after one pass instead of looping the round to death.
    """
    found = _registry_or_none()
    if found is None:
        return False
    visited = {plugin.get('name') or '?'}
    pending = list(found.requires_of(plugin))
    while pending:
        name = pending.pop()
        if name in visited:
            continue                # a hand-written cycle costs one pass, not a hang
        visited.add(name)
        parent = by_name.get(name)
        if parent is None or not found.usable(parent):
            return False
        pending.extend(found.requires_of(parent))
        parent_key = _decl(parent).get('enable_knob')
        if not parent_key:
            continue
        try:
            value = ctx.knob(parent_key)
        except Exception as e:                   # noqa: BLE001
            warn(plugin.get('name') or '?', f'could not read its parent\'s switch {parent_key!r}', e)
            return False
        if not found.plugin_gate_on(value):
            return False
    return True


def _usable_offer(name: str, offer):
    """One answer, normalised to the fields `actions._insertions_due` reads -- or `None`.

    The shape is checked HERE, before the graph edit exists: half an offer would fail inside
    `insertion.insert` after the close has already landed, which is the one moment the pipeline
    cannot take back. Each field is checked against the type that edit will use it as, and a wrong
    one costs the plugin this pass (one warning naming the field), exactly like a raise.

    Absent is a legal answer for every field but the two the edit cannot run without: `title` and
    `spec_of` must be stated (`fields`, `note`, `why`, `steps` read as their empty defaults), and
    a field that IS present is checked against its reader's type -- `fields` a dict, `note` and
    `why` strings, `steps` a list of strings.

    The steps an insertion action shows are the CORE's words (`actions._insertion_steps`: they carry
    the placeholder only `insertion.py` may spell, so an offer never has to state them). An offer that
    states `steps` anyway is shape-checked here and then not read.

    **The dedupe identity rides with the offer** (`identity`): the node record's `inserted_by` cell
    carries it once landed, and one identity has one live node at a time -- that cell is the whole of
    dedupe. The offer's own word wins; absent or blank reads as the plugin's name underneath (the
    identity only names the node, so a wrong one cannot corrupt anything).

    **`why` is the offer's own sentence, and `fields` is its own data.** The first is prose a reader
    sees beside the action, printed as the plugin wrote it -- so a plugin that says nothing about its
    reason says it in a string, not in a shape the core has to know. The second is a dict the core
    hands on and never interprets: what a plugin records there is for the plugin and for a `--json`
    reader, and nothing in this tree reads a key out of it.
    """
    if not isinstance(offer, dict):
        warn(name, 'returned an unusable offer',
             f'an offer is an object, got {type(offer).__name__}')
        return None
    title = offer.get('title')
    if not isinstance(title, str) or not title.strip():
        warn(name, 'returned an unusable offer', f'`title` must be a non-empty string, got {title!r}')
        return None
    spec_of = offer.get('spec_of')
    if not callable(spec_of):
        warn(name, 'returned an unusable offer',
             '`spec_of` must be a callable that builds the node\'s text')
        return None
    raw_identity = offer.get('identity')
    identity = (raw_identity.strip() if isinstance(raw_identity, str) and raw_identity.strip()
                else name)
    fields = offer.get('fields')
    if fields is None:
        fields = {}
    if not isinstance(fields, dict):
        warn(name, 'returned an unusable offer', f'`fields` must be an object, got {fields!r}')
        return None
    note = offer.get('note')
    if note is None:
        note = ''
    if not isinstance(note, str):
        warn(name, 'returned an unusable offer', f'`note` must be a string, got {note!r}')
        return None
    why = offer.get('why')
    if why is None:
        why = ''
    if not isinstance(why, str):
        warn(name, 'returned an unusable offer', f'`why` must be a string, got {why!r}')
        return None
    steps = offer.get('steps')
    if steps is None:
        steps = []
    if isinstance(steps, str) or not isinstance(steps, (list, tuple)) \
            or not all(isinstance(step, str) for step in steps):
        warn(name, 'returned an unusable offer', f'`steps` must be a list of strings, got {steps!r}')
        return None
    return {'plugin': name, 'title': title, 'identity': identity, 'spec_of': spec_of,
            'fields': dict(fields), 'note': note, 'why': why, 'steps': list(steps)}


def insertions(timing: str, ctx: Context) -> list:
    """Every insertion the plugins at this timing want now, in registry order.

    Each answer is the plugin's own: a title, the dedupe identity, a callable that builds the
    node's text, and the fields a reader is shown -- checked here (`_usable_offer`) and handed on
    as the caller's fields. Nothing is inserted here -- the graph edit is `insertion.py`'s, and the
    caller places it (`actions._insertions_due`, which also contains the text builder's eager run).

    Two gates stand in front of the door, the parent question first: the dependencies
    (`_dependencies_hold`), then the plugin's own switch (`_enabled`) -- a dependency that already
    fails is why the plugin stays silent, so its own switch is never asked -- and never warns -- on
    a round its dependency closed the door.
    """
    offers = []
    found = _registry_or_none()
    by_name = {} if found is None else {row.get('name'): row for row in found.load_all()}
    for plugin in _by_timing(timing):
        if _decl(plugin).get('action') != 'insert':
            continue
        name = plugin.get('name') or '?'
        if not _dependencies_hold(plugin, by_name, ctx) or not _enabled(plugin, ctx):
            continue
        door = DOORS['insert'][1 if ctx.preview else 0]
        impl = _impl_of(plugin)
        if impl is None or not hasattr(impl, door):
            if impl is not None:
                if ctx.preview:
                    warn(name, f'has no {door}()',
                         'the rehearsal skips it -- it still runs at the real timing')
                else:
                    warn(name, 'has no offer()', 'the timing it declares cannot be served')
            continue
        try:
            offer = getattr(impl, door)(ctx)
        except (Exception, SystemExit) as e:     # noqa: BLE001 -- tolerant at runtime, strict in doctor
            warn(name, 'failed', e)
            continue
        if not offer:                            # None / {} / False: "nothing from me this pass"
            continue
        usable = _usable_offer(name, offer)
        if usable is not None:
            offers.append(usable)
    return offers


def gates(timing: str, ctx: Context) -> list:
    """One reason string per plugin that says "not now"; an empty list is a green light.

    Gates combine with **and**: any one saying no is no. A gate that raises is skipped (its own
    failure is not a reason to stop somebody's line), and the reason it carries is prose for a
    human. The same two gates stand in front of this door as stand in front of an offer's
    (`_dependencies_hold`, then `_enabled`).
    """
    reasons = []
    found = _registry_or_none()
    by_name = {} if found is None else {row.get('name'): row for row in found.load_all()}
    for plugin in _by_timing(timing):
        if _decl(plugin).get('action') != 'block':
            continue
        name = plugin.get('name') or '?'
        if not _dependencies_hold(plugin, by_name, ctx) or not _enabled(plugin, ctx):
            continue
        door = DOORS['block'][1 if ctx.preview else 0]
        impl = _impl_of(plugin)
        if impl is None or not hasattr(impl, door):
            if impl is not None:
                if ctx.preview:
                    warn(name, f'has no {door}()',
                         'the rehearsal skips it -- it still runs at the real timing')
                else:
                    warn(name, 'has no check()', 'the timing it declares cannot be served')
            continue
        try:
            reason = getattr(impl, door)(ctx)
        except (Exception, SystemExit) as e:     # noqa: BLE001
            warn(name, 'failed', e)
            continue
        if reason:
            reasons.append(str(reason))
    return reasons


# ── the migration's cross-record door ────────────────────────────────────────

def plan_path_handover(project):
    """The migration's cross-record step, asked of the plugin that owns that record, as one
    callable -- or `None` when no installed folder carries the door.

    `migrate` renames the record directory, and a record another module owns may carry pointers into
    it -- stored `plan_path` values do. Such a record belongs to its own plugin, and the engine
    reads no byte of it -- so the move is handed to whoever declares the door
    (`PLAN_PATHS_MOVED_DOOR`), and each folder's own writer counts the values still naming the old
    directory and repoints them under its own lock. What the callable answers is the two counts the
    migration's report carries, summed over the folders that carry the door.

    The two gates that stand before a timing door stand before this one too, in the only form they
    can take here: the folder has to be usable (a readable declaration with no problem of its own)
    and loadable -- a plugin's own switch cannot be read without a line in hand, and a migration is
    nobody's line. A folder without the door says nothing: the migration reports the step as undone
    rather than reading the record behind its owner's back. A door that raises is the caller's to
    name -- the counts are the answer, and half an answer is not one.
    """
    found = _registry_or_none()
    if found is None:
        return None
    doors = []
    for plugin in found.load_all():
        try:
            usable = found.usable(plugin)
        except Exception:                        # noqa: BLE001 -- a broken registry read is not fatal
            usable = False
        if not usable:
            continue
        name = plugin.get('name') or '?'
        impl = _impl_of(plugin)
        door = getattr(impl, PLAN_PATHS_MOVED_DOOR, None) if impl is not None else None
        if callable(door):
            doors.append((name, door))
    if not doors:
        return None
    ctx = Context(project)

    def handover(change: dict) -> dict:
        pending = rewritten = 0
        for name, door in doors:
            reading = door(change, ctx)
            if not isinstance(reading, dict):
                warn(name, 'answered the plan-path door with no counts', reading)
                continue
            count = reading.get('pending')
            pending += count if isinstance(count, int) and not isinstance(count, bool) else 0
            count = reading.get('rewritten')
            rewritten += count if isinstance(count, int) and not isinstance(count, bool) else 0
        return {'pending': pending, 'rewritten': rewritten}

    return handover
