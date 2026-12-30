"""The `cycle` group: one line of work, and every verb that acts on it.

Owns the verbs of `sw cycle` -- create / start / add / pause / resume / rename / list / current /
show / close / retry / rm -- plus the readings a line's record answers for: its **subgraph**
(`cycle_nodes_of` and the derived readings around it) and the **default line** (`default_cycle_id` /
`resolve_default_cycle`, the top-level `current` pointer).

The write side is where ownership is decided. A line's subgraph (`nodes`) is colored in **explicitly
at creation or after** -- `cycle start --nodes`, `cycle add`, `hold` -- and only nodes in the set are
ever scheduled. Ownership is exclusive: one unfinished node belongs to one line at a time, by
subgraph and by claim alike (`color_conflict` is the one gate; `start`, `add` and `hold` all pass
through it). A delivered node refuses every door: it is history, and coloring or claiming it would
strand a cell no session may run.

Claiming is **not** a verb of this group: `hold` is a word of its own (`plancmd.py`), because
claiming is how work is taken, not a property of a line. What lives here is the write it lands
(`claim_nodes`), under this package's one lock -- one write that colors and claims together.

A line's policies are cycle-layer knobs (`state/knobs.py`'s table): their kind, vocabulary and
factory value are read off the knob table and this file keeps no second copy, so the word face
(`sw config set <key> <value> --cycle <id>`), the chain's own reading and this record-side writer
cannot drift apart. A knob that also takes a wide layer (`parallel` and `model`) is a chain knob --
the chain reads it with its own fall-through to the project layer, so folding it here would read as
"one line can override the project" where the chain says otherwise. The readings that print a whole
set lay the chain's answers on top (`_policy_line`, the `Policy:` row).

A line carries no status word. The five states a human reads -- running / waiting / paused /
archived / idle -- are derived (`planner`'s `cycle_derived_state` through `_load_pipeline`): the
pause bit is the record's one stored flag (`cycle pause` / `cycle resume`), everything else is a
reading of the graph, the claims and the walked path.
"""

import json
import shutil
import sys
import time
from pathlib import Path

from . import knobs
from .store import (VALID_NODE_RESULTS,
                    _find_cycle, _holding_ids, _holding_of, _ledger_lock, _loader, _now,
                    _read_dag, _read_signal, _read_state, _resolve_project_root, _set_holding,
                    _signal_path, _write_signal, _write_state, ledger_dir_for)
from .pipeline_loader import _load_pipeline


# ── the line's own subgraph: explicit ownership, one reading ─────────────────
# `cycle.nodes` is this line's **subgraph**: the ids of the nodes it may ever schedule. It is
# colored in explicitly -- at creation (`cycle start --nodes`), after it (`cycle add`), or by the
# claim itself (`hold`) -- and nothing derives it backwards from what the line happens to hold: an
# uncolored node is never picked, whatever its readiness, so "who owns this work" has exactly one
# answer at every moment.

def cycle_nodes_of(record: dict) -> list:
    """The ids this line colors in, canonical: strings, duplicates dropped, order kept. A record
    without the key (an old line, or one nothing was colored into) reads as an empty subgraph --
    the one exit of the read side."""
    nodes = record.get('nodes')
    if not isinstance(nodes, list):
        return []
    out = []
    for item in nodes:
        if isinstance(item, str) and item and item not in out:
            out.append(item)
    return out


def cycle_unfinished(record: dict, nodes: dict, exclude: str | None = None) -> list:
    """The ids of this line's subgraph that are still unfinished (not `completed` on the graph); an
    id no longer on the graph reads as finished -- a removed node cannot hold a line open.

    The one reading of that rule: the archive and drain gates and the planner's stopping reasons
    all ask it. `exclude` is the closing reading's one exception -- the node a close is about has
    not been written back to its status yet, and there it reads as delivered."""
    return [node_id for node_id in cycle_nodes_of(record)
            if node_id != exclude
            and node_id in nodes
            and (nodes.get(node_id) or {}).get('status', 'todo') != 'completed']


def cycle_paused(record: dict) -> bool:
    """The explicit pause bit: a line the word `cycle pause` put on pause. Absent reads as not
    paused."""
    return record.get('paused') is True


def cycle_archived(record: dict, nodes: dict) -> bool:
    """Whether one line is archived -- a derived reading, never stored. A line with a colored
    subgraph is archived when the subgraph is fully delivered and nothing is held; an old line
    without a `nodes` key is archived when nothing is held and every node it walked is delivered
    (the smooth reading of a pre-coloring account). A line that never colored anything and never
    walked anything is not archived: there is nothing finished to have archived.

    A step naming a node the graph no longer holds reads as delivered: `dag rm` takes such steps
    out of the account (`drop_node_from_cycles`), so what reaches this fallback is a record
    written before that tidy-up or one edited by hand -- a step with nothing behind it cannot hold
    a line open."""
    if _holding_ids(record):
        return False
    colored = cycle_nodes_of(record)
    if colored:
        return not cycle_unfinished(record, nodes)
    path = record.get('path') or []
    if not path:
        return False
    return all((step.get('node') or '') not in nodes
               or (nodes.get(step.get('node')) or {}).get('status') == 'completed'
               for step in path)


def cycle_drain_ready(record: dict, nodes: dict) -> bool:
    """Whether one line is drained -- the cycle_drain reading: its subgraph is colored, nothing is
    held, and nothing in the subgraph is unfinished. The gate the settle's drain seam asks before it
    questions the cycle_drain plugins; an old line without a subgraph never drains (it can never
    reach the milestone the drain plugins answer at)."""
    if not cycle_nodes_of(record):
        return False
    return not _holding_ids(record) and not cycle_unfinished(record, nodes)


def cycle_sink_ids(record: dict, nodes: dict) -> list:
    """The ends of one line's subgraph: the colored nodes no other colored node depends on -- what
    the drain's insertions hang behind, so a landed round is downstream of the whole delivered
    bundle rather than of one step."""
    colored = cycle_nodes_of(record)
    depended = set()
    for node_id in colored:
        for dep in (nodes.get(node_id) or {}).get('dependencies') or []:
            depended.add(dep)
    return [node_id for node_id in colored if node_id not in depended]


def cycle_empty_subgraph_reason(record: dict) -> str:
    """The honest stopping reason when a cycle's subgraph (`nodes`) is empty: either a legacy line
    written before cycles declared their subgraph (`path` non-empty, no `nodes` key), or a line
    whose subgraph has no nodes colored in yet. Kept separate from `cycle_schedule_block` because
    dispatch and the pick share that gate."""
    cycle_id = str(record.get('id'))
    path = record.get('path') or []
    if not isinstance(record.get('nodes'), list) and path:
        return (f'cycle "{cycle_id}" walked {len(path)} step(s) but colors no nodes into its '
                f'subgraph (a line written before cycles declared their subgraph): it picks '
                f'nothing until work is colored in with `cycle add {cycle_id} <node…>`')
    return (f'cycle "{cycle_id}" has no nodes in its subgraph: it picks nothing until work is '
            f'colored in with `cycle add {cycle_id} <node…>` or `dag add <title> --cycle {cycle_id}`')


def drop_node_from_cycles(state: dict, node_id: str) -> list:
    """Take one node id out of the line account: every subgraph that colored it loses it, every
    roster holding it lays the claim down, and every `path` step naming it is dropped -- the line
    side of "this node is gone". The graph tool's `rm` calls it under the same lock as its own
    write, so no line is left coloring, holding or citing an id the graph no longer has (the
    tidy-up `split` performs through `_swap_colored_node`, for a node that has a replacement).

    A path step is history, and a history entry that names a node the graph no longer holds is a
    reference to nothing: it is dropped with the rest. A line whose only evidence of work was such
    a step therefore reads as "nothing finished to archive" rather than as archived -- what is
    gone is gone from the account too.

    Hands back the ids of the lines it changed. The document is not written here: the caller hands
    the state to `_write_state` when the list is not empty.

    A line this tidy-up emptied of everything (`dag rm` took its last colored node, its last claim
    and its last step) reads as a line with nothing on it -- and when that line is the one the
    default-line pointer names, the pointer goes with it: a pointer at a line with nothing on it
    reads as no pointer (`default_cycle_id`), so the record says so instead of keeping a stale
    hand-edited-looking value behind."""
    changed = []
    for record in state.get('cycles', []):
        colored = cycle_nodes_of(record)
        held = _holding_of(record)
        path = record.get('path') or []
        kept_colored = [x for x in colored if x != node_id]
        kept_held = [item for item in held if item.get('id') != node_id]
        kept_path = [step for step in path if (step or {}).get('node') != node_id]
        colored_changed = len(kept_colored) != len(colored)
        held_changed = len(kept_held) != len(held)
        path_changed = len(kept_path) != len(path)
        if not colored_changed and not held_changed and not path_changed:
            continue
        if colored_changed:
            _set_nodes(record, kept_colored)
        if held_changed:
            _set_holding(record, kept_held)
        if path_changed:
            record['path'] = kept_path
        if state.get('current') == record.get('id') and is_empty_cycle(record):
            state.pop('current', None)
        record['updated_at'] = _now()
        changed.append(record.get('id') or '')
    return changed


def cycle_schedule_block(record: dict, nodes: dict) -> str | None:
    """Whether one line may schedule right now -- the one gate every picking reading passes
    through: a paused line claims and opens nothing new (what it holds keeps settling), and an
    archived line has nothing left to pick by definition. The sentence spells the refusal and names
    the way back."""
    if cycle_paused(record):
        return (f'cycle "{record["id"]}" is paused (the `cycle pause` bit is on): it claims and '
                f'opens nothing new. To carry on: sw cycle resume {record["id"]}')
    if cycle_archived(record, nodes):
        return (f'cycle "{record["id"]}" is archived (its subgraph is fully delivered -- a '
                f'milestone): it refuses new work until nodes are colored back in. To run again: '
                f'sw cycle add {record["id"]} <node…>')
    return None


def color_conflict(cycles: list, self_id: str | None, node_id: str):
    """The gate of a coloring that would break exclusive ownership: an unfinished node belongs to
    at most one line at a time, by subgraph and by claim alike.

    Returns `None` when the node is free, otherwise `(how, other_id)` with `how` one of
    `colored` / `held` -- the caller spells the refusal. `self_id` is the line being colored
    (`None` while it is still being created); re-coloring into itself is how a claim and a color
    land in one write, and never a conflict."""
    for other in cycles:
        if other.get('id') == self_id:
            continue
        if node_id in cycle_nodes_of(other):
            return 'colored', other.get('id')
        if node_id in _holding_ids(other):
            return 'held', other.get('id')
    return None


def assigned_node_ids(cycles: list) -> set:
    """Every node id some line has a claim on -- colored into a subgraph or held right now. The one
    membership reading of "assigned": a node outside this set and not delivered is `unassigned`."""
    out = set()
    for record in cycles:
        out.update(cycle_nodes_of(record))
        out.update(_holding_ids(record))
    return out


# ── the default line: the explicit pointer ───────────────────────────────────

def is_empty_cycle(record: dict) -> bool:
    """Whether one line has no colored subgraph, no active claims, and no walked history: the
    reading `cycle rm` judges a candidate on, and the one a default-line pointer at the line is
    discounted by -- a pointer at a line with nothing on it has nothing to point at."""
    return (not cycle_nodes_of(record)
            and not _holding_ids(record)
            and not (record.get('path') or []))


def default_cycle_id(state: dict) -> str | None:
    """The default-line pointer of one state.json reading: the top-level `current` key, a line id.
    Absent, empty, naming a line that is not on the record, or naming a line that is completely
    empty (`is_empty_cycle`: no subgraph, no claims, no walked history) all read as "no pointer" --
    the fallback derivation answers instead, so a hand-edited, half-merged, or emptied pointer can
    never blackhole the unnamed reading."""
    pointer = state.get('current')
    if not isinstance(pointer, str) or not pointer:
        return None
    record = next((c for c in state.get('cycles', []) if c.get('id') == pointer), None)
    return pointer if record is not None and not is_empty_cycle(record) else None


def resolve_default_cycle(state: dict) -> dict | None:
    """The one reading of "the line to act on when the caller names none": the explicit pointer
    first (`cycle start` wrote it), the single line holding nodes underneath it. A pointed line
    answers even when it holds nothing -- the pointer is what makes the default explicit -- but a
    pointer at a completely empty line has already been discounted by `default_cycle_id`, so the
    fallback below is what answers for that shape."""
    pointer = default_cycle_id(state)
    if pointer is not None:
        return next(c for c in state.get('cycles', []) if c.get('id') == pointer)
    running = [c for c in state.get('cycles', []) if _holding_ids(c)]
    return running[0] if len(running) == 1 else None


def _entry(cycles: list, cycle_id: str, title: str | None, now: str) -> dict:
    """The block both set-up verbs share: the id must be unused, and no key beyond what was stated
    lands."""
    for c in cycles:
        if c['id'] == cycle_id:
            print(f'Error: cycle "{cycle_id}" already exists', file=sys.stderr)
            sys.exit(1)
    if not title:
        title = f'Cycle {now[:10]}'
    entry = {
        'id': cycle_id, 'title': title,
        # Nothing is in hand until `hold` claims a node; `path` is the steps walked.
        'holding': [], 'path': [],
        'created_at': now, 'updated_at': now,
    }
    return entry


# ── the refusal sentences of the gates (one judgement, one wording) ──────────

def _node_or_refuse(graph: dict, node_id: str, verb: str) -> dict:
    """One node id resolved against the graph: an id that is not on it refuses the call -- a
    coloring names work, and a name off the graph names nothing."""
    row = graph.get(node_id)
    if row is None:
        print(f'Error: {verb}: node "{node_id[:8]}" is not on the graph; nothing was changed.',
              file=sys.stderr)
        sys.exit(2)
    return row


def _refuse_delivered(node_id: str, cycle_id: str, verb: str) -> None:
    """A delivered node refuses every door with one sentence -- the same impossible request
    presents the same face whichever verb met it. What stays the verb's own is the tier, a start's
    refusal being the launcher's call not being taken (2) and the record verbs' the account
    refusing the write (1), and the tail naming what the refusal left undone."""
    middle = (f'node "{node_id[:8]}" is already delivered; coloring is for work, and a delivered '
              f'node cannot enter cycle "{cycle_id}"\'s subgraph.')
    if verb == 'start':
        print(f'Error: {middle} Nothing was created.', file=sys.stderr)
        sys.exit(2)
    if verb == 'cycle add':
        print(f'Error: {middle} Nothing was changed.', file=sys.stderr)
    else:
        print(f'Error: {middle} Nothing was claimed.', file=sys.stderr)
    sys.exit(1)


def _refuse_conflict(how: str, node_id: str, other_id, verb: str) -> None:
    """The coloring gate's refusal, naming the line that owns the node. `hold`'s tier is the
    claim's own (1); the set-up verbs refuse before the line exists (2)."""
    if how == 'colored':
        print(f'Error: node "{node_id[:8]}" is already colored into cycle "{other_id}" -- '
              f'one unfinished node belongs to one cycle at a time. '
              f'Run it there, or take it in there first. Nothing was changed.', file=sys.stderr)
    else:
        print(f'Error: node "{node_id[:8]}" is already held by cycle "{other_id}" -- '
              f'one node belongs to one cycle at a time. '
              f'Close it there first, or pick another node. Nothing was claimed.', file=sys.stderr)
    sys.exit(2 if verb == 'start' else 1)


# ── the set-up verbs ─────────────────────────────────────────────────────────

def cmd_cycle_create(cycle_id: str, title: str | None) -> None:
    """Create a line of work, coloring nothing in: `sw cycle add` is how work enters its subgraph,
    and `hold` is how a node is claimed into it.

    Several lines may exist and run at once; nothing here refuses a second one. What keeps them
    from colliding is the account (`claim_nodes`'s exclusive claim) -- one node belongs to one line
    at a time -- and a bare `advance` lands on the default line (`cycle start`'s pointer, then the
    single line holding nodes).
    """
    with _ledger_lock():
        state = _read_state()
        entry = _entry(state['cycles'], cycle_id, title, _now())
        state['cycles'].append(entry)
        _write_state(state)
    print(f'CREATED: cycle "{cycle_id}"')


def _split_nodes(raw) -> list:
    """`--nodes id1,id2` → `['id1', 'id2']`: strip blanks, dedupe, keep the order.

    Takes a string and takes a list: `cycle start` splits the command line first, while an
    in-process caller may hand the list it already holds. Both shapes come through this one door,
    so `art` cannot be split into `['a','r','t']` on one of the two paths."""
    if isinstance(raw, (list, tuple)):
        items = [str(x).strip() for x in raw]
    else:
        items = [x.strip() for x in str(raw or '').split(',')]
    out = []
    for item in items:
        if item and item not in out:
            out.append(item)
    return out


def cmd_cycle_start(cycle_id: str, title: str | None, nodes=None, parallel=None) -> None:
    """Create a line AND color and pin its opening nodes: one command.

    `--nodes` is the line's first subgraph, and it is **required**: ownership is explicit from
    birth. The ready nodes among them (todo, every dependency delivered, held by no other line)
    are pinned in ranking order, as many as the line's width allows -- and a start that cannot pin
    one refuses, the line never standing: coloring and pinning and creating are one write.

    `--parallel` is how many slots this line holds at once: it lands in exactly the
    `policies.parallel` slot. Not given, the width is read off the chain's wide layers alone (the
    project layer, then the machine layer, then the factory 1) -- the line's own slot is being
    created here, so no line layer exists to read yet.

    The whole body runs under the ledger lock: the pick must not read the DAG while another
    `cycle start` is mid-claim, or both lines pin the same node.
    """
    pipeline = _load_pipeline()
    project = _resolve_project_root(Path.cwd())
    wanted = _split_nodes(nodes)
    if not wanted:
        print('Error: sw cycle start colors and pins the opening nodes: pass --nodes '
              '(the ids to color into this line). To set a line up without pinning, '
              'use sw cycle create, then color work in with sw cycle add. '
              'Nothing was created.', file=sys.stderr)
        sys.exit(2)
    # The command-line slot goes through the same parsing door `sw config set --cycle` uses: a
    # positive integer lands on disk, `off` leaves the slot unset (the chain answers).
    stated = _parse_policy_value('parallel', parallel) if parallel is not None else None
    with _ledger_lock():
        state = _read_state()
        # Every gate is judged before the account moves: a refused start leaves not one byte --
        # the line never stands, so a launcher never inherits a half-opened line.
        graph = _read_dag() or {}
        for node_id in wanted:
            row = _node_or_refuse(graph, node_id, 'sw cycle start')
            if row.get('status', 'todo') == 'completed':
                _refuse_delivered(node_id, cycle_id, 'start')
            hit = color_conflict(state['cycles'], None, node_id)
            if hit is not None:
                _refuse_conflict(hit[0], node_id, hit[1], 'start')
        # The opening pin reads the width off the wide layers alone: the line's own slot is being
        # created here, so no line layer exists to read.
        cap = stated if stated is not None else pipeline.cycle_parallel(project)
        ranked = pipeline.ranked_ready_nodes(project, limit=cap, scope=wanted)
        if not ranked:
            print(f'Error: cycle "{cycle_id}": none of its opening nodes is ready yet (each must '
                  f'be todo with every dependency delivered, and held by no other line). '
                  f'Color in the nodes whose dependencies are delivered, or deliver the blockers '
                  f'first. Nothing was created.', file=sys.stderr)
            sys.exit(2)
        now = _now()
        entry = _entry(state['cycles'], cycle_id, title, now)
        if stated is not None:
            entry['policies'] = {'parallel': stated}
        # The line's subgraph is exactly what it was told to color; the pins come out of that
        # subgraph, ready ones first, as many as the width allows.
        _set_nodes(entry, wanted)
        _set_holding(entry, [{'id': n['id'], 'since': entry['created_at']} for n in ranked])
        state['cycles'].append(entry)
        # The default-line pointer is explicit from here on: this line is where an unnamed call lands.
        state['current'] = entry['id']
        _write_state(state)
    print(f'CREATED: cycle "{cycle_id}"')
    print(f'STARTED: cycle "{cycle_id}" → {ranked[0].get("title", ranked[0]["id"])}'
          + (f'  ({len(ranked)} node(s) pinned)' if len(ranked) > 1 else ''))


def cmd_cycle_add(cycle_id: str, node_ids) -> None:
    """Color nodes into one line's subgraph -- the way an `unassigned` node is taken in.

    Explicit ownership is the one path to scheduling: a node taken in here becomes this line's to
    run, and coloring unfinished work into an archived line is the explicit un-archive. The whole
    batch is one write under the lock: every id is resolved and judged first, and a refusal colors
    nothing."""
    wanted = [n for n in (node_ids or []) if n]
    if not wanted:
        print('Error: cycle add names at least one node id. Nothing was changed.', file=sys.stderr)
        sys.exit(2)
    with _ledger_lock():
        state = _read_state()
        cycle = _find_cycle(state, cycle_id)
        graph = _read_dag() or {}
        keys = []
        for node_id in wanted:
            row = _node_or_refuse(graph, node_id, 'sw cycle add')
            if row.get('status', 'todo') == 'completed':
                _refuse_delivered(node_id, cycle_id, 'cycle add')
            hit = color_conflict(state['cycles'], cycle_id, node_id)
            if hit is not None:
                _refuse_conflict(hit[0], node_id, hit[1], 'cycle add')
            keys.append(node_id)
        _set_nodes(cycle, cycle_nodes_of(cycle) + keys)
        cycle['updated_at'] = _now()
        _write_state(state)
    print(f'COLORED: {cycle_id} ← {", ".join(k[:8] for k in keys)}'
          f'  (its subgraph now holds {len(cycle_nodes_of(cycle))} node(s))')


def cmd_cycle_pause(cycle_id: str) -> None:
    """Put one line on pause: the explicit bit that stops it claiming and opening anything new
    (what it holds keeps settling). Idempotent."""
    with _ledger_lock():
        state = _read_state()
        cycle = _find_cycle(state, cycle_id)
        if cycle.get('paused') is not True:
            cycle['paused'] = True
            cycle['updated_at'] = _now()
            _write_state(state)
    print(f'PAUSED: {cycle_id} (it claims and opens nothing new; what it holds keeps settling)')


def cmd_cycle_resume(cycle_id: str) -> None:
    """Take one line off pause: the bit comes off the record, and nothing else moves. Idempotent."""
    with _ledger_lock():
        state = _read_state()
        cycle = _find_cycle(state, cycle_id)
        if cycle.get('paused') is True:
            cycle.pop('paused', None)
            cycle['updated_at'] = _now()
            _write_state(state)
    print(f'RESUMED: {cycle_id}')


# ── the group's queries ──────────────────────────────────────────────────────

def cmd_cycle_list() -> None:
    """Every line on disk, each with its derived state word -- running / waiting / paused /
    archived / idle, read off the pause bit, the holding, the walked path and the graph's gates
    (`planner.cycle_derived_state`), never stored."""
    state = _read_state()
    if not state.get('cycles'):
        print('No cycles found.')
        return
    pipeline = _load_pipeline()
    nodes = _read_dag() or {}
    print(f'{"ID":<22} {"Title":<34} {"State":<12} {"Steps":<6} {"Node":<10}')
    print('-' * 88)
    for c in state['cycles']:
        holding = _holding_ids(c)
        node = holding[0][:8] if holding else '-'
        if len(holding) > 1:
            node += f'+{len(holding) - 1}'
        word = pipeline.cycle_derived_state(c, nodes, pipeline.cycle_when_shelved(None, c))
        print(f'{c["id"]:<22} {c.get("title","?"):<34} '
              f'{word:<12} {len(c.get("path") or []):<6} {node:<10}')


def cmd_cycle_current() -> None:
    """The lines that matter right now: every one running, paused, or waiting on a human gate.

    The word is derived, never stored (`planner.cycle_derived_state`): paused dominates, then the
    derived archive (a milestone -- history, left out of this reading), then holding nodes, then a
    human gate. An idle line -- nothing in hand, no gate -- is left out: it is not carrying work,
    and this reading is about the lines that are.

    A line can hold several nodes at once (its width): this reading lists every one of them, each
    with its own claim moment on its own line.
    """
    state = _read_state()
    pipeline = _load_pipeline()
    nodes = _read_dag() or {}
    words = {c['id']: pipeline.cycle_derived_state(c, nodes, pipeline.cycle_when_shelved(None, c))
             for c in state.get('cycles', [])}
    lines = [c for c in state.get('cycles', []) if words[c['id']] not in ('idle', 'archived')]
    if not lines:
        print('No running cycles.')
        return
    for c in lines:
        word = words[c['id']]
        # ● running, ○ waiting on a human or paused -- one glance says whether this line moves on
        # by itself.
        mark = '●' if word == 'running' else '○'
        print(f'{mark} {c["id"]} — {c.get("title","")}  [{word}]')
        print(f'  Policy: {_policy_line(c)}  Steps walked: {len(c.get("path") or [])}')
        holding = _holding_of(c)
        if holding:
            for item in holding:
                print(f'  Node: {item["id"]}  (since {item.get("since") or "?"})')
        else:
            print('  Node: (none in hand)')


def cmd_cycle_show(cycle_id: str, node_id: str) -> None:
    """One node's standing in this cycle: the signal on disk and the cycle's own hand."""
    state = _read_state()
    cycle = _find_cycle(state, cycle_id)
    item = next((h for h in _holding_of(cycle) if h['id'] == node_id), None)
    if item:
        print(f'cycle {cycle_id}: holding {node_id} since {item.get("since") or "?"}')
    else:
        step = next((s for s in reversed(cycle.get('path') or [])
                     if s.get('node') == node_id), None)
        if step:
            print(f'cycle {cycle_id}: walked {node_id} → {step.get("result")} '
                  f'({step.get("started_at")} .. {step.get("ended_at")})')
        else:
            print(f'cycle {cycle_id}: nothing about {node_id} (not in hand, not in the path)')
    sig = _read_signal(cycle_id, node_id)
    if sig:
        print(f'  signal: {sig.get("status")}  {sig.get("summary","")}')
        if sig.get('outputs'):
            print(f'  outputs: {json.dumps(sig["outputs"], ensure_ascii=False)}')
    else:
        print('  signal: (none)')


# ── the group's writes ───────────────────────────────────────────────────────

def claim_nodes(cycle_id: str, node_ids: list) -> None:
    """Claim one or more nodes for a line -- and color them into its subgraph in the same write.

    This is how work is taken: another line's pick skips it. The claim is exclusive ACROSS cycles,
    and the account is where that is enforced -- by the coloring gate above all: a node another
    line colors or holds refuses the whole batch, and nothing is claimed. The batch is not a new
    operation -- it is this one, N times, under one lock, all or none.

    Coloring on the claim is what keeps the subgraph the one path to scheduling: a claim is as
    explicit as ownership gets, so the node it names joins the line's `nodes` right here. A line
    can hold several nodes at once (its width), so claiming one more onto a line that already has
    nodes is not an error -- that write is "open one more slot"; re-claiming the same id is allowed
    (restart semantics).

    A claim is a claim on work: the node has to be on the graph, and not delivered -- a delivered
    node is history, and a claim on it would strand a cell no session may run.
    """
    nodes = [n for n in node_ids if n]
    if not nodes:
        print('Error: `hold` needs at least one node id.', file=sys.stderr)
        sys.exit(2)
    with _ledger_lock():
        state = _read_state()
        cycle = _find_cycle(state, cycle_id)
        graph = _read_dag() or {}
        holding = _holding_of(cycle)
        colored = cycle_nodes_of(cycle)
        now = _now()
        for node_id in nodes:
            row = _node_or_refuse(graph, node_id, 'hold')
            if row.get('status', 'todo') == 'completed':
                _refuse_delivered(node_id, cycle_id, 'hold')
            hit = color_conflict(state['cycles'], cycle_id, node_id)
            if hit is not None:
                _refuse_conflict(hit[0], node_id, hit[1], 'hold')
            if not any(item['id'] == node_id for item in holding):
                holding.append({'id': node_id, 'since': now})
            if node_id not in colored:
                colored.append(node_id)
        _set_holding(cycle, holding)
        _set_nodes(cycle, colored)
        cycle['updated_at'] = now
        _write_state(state)
    holding = _holding_of(cycle)
    lines = [f'CURRENT_NODE: {cycle_id} → {holding[0]["id"]}'] if holding else []
    lines += [f'HOLDING   : {cycle_id} → {item["id"]}' for item in holding[1:]]
    print('\n'.join(lines))


def cmd_cycle_hold(cycle_id: str, node_id: str) -> None:
    """One node's claim, kept for the callers that name exactly one (the `cycle` group's old verb)."""
    claim_nodes(cycle_id, [node_id])


def cmd_cycle_retry(cycle_id: str, node_id: str, summary: str | None,
                    drop: bool = False) -> None:
    """Take a node's ticket out of the way so its run can be retried.

    Retrying a node whose run came back not delivered needs this: without it the old terminal signal
    stays on disk, so the next reader calls it finished again -- an infinite retry that never retries.

    By default the note is rewritten as `pending` (the mark a retry leaves behind, and readers wait
    on it as on a red light). `--drop` leaves no note at all: that is the step a retry really starts
    from -- as long as one `pending` note is there, `plan` always answers `wait` and not a byte
    moves (this has stalled a line).
    """
    if drop:
        # Loading happens outside the lock: it is not part of this read-modify-write.
        pipeline = _load_pipeline()
    with _ledger_lock():
        state = _read_state()
        _find_cycle(state, cycle_id)
        sp = _signal_path(cycle_id, node_id)
        remove = _loader().load_shared('jsonio').unlink_with_retry
        if drop:
            if sp.exists():
                remove(sp)
            # The session's own stamp goes too: leaving it means the retry can never be dispatched
            # (dispatch skips this slot; see nextcmd). That stamp lives in the same place as the
            # prompt / claim (`prompts.started_marker`), and all this hands over is "which line,
            # which slot" -- the landing rule is not spelled out a second time here.
            remove(pipeline.started_marker(ledger_dir_for(None).parent, cycle_id, node_id))
            print(f'Signal dropped (no ticket left): {sp}')
            return
        if sp.exists():
            remove(sp)
        p = _write_signal(cycle_id, node_id, 'pending',
                          summary or 'Node restarted (previous signal cleared)', {})
    print(f'Signal cleared and rewritten as pending: {p}')


def cmd_cycle_close(cycle_id: str, node_id: str, result: str) -> None:
    """Record the step and let the node go.

    The node leaves the cycle's hand here, which is what lets the next pick take it (or the close
    command open the next one). The other nodes this line holds are left alone. The DAG status is a
    separate writer's job -- the conductor runs `dag-manage status` itself -- so this only owns the
    cycle's own record.
    """
    if result not in VALID_NODE_RESULTS:
        print(f'Error: --result must be one of {sorted(VALID_NODE_RESULTS)}', file=sys.stderr)
        sys.exit(1)
    with _ledger_lock():
        state = _read_state()
        cycle = _find_cycle(state, cycle_id)
        holding = _holding_of(cycle)
        item = next((h for h in holding if h['id'] == node_id), None)
        if item is None:
            names = ', '.join(h['id'][:8] for h in holding) or 'nothing'
            print(f'Error: cycle "{cycle_id}" is not holding {node_id}'
                  + f' (it holds {names})'
                  + '; nothing was changed.', file=sys.stderr)
            sys.exit(1)

        now = _now()
        step = {
            'node': node_id,
            'started_at': item.get('since'),
            'ended_at': now,
            'result': result,
        }
        cycle.setdefault('path', []).append(step)
        _set_holding(cycle, [h for h in holding if h['id'] != node_id])
        cycle['updated_at'] = now
        _write_state(state)
    print(f'NODE_CLOSED: {cycle_id} → {node_id} {result} '
          f'(path is now {len(cycle["path"])} step(s))')


def cmd_cycle_rename(cycle_id: str, title: str) -> None:
    with _ledger_lock():
        state = _read_state()
        cycle = _find_cycle(state, cycle_id)
        cycle['title'] = title
        cycle['updated_at'] = _now()
        _write_state(state)
    print(f'RENAMED: "{cycle_id}" → "{title}"')


def _safe_segment(cycle_id: str) -> bool:
    """Whether a line id is a single safe path segment for the sweep that removes its signals
    directory: non-empty, never `.` or `..`, and no separator in it. The id comes off the command
    line, so this gate is the one thing between a caller and a `rmtree` -- the sweep may drop a
    directory it cannot name, never walk out of `signals/`."""
    return (bool(cycle_id) and cycle_id not in ('.', '..')
            and '/' not in cycle_id and '\\' not in cycle_id)


def _sweep_sidecar_dir(path: Path, attempts: int = 4) -> None:
    """One sidecar directory gone, retried while the disk briefly refuses it (a reader of a file
    inside it still closing). A leftover that outlasts the retries raises: the sweep's own guard
    answers for it, so the removal never folds a real refusal into silence on its own."""
    for attempt in range(attempts):
        try:
            shutil.rmtree(path)
            return
        except FileNotFoundError:
            return                          # already gone: gone is what the sweep wants
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.05 * (attempt + 1))


def cmd_cycle_remove(cycle_ids) -> None:
    """Take one or more unstarted lines off the book, the whole batch in one write.

    All-or-nothing under the lock: every id is resolved and judged before a byte moves, and any
    refusal drops the whole batch -- a line holding nodes, one that has walked steps (`path`
    history), or one already archived (a milestone) refuses the batch it is named in, each with
    its own sentence and `nothing was changed.` at the end.

    What a landed removal does to the rest of the account: the colored-but-unstarted nodes simply
    fall out of the line's subgraph, which is how they read `unassigned` again -- ownership IS the
    subgraph, so no graph write is involved. `current` is cleared when it points at a removed
    line. The sweep after the write takes the line's machine-local sidecars with it -- the signals
    directory, the launch papers (`meta/launch/<id>`, what `dag rm` of held cells leaves behind)
    and the route note (`meta/routes/<id>.json`, the anchor a host-side machine may have written)
    -- so a removed id may be reused clean; an id that is not a single safe path segment is left
    unswept rather than guessed at.
    """
    wanted = []
    for cycle_id in cycle_ids or []:
        if cycle_id and cycle_id not in wanted:
            wanted.append(cycle_id)
    if not wanted:
        print('Error: cycle rm names at least one cycle id. Nothing was changed.',
              file=sys.stderr)
        sys.exit(2)
    with _ledger_lock():
        state = _read_state()
        graph = _read_dag() or {}
        targets = []
        for cycle_id in wanted:
            record = next((c for c in state['cycles'] if c.get('id') == cycle_id), None)
            if record is None:
                print(f'Error: cycle "{cycle_id}" not found in state.json', file=sys.stderr)
                sys.exit(1)
            held = _holding_ids(record)
            if held:
                print(f'Error: cycle "{cycle_id}" is currently holding '
                      f'{", ".join(x[:8] for x in held)} -- close or drop its claims first; '
                      f'nothing was changed.', file=sys.stderr)
                sys.exit(1)
            steps = record.get('path') or []
            if steps:
                print(f'Error: cycle "{cycle_id}" has walked {len(steps)} step(s) (history '
                      f'cannot be removed); nothing was changed.', file=sys.stderr)
                sys.exit(1)
            if cycle_archived(record, graph):
                print(f'Error: cycle "{cycle_id}" is archived (a milestone cannot be removed); '
                      f'nothing was changed.', file=sys.stderr)
                sys.exit(1)
            targets.append(cycle_id)
        dropped = set(targets)
        state['cycles'] = [c for c in state['cycles'] if c.get('id') not in dropped]
        if isinstance(state.get('current'), str) and state['current'] in dropped:
            state.pop('current', None)
        _write_state(state)
        # The sidecar sweep rides a removal that has already landed: signals, launch papers and the
        # route note are machine-local leftovers of a line the ledger no longer knows. Each cleanup
        # runs behind its own guard, so one leftover the disk refuses never skips the rest -- the
        # other sidecars of THIS line and every sidecar of the lines beside it still go, and what
        # stays behind is inert: nothing reads a removed line's sidecars, and the next attempt or
        # a hand takes it.
        pipeline = _load_pipeline()
        root = ledger_dir_for(None)
        for cycle_id in targets:
            if not _safe_segment(cycle_id):
                continue
            for remove in (
                    lambda: _sweep_sidecar_dir(root / 'signals' / cycle_id),
                    lambda: _sweep_sidecar_dir(pipeline.launch_dir(root.parent, cycle_id)),
                    lambda: _loader().load_shared('jsonio').unlink_with_retry(
                        root / 'meta' / 'routes' / f'{cycle_id}.json'),
            ):
                try:
                    remove()
                except OSError:
                    pass              # the removal itself has succeeded where it could; the rest went on
    for cycle_id in targets:
        print(f'REMOVED: cycle "{cycle_id}"')


# ── the policies: the knobs a line states itself ─────────────────────────────
# `cycle.policies` is this line's own layer of the knob chain, and it holds the **folded** set: the
# knobs the table declares for the cycle layer and for no wide layer. A knob that also takes a wide
# layer (`when_shelved`, `parallel`) is a chain knob -- the chain reads it with its own fall-through
# to the project layer (and, for those two, the global layer), so folding it here would read as
# "one line can override the machine" where the chain says otherwise. The tables below are derived
# from `knobs.specs()` -- no plugin's name is spelled in this file.

#: The folded table: every knob that takes the cycle layer and no wide layer. What `cycle_policy`
#: reads, and what the record side answers for.
_SPECS = {key: cell for key, cell in knobs.specs().items()
          if 'cycle' in knobs.layers_of(cell)
          and not ({'project', 'global'} & set(knobs.layers_of(cell)))}
#: The gate table: every knob that takes the cycle layer at all -- the same cells the chain reads,
#: so a write refuses exactly what a read would skip. `parallel` and `model` live here beside the
#: folded set.
POLICY_SPECS = {key: cell for key, cell in knobs.specs().items()
                if 'cycle' in knobs.layers_of(cell)}
#: The knobs every line carries a value for, in the order a reading prints them. Their defaults are
#: the knob table's (writing a value for either again here would be a second source for it).
POLICY_DEFAULTS = {key: spec['default'] for key, spec in _SPECS.items()
                   if spec.get('default') is not None}
POLICY_VALUES = {key: tuple(_SPECS[key].get('values') or ())
                 for key in POLICY_DEFAULTS if _SPECS[key]['kind'] == 'word'}
#: Integer policies: an integer value, with `off` to cancel. `parallel` does not live here: it
#: takes the wide layers too, so the chain reads it -- today the folded set carries no integer.
POLICY_COUNTS = tuple(sorted(key for key, spec in _SPECS.items() if spec['kind'] == 'integer'))
#: Numeric policies: no candidate table, the value parses as a number; `off` cancels (absent means
#: "not configured"). The thresholds of the plugins that declare a metric land here -- they are
#: **this line's own rules**, so they ride on the cycle record.
POLICY_NUMBERS = tuple(sorted(key for key, spec in _SPECS.items() if spec['kind'] == 'number'))
#: Word policies: the value must be in the candidate table, `off` clears it, and there is no
#: default -- a line that never configured it falls to the next level of the chain, and nothing
#: changes. `spawner` lives here, and so does a plugin's word knob that names no default; `model`
#: does not (it takes the project layer too, so the chain reads it).
POLICY_WORDS = tuple(sorted(key for key, spec in _SPECS.items()
                            if spec['kind'] == 'word' and spec.get('default') is None
                            and key not in POLICY_DEFAULTS))
POLICY_WORD_CHOICES = {key: tuple(_SPECS[key].get('values') or ()) for key in POLICY_WORDS
                       if _SPECS[key].get('values')}
#: The union of legal policy keys: the tables are the whole source, computed once here -- the
#: cycle layer's write-side refusal and `--help`'s vocabulary both read this.
POLICY_KEYS = tuple(sorted(POLICY_SPECS))


def cycle_policy(cycle: dict) -> dict:
    """This line's effective folded policies right now: every folded knob with a factory value
    filled in with that default (the knob table's -- this file keeps no second copy of a default),
    plus every value the line states on its own record, parsed by its kind.

    A value the kind refuses (a hand-edited record) is read as not stated rather than raising: the
    reading side of a state record is tolerant, the writing side is what refuses. `parallel` and
    `model` are not in the set -- the chain reads them (`pipeline.cycle_parallel`, and
    `_policy_line`'s route reading below); the readings that print a whole set lay the chain's
    answers on top.
    """
    stated = cycle.get('policies') or {}
    out = dict(POLICY_DEFAULTS)
    for key, value in stated.items():
        spec = _SPECS.get(key)
        if spec is None:
            continue
        parsed = knobs.parse(spec['kind'], value, spec.get('values'))
        if parsed is not None:
            out[key] = parsed
    return out


def _policy_line(cycle: dict) -> str:
    """The set the `Policy:` row prints: the folded policies, then the chain knobs laid on top --
    the shelved answer, the width, the worktree mode and the route take the wide layers too, so
    none of them is folded and all are answered by the chain. The route is laid on only when
    somebody states one: an unset route everywhere is the absence of the key, which is exactly how
    a reader reads it."""
    pipeline = _load_pipeline()
    parallel = pipeline.cycle_parallel(None, cycle)
    when_shelved = pipeline.cycle_when_shelved(None, cycle)
    resolved = knobs.resolve(None, cycle=cycle)
    worktree_mode = resolved.get('worktree_mode', (None, None))[0]
    route = resolved.get('model', (None, None))[0]
    chain = {'when_shelved': when_shelved, 'parallel': parallel}
    if isinstance(worktree_mode, str) and worktree_mode:
        chain['worktree_mode'] = worktree_mode
    if isinstance(route, str) and route:
        chain['model'] = route
    merged = {**cycle_policy(cycle), **chain}
    return ', '.join(f'{key}={value}' for key, value in merged.items())


def _parse_policy_value(key: str, text: str):
    """One policy value from the command line, parsed by its kind; `None` means "drop the entry".

    `off` is a **clearing word** for `number` / `integer` / `word` knobs whose vocabulary does not
    include `off`: it drops this line's entry, which is the same move `sw config unset --cycle`
    makes. On a `switch` or a word knob whose own vocabulary includes `off` (such as
    `worktree_mode`), `off` is an explicit **value** -- dropping its entry is `config unset`'s move.

    Numbers and integers take a positive value only: both are "the last acceptable reading" shaped,
    and a line of 0 would judge every reading as over it.
    """
    spec = POLICY_SPECS.get(key)
    if spec is None:
        print(f'Error: unknown policy {key!r}; valid keys: {list(POLICY_KEYS)}', file=sys.stderr)
        sys.exit(1)
    kind = spec['kind']
    if kind == 'switch':
        if text not in ('on', 'off'):
            print(f'Error: policy {key} must be on or off, got {text!r}', file=sys.stderr)
            sys.exit(1)
        return text
    allowed = spec.get('values')
    off_is_value = allowed is not None and 'off' in allowed
    if not off_is_value and str(text).strip().lower() == 'off':
        return None
    if kind == 'number':
        try:
            parsed = float(text)
        except (TypeError, ValueError):
            print(f'Error: policy {key} takes a positive number or `off`, got {text!r}',
                  file=sys.stderr)
            sys.exit(1)
        if not parsed > 0 or parsed == float('inf'):
            print(f'Error: policy {key} must be positive (a line of 0 fails every reading)',
                  file=sys.stderr)
            sys.exit(1)
        return int(parsed) if parsed.is_integer() else parsed
    if kind == 'integer':
        try:
            parsed = int(str(text).strip())
        except (TypeError, ValueError):
            print(f'Error: policy {key} takes a positive integer or `off`, got {text!r}',
                  file=sys.stderr)
            sys.exit(1)
        if parsed < 1:
            print(f'Error: policy {key} must be at least 1 (a line holds at least one node)',
                  file=sys.stderr)
            sys.exit(1)
        return parsed
    if allowed is not None and text not in allowed:
        hint = '' if off_is_value else ' or `off`'
        print(f'Error: policy {key} must be one of {list(allowed)}{hint}, got {text!r}',
              file=sys.stderr)
        sys.exit(1)
    return text


def write_cycle_policy(cycle_id: str, key: str, value) -> dict:
    """Write one slot of this line's own layer (`value is None` drops it), and hand back the whole
    effective policy set.

    **The one writer of this part of the cycle record**: `sw config set <key> <value> --cycle <id>`
    is its one door, so the record has one writer and one place where its `updated_at` moves.
    """
    if key not in POLICY_SPECS:
        print(f'Error: unknown policy {key!r}; valid keys: {list(POLICY_KEYS)}', file=sys.stderr)
        sys.exit(1)
    with _ledger_lock():
        state = _read_state()
        cycle = _find_cycle(state, cycle_id)
        policies = cycle.setdefault('policies', {})
        if value is None:
            policies.pop(key, None)
        else:
            policies[key] = value
        cycle['updated_at'] = _now()
        _write_state(state)
        return cycle_policy(cycle)


def _set_nodes(record: dict, ids) -> None:
    """Write the subgraph back onto this line: `nodes` lands only when there is something in it --
    a line that colors nothing keeps today's shape (no key at all). The canonical shape (deduped,
    order kept) is the only shape on disk."""
    colored = []
    for node_id in ids:
        if isinstance(node_id, str) and node_id and node_id not in colored:
            colored.append(node_id)
    if colored:
        record['nodes'] = colored
    else:
        record.pop('nodes', None)
