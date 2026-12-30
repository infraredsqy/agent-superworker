"""This machine's and this project's settings, over the knob chain.

A setting lives on one chain and nowhere else (`state/knobs.py` owns the table and the resolution):

    node -> this line -> this project -> this machine -> factory default

Narrow beats wide, and the same name may be stated on several layers at once: which one is in force
is determined, not guessed. What every reading carries is therefore a pair -- **the effective value
and the layer it came from** -- because "I set it, why is it not in force" is the one question this
chain owes an answer to. `list` prints the pair as one JSON document (one key per line, the layer
as the layer's own word); `get` prints the value alone, and `describe <key>` says the same for one
knob -- the two doors a skill reads.

Not every knob takes every layer: a core setting is how this project or this machine behaves (the
project and global layers), while a knob a plugin declares walks the whole chain. A write into a
layer the knob does not take is refused here, naming the layers it does take. The line's own knobs
are the mirror image in two grades: a folded knob (`spawner`) takes the cycle layer only, and this
command is its one door -- a wide write of it is refused, because a value in a project or a global
file would be a setting nothing reads. `when_shelved`, `parallel` and `model` are chain knobs (the
line, then the project -- and for `when_shelved` and the width, the machine too): a line that
states none inherits, and `config set <key> <value> --cycle <line>` is still how its own slot is
written.

The two *file* override layers are written here: the project layer (`<project>/.superworker/config.json`,
where `init` lands the starter preset's fields) and the global layer (`~/.superworker/config.json`, which nobody
generates for you -- `set --global` is a human really meaning to change the machine's default). The
node layer (`<project>/.superworker/nodes/<id>/config.json`) is written here too, under the same ledger lock.
The cycle layer is **not** written here: it rides on the cycle record, whose one writer is
`state/cycles.py`, and this file delegates to that writer rather than opening a second one.

`set` and `unset` write exactly one layer. `set` stores a value (a switch's `off` is a value: a knob
is turned off by writing `off`); `unset` drops the layer's entry, letting the next wider layer show
through again. The two are different moves and are spelled differently on purpose.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from . import knobs
from .presets import MISSING_CODE_HINT, starter_preset_standing
from .store import _cycles_holding_node, _holding_ids, _ledger, _read_dag, _read_state

#: The override layers' file name -- both file layers share it. The one source is
#: `tools/shared/ledger.py`, and this file only takes that value over.
CONFIG_NAME = _ledger().CONFIG_NAME


# ── the layers, and the shape of one value ─────────────────────────────────

def global_config_path() -> Path:
    """Where the global layer lands: `~/.superworker/config.json` (see `knobs.global_config_path`)."""
    return knobs.global_config_path()


def project_config_path(project: str | None = None) -> Path:
    """Where the project layer lands: `<project>/.superworker/config.json`."""
    return knobs.project_config_path(project)


def layer_path(layer: str, project: str | None = None, node: str | None = None) -> Path:
    """Where one file layer lands (the cycle layer has no file: it is on the cycle record)."""
    return knobs.layer_path(layer, project, node=node)


def read_layer(layer: str, project: str | None = None, cycle=None, node: str | None = None) -> dict:
    """The knobs one layer states -- `cycle` is the record itself, `node` a node id."""
    return knobs.read_layer(layer, project, cycle=cycle, node=node)


def _spec(key: str) -> dict:
    """The one cell of the knob table this key names, or a refusal naming the keys that exist."""
    spec = knobs.specs().get(key)
    if spec is None:
        print(f'Error: unknown key {key!r}; configurable: {", ".join(sorted(knobs.specs()))}',
              file=sys.stderr)
        sys.exit(1)
    return spec


def _check_layer(key: str, spec: dict, layer: str) -> None:
    """Refuse a write into a layer this knob does not take, naming the layers it does.

    Which layers a knob takes is its own cell (`layers`), not a property of the chain: a core setting
    is how this project or this machine behaves and takes the two wide layers only, while a knob a
    plugin declares is read through the whole chain and takes all four. Writing into a layer the
    knob does not take would land a value nothing could ever read, so it is refused here -- the read
    side reports a value hand-written into such a layer, and the two sides say the same thing.
    """
    allowed = knobs.layers_of(spec)
    if layer in allowed:
        return
    print(f'Error: {key} does not take the {layer} layer (it takes: {", ".join(allowed)}); '
          f'nothing was written', file=sys.stderr)
    sys.exit(1)


def _cycle_of(project: str | None, cycle_id: str | None) -> dict | None:
    """The record one `--cycle <id>` names; an id this project does not have is refused."""
    if not cycle_id:
        return None
    record = knobs.cycle_record(project, cycle_id)
    if not record:
        print(f'Error: this project\'s record has no cycle "{cycle_id}"', file=sys.stderr)
        sys.exit(1)
    return record


def _resolve_node_id(project: str | None, node: str | None,
                     cycles: list | None = None) -> str | None:
    """Resolve a unique short node prefix against held nodes and the graph; an exact match or an
    off-graph id passes through unchanged, while an ambiguous prefix refuses loudly."""
    if not node:
        return None
    if cycles is None:
        cycles = _read_state(project).get('cycles') or []
    candidates = {nid for c in cycles for nid in _holding_ids(c)}
    candidates.update(_read_dag(project).keys())
    if node in candidates:
        return node
    matches = sorted(nid for nid in candidates if nid.startswith(node))
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        print(f'Error: node "{node}" matches multiple nodes ({", ".join(matches)}); '
              f'give a longer prefix or full id', file=sys.stderr)
        sys.exit(1)
    return node


def _resolve_scope(project: str | None, cycle_id: str | None,
                   node: str | None) -> tuple[dict | None, str | None]:
    """The cycle record and canonical node id in force for one reading: an explicit `--cycle <id>`
    first, otherwise `--node <id>` expands any unique known prefix and attaches the single line
    currently holding it (no holder skips the cycle layer; multiple holders refuse)."""
    if not node:
        return (_cycle_of(project, cycle_id), None)
    cycles = _read_state(project).get('cycles') or []
    resolved_node = _resolve_node_id(project, node, cycles)
    if cycle_id:
        return (_cycle_of(project, cycle_id), resolved_node)
    holders = _cycles_holding_node(cycles, resolved_node)
    if len(holders) == 1:
        return (holders[0], resolved_node)
    if len(holders) > 1:
        names = ', '.join(c.get('id') or '?' for c in holders)
        print(f'Error: node "{resolved_node}" is held by several cycles ({names}); '
              f'name one with --cycle', file=sys.stderr)
        sys.exit(1)
    return (None, resolved_node)


# ── the readings ───────────────────────────────────────────────────────────

def resolve_config(project: str | None = None, cycle=None, node: str | None = None) -> dict:
    """Effective values alone: `{key: value}`. `cycle` is an id (``None`` = this project's layers,
    plus the line holding `node` when `node` is named)."""
    record, resolved_node = _resolve_scope(project, cycle, node)
    return {key: value for key, (value, _source)
            in knobs.resolve(project, cycle=record, node=resolved_node).items()}


def config_sources(project: str | None = None, cycle=None, node: str | None = None) -> dict:
    """Which layer each knob's effective value came from: `{key: source}`."""
    record, resolved_node = _resolve_scope(project, cycle, node)
    return knobs.knob_sources(project, cycle=record, node=resolved_node)


def _shown(value) -> str:
    """One value as it is printed: `-` when no layer states it and it has no factory value."""
    return '-' if value is None else str(value)


# ── the write side ─────────────────────────────────────────────────────────

def _parse_for_write(key: str, spec: dict, value: str):
    """One value from the command line: the kind's own rule, and this side speaks the refusal.

    `set` stores a value, so `off` is refused for every kind that has no `off` in its vocabulary --
    `unset` is the move that drops an entry, and the two must not be spelled the same way. `number`
    and `integer` take a positive value only: both are "the last acceptable reading" shaped, and a
    line of 0 would judge every reading as over it. `count` is the one kind that takes 0 -- a written
    0 is "this many, and that is none", a value in force, not an absence -- and `unlimited` is its
    word for "no bound at all"; dropping the entry is `unset`'s job, so none of the three is another
    one's alias. A knob may also raise its own floor above the kind's 0 (`floor` on its cell): the
    knob gate applies it wherever the kind gate runs, so a stated value below the floor is refused
    on a write exactly as it is skipped on a read; a count with no floor carries the kind's three
    answers unchanged.
    """
    kind = spec['kind']
    parsed = knobs.parse(kind, value, spec.get('values'))
    if parsed is not None and kind in ('number', 'integer') and parsed <= 0:
        parsed = None
    if parsed is not None and knobs.under_count_floor(spec.get('floor'), parsed):
        parsed = None
    if parsed is None:
        if kind == 'number':
            print(f'Error: {key} wants a positive number, but read {value!r}', file=sys.stderr)
        elif kind == 'integer':
            print(f'Error: {key} wants a positive integer, but read {value!r}', file=sys.stderr)
        elif kind == 'count':
            floor = spec.get('floor') or 0
            range_ = (f'a whole number {floor} and up, or unlimited' if floor > 0
                      else 'a whole number 0 or up, or unlimited')
            print(f'Error: {key} wants a count ({range_}), but read {value!r}', file=sys.stderr)
        elif kind == 'switch':
            print(f'Error: {key} wants on or off, but read {value!r}', file=sys.stderr)
        elif spec.get('values'):
            print(f'Error: {key} wants one of {list(spec["values"])}, but read {value!r}',
                  file=sys.stderr)
        else:
            print(f'Error: {key} wants a word, but read {value!r}', file=sys.stderr)
        sys.exit(1)
    return parsed


def _layer_label(layer: str, cycle=None, node: str | None = None) -> str:
    """One layer's own label: the two record layers carry the identity they hang on."""
    if layer in ('cycle', 'node'):
        return knobs.source_label(layer, cycle=cycle, node=node)
    return knobs.LAYER_LABELS[layer]


def _py_scalar(value) -> str:
    """One value as the describe face spells it: `None` is the plugin door's "no value at all",
    and a count's 0 and a switch's off are values, not absences -- so nothing here folds into the
    `-` the list/get faces print for an unstated knob."""
    return 'None' if value is None else str(value)


def write_value(key: str, value, layer: str = 'project', project: str | None = None,
                cycle=None, node: str | None = None) -> None:
    """Write one knob into exactly one layer (`value is None` = drop that layer's entry).

    `cycle` is the cycle **id** for the cycle layer (that layer's writer works from the record's
    identity), and the node id for the node layer. The cycle layer goes through `state/cycles.py`,
    the one writer of the cycle record -- this file does not write `state.json`.
    """
    if layer == 'cycle':
        _cycle_of(project, cycle)                 # the identity is checked before anything is written
        from . import cycles                      # the cycle record's writer lives with its readers
        cycles.write_cycle_policy(cycle, key, value)
        return
    if layer == 'node' and not node:
        print('Error: the node layer needs a node id (--node)', file=sys.stderr)
        sys.exit(1)
    resolved_node = _resolve_node_id(project, node) if layer == 'node' else node
    knobs.write_layer(layer, project, key, value, node=resolved_node)


# ── the command line ───────────────────────────────────────────────────────

def cmd_config_list(project: str | None = None, cycle=None, node: str | None = None,
                    global_: bool = False) -> None:
    """Every knob's effective value and its source, as one JSON document.

    One key per line, `{"value": ..., "source": ...}` under its name -- the pair the chain
    resolves to, in the one shape a parser reads whole (a person reads it too: JSON allows the
    newlines, a parser does not care). `source` is the layer's own word (`project` / `cycle` /
    `global` / `node` / `builtin`), never a path or a sentence: this output has readers that
    parse it, and a layer word a reader has to un-spell is a second vocabulary between the two
    halves of the product.

    `--global` names the machine layer alone (`knobs.resolve_machine`): the person's own default,
    before any project states anything -- the project file and the records are not part of that
    reading, and no cycle id is looked up, unknown or not.
    """
    record = None
    if global_:
        effective = knobs.resolve_machine(project)
    else:
        record, resolved_node = _resolve_scope(project, cycle, node)
        effective = knobs.resolve(project, cycle=record, node=resolved_node)
    cells = [f'  {json.dumps(key, ensure_ascii=False)}: '
             f'{json.dumps({"value": value, "source": source}, ensure_ascii=False)}'
             for key, (value, source) in effective.items()]
    print('{}' if not cells else '{\n' + ',\n'.join(cells) + '\n}')


def cmd_config_get(key: str, project: str | None = None, cycle=None, node: str | None = None,
                   global_: bool = False) -> None:
    """It prints the value alone: this one line is what a caller (a skill, a script) gets.

    A knob whose narrowest layer is a record (`cycle` / `node`) cannot be read without naming that
    record: a wide reading of it is a value nothing would ever be in force from (`resolve` leaves
    it out of a wide reading for exactly that reason), so this refuses and says what is missing
    instead of printing `-`. A knob that takes a wide layer answers from it, whatever else it also
    takes. `--global` reads the machine layer alone: a knob that layer cannot carry has no answer
    here, and the refusal is the one sentence every verb gives a layer a knob does not take.
    """
    record, resolved_node = (None, None) if global_ else _resolve_scope(project, cycle, node)
    spec = knobs.specs().get(key)
    if spec is not None and global_:
        if 'global' not in knobs.layers_of(spec):
            print(f'Error: {key} does not take the global layer (it takes: '
                  f'{", ".join(knobs.layers_of(spec))}); nothing was read', file=sys.stderr)
            sys.exit(1)
    elif spec is not None and not record and not resolved_node:
        allowed = set(knobs.layers_of(spec))
        if not allowed & {'project', 'global'}:
            narrow = 'cycle' if 'cycle' in allowed else 'node'
            print(f'Error: {key} takes the {narrow} layer only -- name the record to read it on '
                  f'(sw config get {key} --{narrow} <id>)', file=sys.stderr)
            sys.exit(1)
    elif spec is not None and not record and resolved_node:
        allowed = set(knobs.layers_of(spec))
        if not allowed & {'node', 'project', 'global'}:
            print(f'Error: {key} takes the cycle layer only -- name the record to read it on '
                  f'(sw config get {key} --cycle <id>)', file=sys.stderr)
            sys.exit(1)
    if global_:
        effective = {k: v for k, (v, _source) in knobs.resolve_machine(project).items()}
    else:
        effective = {k: v for k, (v, _source)
                     in knobs.resolve(project, cycle=record, node=resolved_node).items()}
    if key not in effective:
        print(f'Error: unknown key {key!r}; configurable: {", ".join(sorted(knobs.specs()))}',
              file=sys.stderr)
        sys.exit(1)
    print(_shown(effective[key]))


def cmd_config_set(key: str, value: str, layer: str = 'project', project: str | None = None,
                   cycle=None, node: str | None = None) -> None:
    spec = _spec(key)
    _check_layer(key, spec, layer)
    stored = _parse_for_write(key, spec, value)
    resolved_node = _resolve_node_id(project, node) if layer == 'node' else node
    write_value(key, stored, layer, project, cycle, resolved_node)
    print(f'CONFIG: {key} = {stored} (written to {_layer_label(layer, cycle, resolved_node)})')
    _report_effective(key, project, cycle, resolved_node)


def cmd_config_unset(key: str, layer: str = 'project', project: str | None = None,
                     cycle=None, node: str | None = None) -> None:
    _check_layer(key, _spec(key), layer)
    resolved_node = _resolve_node_id(project, node) if layer == 'node' else node
    write_value(key, None, layer, project, cycle, resolved_node)
    print(f'CONFIG: {key} override dropped from {_layer_label(layer, cycle, resolved_node)}')
    _report_effective(key, project, cycle, resolved_node)


def cmd_config_describe(keys, project: str | None = None, cycle=None, node: str | None = None,
                        global_: bool = False, all_: bool = False, verbose: bool = False) -> None:
    """One scope's knobs in force, and the guides that hold here.

    The listing walks the same merged table and the same chain reading `list` answers from. What it
    adds is the zero-leak default: a knob whose declaring plugin is silently dormant this round
    stays out of the default listing -- a plugin whose `requires` ancestor is missing, broken or
    off stays out with its siblings, a plugin whose own switch reads off hides everything but the
    switch itself, and `on_review_limit` reads as moot while `node_review_rounds = 0`. The top
    switch itself (`code`, `node_review_rounds`, `worktree_mode`) stays listed whatever it reads:
    turning a kit off is a fact a reader must still be able to see and name. Naming keys answers
    exactly those; a named key that is dormant prints marked `(inactive: ...)`, and `--all` lists
    every known knob that way.

    Two depths: a knob's own sentence -- what the setting means -- is the half a caller asking
    for a value already has (the skill that sent the read carries it), so the default answer
    leaves it out and `--verbose` adds it back, with the summaries beside the guides. The cheap
    answer is the default because the cheap answer is what a repeated read pays for.

    The `guides:` block at the end names the absolute paths of the documents the installed plugins
    declare and that are in force in this scope -- the plugin itself usable and switched on, every
    `requires` ancestor holding, the guide's own `when_knob` in force, the guide's reader being
    this caller (`reader: main`; a role card declared for a subagent belongs to a session the
    close dispatches, and is not poured into the conductor's context), and the file really on
    disk at this machine's language (the install's own record, the fallbacks behind it). No guide
    in force, no block at all. On a wide read of a project whose config states no explicit `code`
    setting, the tail carries the starter preset's notice: the doctor's own hint, plus the advice
    to confirm the workspace's kind with the user before pinning one.
    """
    registry = knobs._registry()
    folders = {row.get('name'): row for row in registry.load_all()}
    specs = knobs.specs()
    named = [key for key in (keys or []) if key]
    show_all = not named and all_
    if global_:
        record, resolved_node = None, None
        effective = knobs.resolve_machine(project)
    else:
        record, resolved_node = _resolve_scope(project, cycle, node)
        effective = knobs.resolve(project, cycle=record, node=resolved_node)

    # Why a plugin's chain does not hold, one walk per plugin with a visited set so a hand-written
    # `requires` cycle costs one pass -- the same walk the runtime gate and the ticket form take.
    chain_reasons: dict = {}

    def chain_reason_of(name: str):
        if name in chain_reasons:
            return chain_reasons[name]
        folder = folders.get(name)
        visited = {name}
        pending = list(registry.requires_of(folder)) if folder is not None else []
        reason = None
        while pending and reason is None:
            parent_name = pending.pop()
            if parent_name in visited:
                continue
            visited.add(parent_name)
            parent = folders.get(parent_name)
            if parent is None:
                reason = f'requires {parent_name} (not installed)'
            elif not registry.usable(parent):
                reason = f'requires {parent_name} (broken declaration)'
            else:
                pending.extend(registry.requires_of(parent))
                decl = parent.get('decl')
                key = decl.get('enable_knob') if isinstance(decl, dict) else None
                if key and effective.get(key, (None, 'builtin'))[0] == 'off':
                    reason = f'requires {parent_name} = off'
        chain_reasons[name] = reason
        return reason

    # Why one knob stays out of the default listing: the core's own moot rule for the built-ins,
    # the declaring plugin's standing for the declared ones. A knob with no reason is active here.
    def dormant_of(key: str):
        holder = (specs.get(key) or {}).get('plugin')
        if not holder:
            return knobs.moot_of(key, effective)
        folder = folders.get(holder)
        decl = folder.get('decl') if folder is not None else None
        if not isinstance(decl, dict):
            return None
        broken = chain_reason_of(holder)
        if broken is not None:
            return broken
        own = decl.get('enable_knob')
        if own and own != key and effective.get(own, (None, 'builtin'))[0] == 'off':
            return f'{own} = off'
        return None

    lines: list = []
    for key, (value, source) in effective.items():
        spec = specs.get(key)
        if spec is None:
            continue
        if named and key not in named:
            continue
        dormant = dormant_of(key)
        if not named and not show_all and dormant is not None:
            continue
        if lines:
            lines.append('')
        name_line = key if dormant is None else f'{key} (inactive: {dormant})'
        summary = spec.get('summary') or ''
        lines.append(f'{name_line} — {summary}' if verbose and summary else name_line)
        values = spec.get('values')
        kind = f"{spec['kind']}: {' / '.join(values)}" if values else spec['kind']
        default = knobs._default_of(key, spec, project)
        layers = ', '.join(knobs.layers_of(spec))
        lines.append(f'  {kind} — default: {_py_scalar(default)} — layers: {layers}')
        lines.append(f'  value: {_py_scalar(value)} '
                     f'(from {knobs.source_label(source, cycle=record, node=resolved_node)})')

    # The guides in force in this scope: the declaring plugin usable, its chain holding, its own
    # switch on, the guide's `when_knob` in force, and the file on disk at this machine's language.
    # Nothing in force, nothing printed -- the block itself is left out.
    guide_lines: list = []
    language = registry.installed_language()
    for name, folder in folders.items():
        decl = folder.get('decl')
        if (not isinstance(decl, dict) or not registry.usable(folder)
                or chain_reason_of(name) is not None):
            continue
        own = decl.get('enable_knob')
        if own and not knobs.knob_in_force(effective.get(own, (None, 'builtin'))[0]):
            continue
        for guide in registry.guides_of(folder):
            when = guide['when_knob']
            if when and not knobs.knob_in_force(effective.get(when, (None, 'builtin'))[0]):
                continue
            # A guide's reader decides where it lands: the conductor reads the runbooks it works
            # from, while a subagent's role card is material for a session the close dispatches --
            # handing that to the conductor pours another session's brief into this one's context.
            if guide['reader'] != 'main':
                continue
            path = registry.resolve_guide_path(folder['folder'], guide['path'], language)
            if path is None:
                continue
            rendered = f'  {Path(path).as_posix()}'
            if verbose and guide['summary']:
                rendered += f' — {guide["summary"]}'
            guide_lines.append(rendered)
    if guide_lines:
        lines.extend(([''] if lines else []) + ['guides:'] + guide_lines)

    # The starter preset's tail notice rides on the wide reads only: a `--global` read names no
    # project, and a `--cycle` / `--node` read is a narrower scope than the one the notice speaks
    # about (the project's own config).
    if not global_ and cycle is None and node is None:
        standing = starter_preset_standing(project)
        if standing['missing_code'] and not standing['config_unreadable']:
            lines.extend(([''] if lines else []) + [
                f'notice: {MISSING_CODE_HINT} Confirm with the user whether this workspace is '
                'code-engineering (`code = on`) or general/office (`code = off`).'])
    print('\n'.join(lines))


def _report_effective(key: str, project: str | None, cycle=None, node: str | None = None) -> None:
    """One more line on the effective value after the write: writing the global layer while a narrower
    layer states the same name makes that line the whole difference."""
    record, resolved_node = _resolve_scope(project, cycle, node)
    value, source = knobs.resolve(project, cycle=record, node=resolved_node)[key]
    print(f'CONFIG: effective {key} = {_shown(value)} '
          f'(from {knobs.source_label(source, cycle=record, node=resolved_node)})')
