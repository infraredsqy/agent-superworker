"""The knobs: one name, one chain, and where an effective value came from.

A **knob** is one named setting this tree reads. There are five kinds and no others: `number` (a
decimal), `integer` (a positive whole number), `count` (a whole number 0 and up, or the one word
`unlimited` for "no bound at all"), `word` (one of a small vocabulary, when the knob names one), and
`switch` (`on` / `off`). Which knobs exist is two tables merged: `BUILTIN` below -- the
settings the core itself needs -- and whatever the installed plugins declare, which `specs` takes
from `pipeline/plugin_registry.py` and merges in. No plugin's name appears in this file: a
plugin's knobs arrive as data, and the merge is what makes one name reachable from every door
(writing-side validation, `--help`'s candidates, the ticket form, the doctor).

**Narrow beats wide.** A value lives on one chain, and the first layer that states it wins:

    node      `<project>/.superworker/nodes/<id>/config.json`   one node's own run
    cycle     the cycle record's `policies`            one line of work
    project   `<project>/.superworker/config.json`              travels with the project
    global    `~/.superworker/config.json`                      travels with this machine
    factory   `BUILTIN` / the declaration's `default`  where it lands when nobody says anything

The same name on several layers at once is legal and resolves deterministically. What every reading
has to carry is the pair -- **the effective value and the layer it came from** -- because "I set it,
why is it not in force" is the one question this chain owes an answer to: `resolve` hands back the
pair, and the labels the command line prints come from `source_label`.

**Which layers a knob takes is the knob's own cell** (`layers`), not a property of the chain. A
built-in *setting* is how this project and this machine behave -- `max_agents` is not a property of
one line or of one node's run, and neither reader asks those layers -- so it takes the two wide ones
only (`SETTING_LAYERS`). The line's own knobs are the mirror image in two grades: a **folded** knob
(`spawner`) takes the line layer only, and every reader of one truncates the chain to the line
record; a **chain** knob takes the wide layers too     ('cycle', 'project', 'global') -- `when_shelved`, `parallel` and `worktree_mode`: the line,
then the project, then the machine (`parallel` goes on to the factory 1, `when_shelved` to `stop`,
`worktree_mode` to `fork` in a git project and `off` otherwise); `model`: the line, then the
project -- the spawner side answers what is left) --
the line's slot sits on top of the fall-through, and the plan's slot count, a line's opening pin and
the shelved stop gate read the whole chain. The convergence knobs
(`node_review_rounds` / `on_review_limit`) take all four: one node, one line, one project or the
machine can carry its own ceiling. A knob a plugin declares is read through the whole chain by the
plugin host, so it takes all four unless its own declaration narrows the set (`layers`, copied in by
`plugin_registry.knob_specs`). A value hand-written into a layer the knob does not take is
*reported* when that layer file is read and never quietly ignored: a setting nobody reads is exactly
the complaint this table exists to end.

`worktree_mode`'s factory value is a condition rather than a constant (`fork` in a git project, `off`
otherwise), so its cell states no default and `default_of` computes it. A knob with no default at all
(a plugin's threshold) has no factory value: "not configured" is its resting state, and it reads as
`None` until some layer states it. A declared knob's cell always states one, and `null` is its
spelling for that rest -- a declaration leaving the cell out is a declaration problem, not a
resting state.

The two write-side rules that are not obvious:

  * **A layer file that cannot be read stops the call.** A mis-written setting quietly falling back
    to the factory value makes that knob look "never configured" while it is in fact configured
    wrongly -- so `read_layer` prints what is wrong and exits. The one exception is the cycle layer:
    it is a *state record*, and a state record is read tolerantly (the pipeline's own rule), so a
    value nobody can parse is simply not stated.
  * **`off` is a value for a switch and a clearing word for the other kinds.** That rule belongs to
    the writing command line (`sw config set --cycle`), not here: `parse` states what a value of each
    kind is, and clearing means "drop the layer's entry" (`write_layer(..., value=None)`), which is
    the same thing `unset` does.

This file is loaded by path from the pipeline package too (which borrows `specs`, `resolve_knob`,
`knob_sources`, `ticket_readings` and `shadowed` through `pipeline/store.py`), so it keeps its imports
inside the `state` package and takes the one foreign file (`plugin_registry.py`) by path.
"""

from __future__ import annotations

import contextlib
import math
import sys
from pathlib import Path

from .presets import DEFAULT_STARTER_PRESET, STARTER_PRESET_KNOB, STARTER_PRESET_NAMES
from .store import (
    _atomic_write,
    _ledger,
    _ledger_lock,
    _read_json,
    _read_state,
    ledger_dir_for,
    nodes_dir_for,
)

#: The override layers, narrowest first -- the order a value is looked up in. The factory default is
#: not a layer: it is what is left when none of these states the name.
LAYERS = ('node', 'cycle', 'project', 'global')

#: The layers a built-in *setting* takes. A setting is how this project or this machine behaves, and
#: the readers of these three ask no narrower layer: a value written on one node's own file, or on
#: one line's record, would be a value nothing could ever be in force from. `state/knobs.py` is where
#: that is refused out loud rather than ignored.
SETTING_LAYERS = ('project', 'global')

#: Where an effective value came from, as the command line prints it for a human. The two layers that
#: are records rather than files get their own label at printing time (`source_label`), because their
#: name is an identity (which node, which line) and not a path.
LAYER_LABELS = {
    'builtin': 'factory default',
    'global': f'global ~/{_ledger().LEDGER_NAME}/{_ledger().CONFIG_NAME}',
    'project': f'project {_ledger().LEDGER_NAME}/{_ledger().CONFIG_NAME}',
}

#: The settings the core itself reads. One cell per knob: `kind` is `parse`'s whole dispatch,
#: `default` is the factory value (`None` means "no factory value" -- see `default_of`), `values` is
#: the vocabulary a word knob names (absent means "any word"), `layers` is which override layers may
#: state it (see `SETTING_LAYERS`), `floor` is a count knob's own smallest whole number (absent keeps
#: the kind's own 0; see `_parse_cell`), and `summary` is what `--help` prints. A plugin's knobs are
#: merged on top of these by `specs`, and a built-in name always keeps its cell: a broken declaration
#: must never be able to change what the core's own settings mean (`shadowed` is where a declaration
#: that tried is reported).
BUILTIN = {
    'max_agents': {
        'kind': 'integer',
        'default': 3,
        'layers': SETTING_LAYERS,
        'summary': 'how many subagents one session may have in flight at once',
    },
    # The convergence knobs: the two readings a node's own review-fix loop answers to. Both take
    # the whole chain, because the ceiling is a per-node decision a line or a project may set for
    # its own kind of work. The summaries carry the rule their readers judge by.
    'node_review_rounds': {
        'kind': 'count',
        'default': 0,
        'layers': LAYERS,
        'summary': 'how many independent review rounds one node may run inside itself: 0 skips '
                   'the review-fix loop, unlimited keeps it until the criticals are gone',
    },
    'on_review_limit': {
        'kind': 'word',
        'values': ('stop', 'continue'),
        'default': 'stop',
        'layers': LAYERS,
        'summary': 'what a node does when its capped review rounds end with a critical still '
                   'open: stop and report to a person, or note the item and carry on to the '
                   'wrap-up',
    },
    'worktree_mode': {
        'kind': 'word',
        'values': ('off', 'fork', 'reuse'),
        'default': None,
        'layers': ('cycle', 'project', 'global'),
        'summary': 'whether a node gets a worktree of its own: fork by default in a git project, '
                   'off otherwise; a line that states none inherits the project layer, then the '
                   'machine layer',
    },
    # The starter preset names what a *new* workspace begins with, so the machine layer alone
    # carries it: a project is decoupled from this setting at `init`, where its own preset fields
    # land on disk, and no narrower layer has anything to say about what the next project starts
    # with. The tables the word names live in `state/presets.py`; this cell only names the knob and
    # the factory word.
    STARTER_PRESET_KNOB: {
        'kind': 'word',
        'values': STARTER_PRESET_NAMES,
        'default': DEFAULT_STARTER_PRESET,
        'layers': ('global',),
        'summary': 'which starter preset a new workspace begins with (`code` or `general`): the '
                   'one `sw init` lands into a fresh config.json',
    },
    # The line's own knobs: a knob that takes the line layer rides on the line record, so
    # `sw config set <key> <value> --cycle <id>` is the one door that writes it there. A knob that
    # takes a wide layer too (`when_shelved`, `parallel`, `model`) is a chain knob: the chain reads
    # it with its own fall-through, and the line's slot sits on top.
    'when_shelved': {
        'kind': 'word',
        'values': ('stop', 'continue'),
        'default': 'stop',
        'layers': ('cycle', 'project', 'global'),
        'summary': 'what this line does when a node comes back not delivered: stop and wait for a '
                   'person, or mark it shelved and carry on; a line that states none inherits the '
                   'project layer, then the machine layer',
    },
    'parallel': {
        'kind': 'integer',
        'default': 1,
        'layers': ('cycle', 'project', 'global'),
        'summary': 'how many nodes this line holds and how many sessions it opens at once (a cap: '
                   'whether they can run side by side is the graph\'s call); a line that states '
                   'none inherits the project layer, then the machine layer',
    },
    'model': {
        'kind': 'word',
        'default': None,
        'layers': ('cycle', 'project'),
        'summary': 'which model the sessions this line opens use (`provider/model`, carried '
                   'whole to the opener; a call\'s own --model wins over it); a line that states '
                   'none inherits the project layer, and unset everywhere leaves the call and '
                   'the spawner side in charge -- this tree\'s dispatch chain still does not '
                   'read it (the session\'s model is answered on the spawner side)',
    },
    'spawner': {
        'kind': 'word',
        'values': ('dsh', 'zcode'),
        'default': None,
        'layers': ('cycle',),
        'summary': 'which spawner opens this line\'s sessions (words only, never a path: the cycle '
                   'record merges across machines)',
    },
    # The report face: whether the concept name in a report to a person carries one sentence
    # unfolding it. The identical cell sits in the sibling tree's declaration for its own pipeline
    # plugin; this core has no plugin folder to declare it in, so the built-in table is its home
    # here -- one word, one slot, one default, the same two wide layers (see
    # `docs/upstream-alignment.md`).
    'answer': {
        'kind': 'word',
        'values': ('technical', 'plain'),
        'default': 'plain',
        'layers': SETTING_LAYERS,
        'summary': 'whether the concept name in a report to a person carries one sentence '
                   'unfolding it',
    },
}


# ── the one foreign file this package takes: the plugin declarations ────────

CONDUCT = Path(__file__).resolve().parent.parent


def _registry():
    """`pipeline/plugin_registry.py` loaded by path -- the tree's one scan of installed plugins.

    By path, not by import: this package and the pipeline package are each loaded by path, and
    importing one into the other would wind a cycle. `register` + `reuse` gives every caller in this
    process the same module object, and the registry caches nothing of its own.
    """
    from .store import _loader
    return _loader().load_by_path('pf_plugin_registry',
                                  CONDUCT / 'pipeline' / 'plugin_registry.py',
                                  register=True, reuse=True)


# ── the shape of a value ────────────────────────────────────────────────────

def parse(kind: str, value, values=None):
    """One value of one kind, in the knob's own domain -- or `None` when it is not that kind's value.

    Read side and write side both come through here (a JSON value off disk, a string off the command
    line), so a kind's boundary is written down once. A boolean is never a number: it is the JSON
    spelling of a decision, and reading `true` as 1 has bitten this tree before.

    `count` is the one kind that takes 0, and a spelled-out one: a written 0 means "this many, and
    that is none" -- a value in force, never the alias of an absence -- and the exact word
    `unlimited` states a bound that is not there at all, while `unset` (the key off the layer)
    remains the way a layer says nothing and falls through. The three never alias one another.

    This is the bare kind gate: it takes no knob, so it sees no floor. The knob gate (`_parse_cell`)
    is the one a stated value passes wherever a whole cell is in hand -- write side, layer reading,
    factory defaults -- and it applies the knob's own floor on top of this gate, the boundary
    traveling with the knob and not with the caller.
    """
    if kind == 'integer':
        if isinstance(value, bool):
            return None
        if isinstance(value, str):
            try:
                value = int(value.strip())
            except ValueError:
                return None
        return value if isinstance(value, int) and value >= 1 else None
    if kind == 'count':
        if isinstance(value, str):
            text = value.strip()
            if text == 'unlimited':
                return 'unlimited'
            try:
                value = int(text)
            except ValueError:
                return None
        if isinstance(value, bool):
            return None
        return value if isinstance(value, int) and value >= 0 else None
    if kind == 'number':
        if isinstance(value, bool):
            return None
        if isinstance(value, str):
            try:
                value = float(value.strip())
            except ValueError:
                return None
        if not isinstance(value, (int, float)):
            return None
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return int(value) if isinstance(value, float) and value.is_integer() else value
    if kind == 'word':
        if not isinstance(value, str):
            return None
        return value if values is None or value in values else None
    if kind == 'switch':
        return value if value in ('on', 'off') else None
    return None


def _parse_cell(spec: dict, value):
    """The one gate a knob's value passes: the kind's own (`parse`), then the knob's own floor.

    A count carries the kind's three answers unchanged unless its cell raises the floor, and a
    stated value below that floor is refused on a write exactly as it is skipped on a layer read --
    the same answer a value outside the kind gets on that side. Every caller that holds a whole
    cell comes through here; the bare kind gate stays for the callers that judge a kind alone (the
    declaration checks that run before a spec holds the floor).
    """
    parsed = parse(spec['kind'], value, spec.get('values'))
    if parsed is None or under_count_floor(spec.get('floor'), parsed):
        return None
    return parsed


def under_count_floor(floor, parsed) -> bool:
    """Whether one parsed value sits under a count's own floor: the half of the count gate the kind
    does not know (`parse` takes no knob), shared by the knob gate (`_parse_cell`) and the
    declaration checks, so a default and a stated value both read "below the floor" the one way.
    A floor of 0 -- the kind's own, and what an absent floor spells -- puts nothing under it.
    """
    return (isinstance(parsed, (int, float)) and not isinstance(parsed, bool)
            and (floor or 0) > parsed)


def layers_of(spec: dict) -> tuple:
    """The override layers one cell takes, narrowest first -- the cell's `layers`, `LAYERS` if absent.

    A declared cell may name a narrower set (a plugin that wants only the project layer, say); the
    default is the whole chain, because a plugin's knob is read by the host through all of it.
    """
    return tuple(spec.get('layers') or LAYERS)


# ── the tables ──────────────────────────────────────────────────────────────

def specs() -> dict:
    """Every knob this tree knows: `BUILTIN`, with the installed plugins' declarations merged in.

    The merge is the one place two sources meet, so it is where the precedence is decided: a built-in
    name keeps its own cell (a plugin may not redefine what the core's settings mean -- that would be
    a core change discussed on its own), and `shadowed` is where the doctor reports a declaration that
    tried. Plugins' knobs are added in declaration order, for a listing that does not move between
    runs, and each takes the layers its own declaration names (the registry validates that cell and
    copies it in); a declaration naming none takes the whole chain, node and line included, because
    the plugin host reads its knobs through all of it.
    """
    out = {name: dict(cell) for name, cell in BUILTIN.items()}
    for name, cell in _registry().knob_specs().items():
        if name not in out:
            declared = dict(cell)
            declared.setdefault('layers', LAYERS)
            out[name] = declared
    return out


def shadowed() -> list:
    """The declared knobs the built-in table already owns: the merge's one silence, said out loud.

    `specs()` keeps the built-in cell when a declaration claims the same name -- the safe precedence,
    because a broken declaration must never change what a core setting means -- but the declaration
    is then unreachable and its own summary misleading. Nothing else in the tree sees both tables, so
    this door does: `sw doctor` prints these as problems. One sentence per collision, naming both
    sides, and the runtime goes on as before.
    """
    out = []
    for name, cell in _registry().knob_specs().items():
        if name in BUILTIN:
            out.append(f'plugin {cell.get("plugin")!r} declares the knob {name!r}, which is already '
                       f'a built-in setting: the built-in cell stays in force, so the declared one '
                       f'can never be read -- give it a name of its own')
    return out


def default_of(key: str, project: str | None = None):
    """A knob's factory value, or `None` when it has none.

    One cell states a condition instead of a value: `worktree_mode` is `fork` in a git project and
    `off` outside one, and which of those this project is has to be asked at read time. A declared
    default that its kind refuses is treated as no default at all -- the declaration is at fault, and
    the value it states must not leak into the judgement.
    """
    return _default_of(key, specs().get(key) or {}, project)


def _default_of(key: str, spec: dict, project: str | None = None):
    """`default_of` for one cell of an already-read table (the resolver reads the table once)."""
    default = spec.get('default')
    if default is None:
        if key == 'worktree_mode':
            return 'fork' if (ledger_dir_for(project).parent / '.git').exists() else 'off'
        return None
    # The knob gate, factory value included: a default the kind refuses -- or one that sits under a
    # count's own floor -- is treated as no default at all. The declaration is at fault (the doctor
    # names it), and the value it states must not leak into the judgement.
    return _parse_cell(spec, default)


def source_label(source: str, cycle=None, node=None) -> str:
    """The layer a value came from, as one printed label.

    `cycle` may be a cycle record or its id (either way the label carries the id), `node` is a node id;
    both are shortened the way this tree shortens identities elsewhere.
    """
    if source == 'cycle':
        cycle_id = cycle.get('id') if isinstance(cycle, dict) else cycle
        return f'cycle {cycle_id or "?"}'
    if source == 'node':
        return f'node {str(node or "?")[:8]}'
    return LAYER_LABELS.get(source, source)


# ── the layers ──────────────────────────────────────────────────────────────

def global_config_path() -> Path:
    """This machine's layer: `~/.superworker/config.json` (the same one `sw config set --global` writes).

    Where it lands is the ledger contract's business (`shared/ledger.py`'s `home_config_path`, where
    the `SUPERWORKER_HOME_DIR` sandbox switch is read too), so the reading side and the writing side resolve
    the same "home".
    """
    return _ledger().home_config_path()


def project_config_path(project: str | None = None) -> Path:
    """This project's layer: `<project>/.superworker/config.json`."""
    return _ledger().config_path_of(ledger_dir_for(project))


def node_config_path(project: str | None = None, node: str | None = None) -> Path:
    """One node's layer: `<project>/.superworker/nodes/<id>/config.json`."""
    return nodes_dir_for(project) / str(node) / _ledger().CONFIG_NAME


def layer_path(layer: str, project: str | None = None, node: str | None = None) -> Path:
    """Where one *file* layer lives. The cycle layer has no file of its own: it rides on the record."""
    if layer == 'node':
        return node_config_path(project, node)
    if layer == 'project':
        return project_config_path(project)
    if layer == 'global':
        return global_config_path()
    raise ValueError(f'the {layer!r} layer is not a file layer (node / project / global are)')


def cycle_record(project: str | None = None, cycle_id: str | None = None) -> dict:
    """The cycle record this id names, or `{}`. The one step from "which line" to its record."""
    if not cycle_id:
        return {}
    state = _read_state(project)
    for cycle in state.get('cycles') or []:
        if cycle.get('id') == cycle_id:
            return cycle
    return {}


def _cycle_layer(cycle) -> dict:
    """One line's own layer: the values stated on its record, parsed by kind, in record order.

    Read tolerantly, like every other state record: a value the knob gate does not accept -- the
    kind's own refusal, or a count sitting under its own floor -- is not stated (the closing
    judgement must not die on a hand-edited record). `cycle` is the record itself -- the
    step from an id to a record is `cycle_record`'s, done by whoever holds an id.

    """
    if isinstance(cycle, str):
        cycle = cycle_record(None, cycle)
    cycle = cycle if isinstance(cycle, dict) else None
    stated = dict((cycle or {}).get('policies') or {})
    out = {}
    for key, value in stated.items():
        spec = specs().get(key)
        if spec is None or 'cycle' not in layers_of(spec):
            continue
        parsed = _parse_cell(spec, value)
        if parsed is not None:
            out[key] = parsed
    return out


def read_layer(layer: str, project: str | None = None, cycle=None, node: str | None = None) -> dict:
    """The knobs one layer states, parsed by kind. A missing file is empty (the normal state).

    A file layer is read strictly: a value the knob gate does not accept stops the call with one
    sentence, so a mis-written setting is never quietly reported as "never configured". The cycle
    layer is the exception (see `_cycle_layer`), because a state record is read tolerantly by this
    tool's own rule.

    A value in a layer its knob does not take is reported and skipped, never silently folded in: that
    is how a hand-written `max_agents` in a node's own file becomes visible as a value nothing reads.
    """
    if layer == 'cycle':
        return _cycle_layer(cycle)
    path = layer_path(layer, project, node=node)
    data = _read_json(path, str(path))
    if data is None:
        return {}
    if not isinstance(data, dict):
        print(f'Error: {path} must be a JSON object (key -> value)', file=sys.stderr)
        sys.exit(1)
    out = {}
    all_specs = specs()
    for key, value in data.items():
        spec = all_specs.get(key)
        if spec is None:
            print(f'Warning: {path} has {key!r}, which is not a configurable key; skipped '
                  f'(configurable: {", ".join(sorted(all_specs))})', file=sys.stderr)
            continue
        allowed = layers_of(spec)
        if layer not in allowed:
            print(f'Warning: {path} states {key!r} on the {layer} layer, which this knob does not '
                  f'take (it takes: {", ".join(allowed)}); skipped -- nothing could ever be in '
                  f'force from here', file=sys.stderr)
            continue
        parsed = _parse_cell(spec, value)
        if parsed is None:
            print(f'Error: {path} has an invalid {key}: {value!r}', file=sys.stderr)
            sys.exit(1)
        out[key] = parsed
    return out


def resolve(project: str | None = None, cycle=None, node: str | None = None) -> dict:
    """Every knob's effective value: `{key: (value, source)}`, `source` one of the five layer names.

    Widest first, narrowest last, so the layer that states a name last is the one that is in force;
    a knob nobody states rests on its factory value (`source` = `builtin`, which is also the answer
    for a knob that has no factory value at all -- `None` is then the effective value). `cycle` is the
    record itself, never an id (see `cycle_record` for that step), and `node` is a node id.

    A knob is answered here only when the reading's own layers can carry it: a line-only policy is
    left out of a wide reading (the wide `list` is the project's vocabulary -- the line's own knobs
    live behind `--cycle`) rather than printed at a factory value no reader of that reading uses.
    """
    read_layers = {'global', 'project'}
    if cycle:
        read_layers.add('cycle')
    if node:
        read_layers.add('node')
    stated = []
    for layer in reversed(LAYERS):                 # global, project, cycle, node
        if layer == 'cycle' and not cycle:
            continue
        if layer == 'node' and not node:
            continue
        stated.append((layer, read_layer(layer, project, cycle=cycle, node=node)))
    all_specs = specs()
    out = {key: (_default_of(key, spec, project), 'builtin')
           for key, spec in all_specs.items()
           if read_layers.intersection(layers_of(spec))}
    for layer, values in stated:
        for key, value in values.items():
            out[key] = (value, layer)
    return out


def resolve_machine(project: str | None = None) -> dict:
    """The machine layer alone: `{key: (value, source)}` for what `~/.superworker/config.json` carries.

    `--global` on `list` / `get` names this reading: it stops the chain at the machine layer -- the
    person's own default, before any project states anything -- so neither the project file nor a
    line's or a node's layer takes part. The knobs answered are the ones the layer can carry: a
    folded knob (the cycle layer is all it takes) is left out, the same rule a wide reading applies
    to the line's own knobs, and a knob the layer takes but nobody states rests on its factory value.
    """
    all_specs = specs()
    out = {key: (_default_of(key, spec, project), 'builtin')
           for key, spec in all_specs.items() if 'global' in layers_of(spec)}
    for key, value in read_layer('global', project).items():
        out[key] = (value, 'global')
    return out


def resolve_knob(project: str | None = None, key: str | None = None, cycle=None,
                 node: str | None = None):
    """One knob's effective value alone (`None` when nothing states it and it has no factory value)."""
    return resolve(project, cycle=cycle, node=node).get(key, (None, 'builtin'))[0]


def knob_sources(project: str | None = None, cycle=None, node: str | None = None) -> dict:
    """Which layer each knob's effective value came from: `{key: source}`."""
    return {key: source for key, (_value, source) in resolve(project, cycle=cycle, node=node).items()}


# ── the judges: one rule, every gated reader ─────────────────────────────────

def knob_in_force(value) -> bool:
    """Whether a knob's value in force lets a gated cell through -- a reading's `when_knob`, a
    plugin's own switch: stated on the chain, and neither the switch's `off` nor the count's `0`
    nor the "nobody said anything" `None` of a knob without a factory value. Those are the three
    spellings of "this knob is dormant" across the kinds the settings chain carries, judged here so
    every reader keeps the one rule.

    Not `plugin_registry.plugin_gate_on`: that one asks whether a plugin is *on* (only the literal
    word `off` reads off); this one asks whether a slot is in force *now*.
    """
    return value is not None and value != 'off' and value != 0


def moot_of(key: str, chain: dict) -> str | None:
    """Why one engine knob's cell is moot given the chain's values in force -- the reason a
    dormancy mark spells, or `None` when the knob governs. The engine declares one such rule
    itself: a review ceiling of 0 skips the review-fix loop (`node_review_rounds`' summary says
    so), so `on_review_limit` -- what a node does when the capped rounds end with a critical still
    open -- has nothing left to govern. `chain` is the whole-chain reading (`resolve`'s shape:
    `{key: (value, source)}`), so the rule lives once and every reader of that dormancy asks here.
    """
    if key == 'on_review_limit':
        value = (chain.get('node_review_rounds') or (None, 'builtin'))[0]
        if value == 0:
            return 'node_review_rounds = 0'
    return None


# ── the ticket readings: what a worker is asked for ─────────────────────────

def ticket_readings(project: str | None = None, cycle=None, node: str | None = None) -> list:
    """The reading keys a worker is asked for, in declaration order.

    Narrowed by two gates on one resolved chain:

    * **The declaring plugin may ask this round.** The same judgement the plugin host's door makes,
      read off the chain instead of a live context: the declaring plugin's own switch is on
      (`plugin_registry.plugin_gate_on`), and every parent its `requires` names -- transitively,
      with a visited set so a hand-written cycle costs one pass -- is installed, usable, and on
      with its own switch. A workspace whose kit is off asks nobody to measure a code-engineering
      number: the slot's question would hang in a form no plugin of this line can judge.
    * **The value is in force.** The `when_knob` gate reads the settings chain's one in-force rule
      (`knob_in_force`): `off`, `0`, and an unstated value -- no layer says anything and no factory
      default stands under it -- all leave the slot out, because measuring it would be judged by no
      one. Note that a declared default counts as in force: the closing judgement already uses it,
      so the form that asks for the number has to ask too.

    Only `source: ticket` readings are asked either way (only the session that ran the verification
    can measure them; a number a tool computes is never asked of a worker). `node` is the node the
    asking reader has in hand: the closing judgement resolves with it, so the form that asks a
    worker for the number has to resolve with it too, or a threshold written on one node's own
    layer would judge but never be asked. With no node named the answer is the chain's own (`cycle`
    and wider). This is the same reading the form and the closing judgement use; the words each
    reading is asked with are the declaration's.
    """
    effective = resolve(project, cycle=cycle, node=node)
    registry = _registry()
    folders = {row.get('name'): row for row in registry.load_all()}
    # The dependency answers are worked out once per plugin: the walk from one declaration visits
    # every ancestor it names, so two slots of one line do not walk the same chain twice.
    holds: dict = {}

    def may_ask(name) -> bool:
        if name in holds:
            return holds[name]
        visited = set()
        pending = [name]
        answer = True
        while pending and answer:
            current = pending.pop()
            if current in visited:
                continue                      # a hand-written cycle costs one pass, not a hang
            visited.add(current)
            row = folders.get(current)
            # Not installed (a disabled parent is not loaded either), or a declaration that cannot
            # be honoured: neither is a parent this chain can stand on.
            if row is None or not registry.usable(row):
                answer = False
                break
            key = (row.get('decl') or {}).get('enable_knob') if isinstance(row.get('decl'), dict) else None
            if key and not registry.plugin_gate_on(effective.get(key, (None, 'builtin'))[0]):
                answer = False
                break
            pending.extend(registry.requires_of(row))
        holds[name] = answer
        return answer

    out = []
    for reading in registry.readings():
        if reading.get('source') != 'ticket':
            continue
        if not may_ask(reading.get('plugin')):
            continue
        when = reading.get('when_knob') or ''
        if when:
            value, _source = effective.get(when, (None, 'builtin'))
            if not knob_in_force(value):
                continue
        out.append(reading['key'])
    return out


# ── writes ─────────────────────────────────────────────────────────────────

def write_layer(layer: str, project: str | None = None, key: str | None = None, value=None,
                cycle=None, node: str | None = None) -> None:
    """Write one knob into one layer; `value is None` drops that layer's entry instead.

    A layer file is one whole read-modify-write, held under the project's ledger lock: two lines
    writing different knobs at once would otherwise lose one of the two. The lock is also the gate --
    a `.superworker/` this tool never init-ed cannot be written through it. The global layer belongs to this
    machine rather than to any project, so there is no shared lock to take and `_atomic_write`'s
    atomic replace is the whole of it. A key this tool does not own is left exactly as it is.

    The cycle layer is not written here: its writer is the cycle record's own (`state/cycles.py`),
    the one writer of `state.json`, and having a second one would be two writers of one record.
    """
    if layer == 'cycle':
        raise ValueError('the cycle layer is written by the cycle record\'s own writer '
                         '(state/cycles.py), never through a layer file')
    path = layer_path(layer, project, node=node)
    lock = _ledger_lock(project) if layer in ('node', 'project') else contextlib.nullcontext()
    with lock:
        data = _read_json(path, str(path)) if path.exists() else {}
        if not isinstance(data, dict):
            data = {}
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
        _atomic_write(path, data)


def write_node_layer(project: str | None = None, node: str | None = None, key: str | None = None,
                     value=None) -> None:
    """One node's own layer: `<project>/.superworker/nodes/<id>/config.json` (the node layer of the chain)."""
    write_layer('node', project, key, value, node=node)
