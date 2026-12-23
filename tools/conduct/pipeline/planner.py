"""`plan()` and the settle of one node.

The stop rule, the read-only planner that returns the one next action, and the settle a worker's
own `settle <node>` performs.
"""

from __future__ import annotations

from pathlib import Path

from . import plugin_host, seam
from .store import (_holding_ids, cycle_drain_ready, cycle_empty_subgraph_reason, cycle_nodes_of,
                    cycle_parallel, cycle_schedule_block, cycle_sink_ids, cycle_unfinished,
                    cycle_when_shelved, cycle_paused, cycle_archived,
                    find_cycle, load_dag, load_signal, load_state, normalize_mode,
                    resolve_node_key, running_cycles)
from .nodes import holding_ready_nodes, mode_for, node_holders, node_row, ranked_ready_nodes
from .prompts import started_marker
from .actions import (_ask, _close_commands, _dispatch_many, _holding_tail, _insertions_due,
                      _retry_wait, _sessions_wait, _ticket_wait,
                      _stop_action, attention_items)


def stop_criterion(node: dict | None) -> tuple:
    """(must_stop, why). Only the node's own `mode` speaks here.

    **Whether this line runs on is decided by the node's own mode, and the human gate sits in
    a different place in each of the three tiers.** `auto` has no human gate: the close opens the
    next node itself; `manual`'s gate is in the slot's session -- the whole slot is a back-and-forth
    with the user, and `completed` on the note is the user's own "mark it done, carry on", so the
    closing beat raises no second gate; `checkpoint`'s gate is on the closing beat: one round runs
    and stops, and the next node opens only once the human has approved the delivery
    (`sw dag approve`).

    The line's own `when_shelved` then says whether a round that did not deliver stops the line.
    Those are the only two stop points there are, and both are laid down before the line runs: a
    count in the settings could only add a hidden third one.

    `_settle_plan` uses this same rule for the session's own closing call, and nothing a caller says
    can pry it open: the settle takes no `--continue` / `--stop`, so the rule is the only voice.
    """
    mode = normalize_mode((node or {}).get('mode'))
    if mode == 'checkpoint':
        return True, ('node mode=checkpoint: this round is done, and the next node opens only '
                      'once you approve it')
    return False, ''


_DAG_MODULE = None


def _dag_module():
    """`dag-manage.py` loaded by path: the graph owns the approval reading, and this gate borrows it.

    `delivery_approved` is the one reading of "does the approval cover THIS delivery"; copying it
    here would let the gate and the graph disagree about one judgement. Loaded by path, like every
    cross-file reference in this tree, through the one loader (`store._loader`).
    """
    global _DAG_MODULE
    if _DAG_MODULE is None:
        from .store import _loader
        _DAG_MODULE = _loader().load_by_path('sw_pipeline_dag_manage', seam.dag_manage_path(),
                                             register=True, reuse=True)
    return _DAG_MODULE


def line_stop_gate(cycle: dict, nodes: dict, when_shelved: str | None = None) -> dict | None:
    """A derived stop gate read off the line's path, its policies and the graph: whether this line is
    blocked from picking any new node right now without human action.

    Two gates, checked in order:

      1. Unapproved checkpoint: the most recent step on the path delivered a `mode=checkpoint` node
         whose current graph status is still `completed` and whose approval does not cover that
         delivery (`sw dag approve <node>` clears it).
      2. Shelved stop: the most recent step did not deliver, `when_shelved` in force is not
         `continue`, and that node is still `shelved` on the graph (`sw dag revive <node>` clears it).

    A gate is a reading, never a record: nothing on disk says "stopped", and the gate re-derives
    itself off the records every time it is asked. Anything that clears its own condition -- an
    approval, a revive, an unset -- lets the line pick again.
    """
    path = cycle.get('path') or []
    last = path[-1] if path else None
    # `when_shelved` in force, read off the chain (the line's own slot, then the project layer, the
    # machine layer, `stop` underneath). The caller in hand hands it down (`plan` reads the chain
    # once); without one, the record's own slot answers -- the fallback the readings that hold only
    # the record take.
    effective_when_shelved = (when_shelved if when_shelved is not None
                              else ('continue'
                                    if (cycle.get('policies') or {}).get('when_shelved') == 'continue'
                                    else 'stop'))

    if last and last.get('node'):
        node = nodes.get(last['node']) or {}
        mode = normalize_mode(node.get('mode'))
        if (last.get('result') == 'completed' and node.get('status') == 'completed'
                and mode == 'checkpoint' and not _dag_module().delivery_approved(node)):
            return {'kind': 'checkpoint', 'node_id': last['node'],
                    'reason': (f'node mode=checkpoint ({last["node"][:8]}): this round is done, and '
                               f'the next node opens only once you approve it; to carry on: '
                               f'sw dag approve {last["node"]}, then '
                               f'sw advance --cycle {cycle["id"]} --json')}
        if (last.get('result') != 'completed'
                and effective_when_shelved != 'continue'
                and node.get('status') == 'shelved'):
            return {'kind': 'shelved', 'node_id': last['node'],
                    'reason': (f'node {last["node"][:8]} did not deliver ({last.get("result")}) and '
                               f'is shelved; to carry on: sw dag revive {last["node"]}, then '
                               f'sw advance --cycle {cycle["id"]} --json')}

    return None


def cycle_derived_state(cycle: dict, nodes: dict, when_shelved: str | None = None) -> str:
    """The five-state view of a line, derived and stored nowhere -- checked in this order, and the
    order is the meaning: the explicit pause bit dominates (a paused line claims nothing new,
    whatever else is true), then the derived archive (its subgraph is fully delivered and nothing
    is held -- a milestone), then holding nodes (`running`), then a human gate (`waiting`), and
    `idle` underneath. This is what a human reads where a status used to be."""
    if cycle_paused(cycle):
        return 'paused'
    if cycle_archived(cycle, nodes):
        return 'archived'
    if _holding_ids(cycle):
        return 'running'
    if line_stop_gate(cycle, nodes, when_shelved) is not None:
        return 'waiting'
    return 'idle'


# ── the pure planner ─────────────────────────────────────────────────────────

def plan(project, cycle_id: str | None = None, after: str | None = None,
         preview: bool = False) -> dict:
    """Read state and return the single next action. Writes nothing.

    Two readings, one name: with `after` the question is the closing one -- this node's ticket is on
    disk, and settling it, what would the close record (`_settle_plan`, the rehearsal `sw plan
    --after` prints). Without it the answer is the step `sw advance` would take: pin the cells the
    line has free slots for, dispatch the cells whose material is still missing, or wait.

    `preview` marks the whole reading as the rehearsal it is whenever the caller is one (`sw plan`,
    `sw settle --dry-run`): the closing seam's plugins are asked through their preview faces, and the
    context they get carries the bit, so a plugin that writes hangs that write off the real timing
    and not off this reading. `advance`'s own closing settle plans with the bit off -- that call is
    the real timing, and apply is what follows it.

    `after` names the node the close is about: a line can hold several at once, so "which node is
    this close about" is an argument, not something the cycle's hand can answer. Absent it, the one
    node in hand is taken: a line holding only one has no ambiguity to read.

    **Two gates, each minding its own business**:
      * `settle <node>` is the gate through which a session closes its own node, and it does not ask
        whether the line is running: the node itself says which line it belongs to (on the CLI side
        `resolve_cycle_for_node` settles that), and a line that stopped mid-node would otherwise pin
        that node forever. A close on a line at a human gate still records -- the gate decides what
        is picked NEXT, never whether a finished node can be written down.
      * No other step drives a line at a stop gate: it pins nothing, opens nothing, and the plan
        answers `stop_pipeline` with the gate's own sentence -- naming the one move that clears it.
        The gate is a reading (`line_stop_gate`), so whatever clears its condition lets the line
        pick again.
    """
    project = Path(project).resolve()
    state = load_state(project)

    cycle = find_cycle(state, cycle_id)
    if cycle is None:
        if cycle_id:
            return _ask(f'no cycle named {cycle_id!r}; known cycles: '
                        f'{[c["id"] for c in state.get("cycles", [])]}', requested=cycle_id)
        return _no_line(state)

    scope = cycle_nodes_of(cycle)
    holding = _holding_ids(cycle)
    # `when_shelved` in force, read off the chain once: every branch below that judges a
    # non-delivery (the stop gate in the pick and the free-slot fill, the close's carry-on
    # decision) reads it from here.
    when_shelved = cycle_when_shelved(project, cycle)

    if after is not None:
        # The worker's own closing call: settle the node whose signal it already wrote. The other
        # nodes this line holds stay in hand -- each is closed by its own worker's call. (The
        # closing branch reads the graph itself, inside `_settle_plan`: this pass must stay a
        # single graph read, whoever calls it.)
        closing = after or (holding[0] if len(holding) == 1 else None)
        if closing:
            # The caller's spelling becomes the hand's own id before the gate reads it (the one
            # unique-prefix reading, `resolve_node_key`, over the very ids this gate judges): an
            # eight-character citation lands below as the full id, and the pass adds no second
            # graph read. A spelling that names nothing falls through as it came, and the wait
            # answer below still names the caller's word.
            key = resolve_node_key(closing, holding)
            if key is not None:
                closing = key
        if closing is None or closing not in holding:
            return {'action': 'wait', 'cycle': cycle['id'], 'commands': [],
                    'note': f'{closing[:8] if closing else "(unnamed)"} is not in the hand of '
                            f'{cycle["id"]} (it is holding '
                            f'{", ".join(x[:8] for x in holding)}) -- there is nothing to settle.'}
        sig = load_signal(project, cycle['id'], closing)
        # The worker's own closing call IS the request to close, so a ticket that already says how it
        # went is enough: `completed` and `failed`/`stopped` are both answers, and one of them is not
        # a reason to wait. Only a ticket that is absent or still `pending` leaves nothing to settle.
        if sig is None or sig.get('status') == 'pending':
            return {'action': 'wait', 'cycle': cycle['id'], 'commands': [],
                    'node_id': closing,
                    'note': f'{closing[:8]} has not handed in a note yet '
                            f'(signals/{cycle["id"]}/{closing[:8]}….json is absent, or still '
                            f'pending) -- there is nothing to settle.'}
        return _settle_plan(project, cycle, closing, sig, preview=preview,
                            when_shelved=when_shelved)

    dag = load_dag(project)
    nodes = dag.get('nodes') or {}

    # The pause bit speaks before every branch of the forward plan: a paused line opens nothing new
    # -- not a pick, and not a session for a cell already in hand. (Settling what is in hand still
    # works -- the closing branch above ran before this gate -- because the pause is on the line's
    # forward motion, not on recording what finished.) An archived line cannot be here: the archive
    # requires an empty hand, and `_pick_next` answers it below.
    if cycle_paused(cycle):
        return _stop_action(project, cycle, cycle_schedule_block(cycle, nodes) or '', [], dag=dag)

    # No node in hand: the cycle is starting, or every node it carried has been closed. Either way
    # the only question is what the line's own subgraph has -- the schedule block and the stop gate
    # are `_pick_next`'s own doors, so the reading stays in one place.
    if not holding:
        return _pick_next(project, cycle, scope, nodes, dag, when_shelved)

    # Every node in hand has a terminal ticket: the batch is over, and the close is what consumes
    # them -- one per call, the same stable state there has always been. A node whose ticket has
    # not been written yet is dispatched (its session is already the thing that writes it); a
    # `pending` ticket is the retry case (a cleared signal), and there is nothing to start for it.
    sigs = {x: load_signal(project, cycle['id'], x) for x in holding}
    terminal = [x for x in holding if (sigs[x] or {}).get('status') not in (None, 'pending')]
    if terminal:
        return _ticket_wait(cycle, terminal[0], holding)
    fresh = [x for x in holding if sigs[x] is None]
    waiting = [x for x in fresh if not started_marker(project, cycle['id'], x).is_file()]
    if waiting:
        # Freshly pinned nodes are what a dispatch is for. A node whose session already runs is left
        # out of the list: handing it to the spawner again would boot a second session onto it.
        gated = _plugin_gate(project, cycle, waiting, dag)
        if gated is not None:
            return gated
        return _dispatch_many(project, cycle, waiting, dag=dag)
    if fresh:
        # The slots a settled node freed: a line wider than one keeps itself full here, on the same
        # ranking a first pick uses. Nothing ready means the running cells are all there is.
        slots = max(cycle_parallel(project, cycle) - len(holding), 0)
        if slots:
            filled = _fill_slots(project, cycle, scope, slots, dag, when_shelved)
            if filled is not None:
                return filled
        return _sessions_wait(cycle, fresh, holding)
    return _retry_wait(cycle, holding[0], holding)


def _fill_slots(project: Path, cycle: dict, scope: list, slots: int, dag: dict,
                when_shelved: str) -> dict | None:
    """Pin the cells this line has room for -- or `None` when the ranking has nothing to add.

    The one reading behind the fill: the ready set in the graph's order, **this line's own subgraph
    only** (the ranking is computed over the whole graph, the scope deletes rows), this line's own
    hand and every other line's hand taken out, cut to the free slots. The dispatch gate is asked
    exactly where a first pick asks it, because this IS a pick, made on a line that already holds
    cells.

    A stop gate the line already reached stands here too (`line_stop_gate`, and the schedule block
    beside it): a count or a human gate, a pause bit or the derived archive -- any of them stops
    the fill even while slots are free -- the slots stay empty until what stands behind it is
    answered, and `None` lets the caller fall through to the plain wait for the sessions in hand.
    """
    nodes = dag.get('nodes') or {}
    if (line_stop_gate(cycle, nodes, when_shelved) is not None
            or cycle_schedule_block(cycle, nodes) is not None):
        return None
    ready = ranked_ready_nodes(project, limit=slots, exclude_many=_holding_ids(cycle),
                               scope=scope, dag=dag)
    if not ready:
        return None
    gated = _plugin_gate(project, cycle, [n['id'] for n in ready], dag)
    if gated is not None:
        return gated
    return _open(project, cycle, ready)


def _no_line(state: dict) -> dict:
    """The sentence for when no line is the default: none at all, or lines but no default line.

    The two cases must read differently. A line that holds no node is not "gone" -- it is standing
    at its stop gate, or waiting for the graph to grow -- and naming it (`--cycle`) is what makes
    the plan say which of the two; a bare "no cycle" would send the reader off to start a new one.
    The explicit pointer is what makes a line the default even with an empty hand, so a pointed
    line never lands here: an unnamed call reaches it, and its own gates say why it stands still.
    """
    cycles = state.get('cycles', [])
    running = [c['id'] for c in running_cycles(state)]
    if len(running) > 1:
        return _ask('several cycles are running: continue which one?', candidates=running)
    if not cycles:
        return {'action': 'no_cycle', 'cycle': None, 'commands': [],
                'note': 'no cycle yet. Creating one needs human intent (which nodes, '
                        'unattended or not); this planner will not invent it.',
                'known_cycles': []}
    names = [c['id'] for c in cycles]
    if len(names) == 1:
        only = names[0]
        return _ask(f'no cycle is running; {only!r} holds no node -- name it and the plan says '
                    f'why it is idle (a stop gate standing, or nothing ready in the subgraph)',
                    requested=only, candidates=names, known_cycles=names,
                    hint=f'sw advance --cycle {only}')
    return _ask(f'no cycle is running right now; these lines hold no node: {names}',
                candidates=names, known_cycles=names,
                hint='sw advance --cycle <cycle>')


def _held_elsewhere_reason(project: Path, holding: list) -> str:
    """The sentence for "ready in my subgraph, but another line has it in hand": which nodes, and
    which line holds each. Read to the user as it stands, so it names a holder per node."""
    holders = node_holders(project)
    lines = [f'  - {n.get("title") or "(untitled)"} ({n["id"]}): cycle '
             f'{holders.get(n.get("id")) or "?"} is holding it' for n in holding]
    return ('These nodes of this line\'s subgraph are ready, but another cycle already occupies '
            'them, so this line cannot pick them:\n' + '\n'.join(lines)
            + '\nTo get them, wait for that line to run them out (another line being '
              'busy is not a fault of this line).')


def _pick_next(project: Path, cycle: dict, scope: list, nodes: dict, dag: dict,
               when_shelved: str) -> dict:
    """The line has no node in hand: name the next one(s), or stop for a reason a human can act on.

    The reading answers only within the line's own subgraph: the pause bit and the derived archive
    stop first with their own sentence, then the human gate, then whatever is ready inside the
    subgraph -- and when nothing is, the two honest reasons left, each in its own words: another
    line holds the ready ones, or the unfinished ones still wait on their dependencies. Several
    ready rows are not a question: the ranking decides unattended at every close, and the line
    fills the slots its width allows -- one pin per slot, in ranking order.

    The scope drops rows, never ranks them: the ranking is computed over the whole graph either
    way, so a line's first pick and a close's refill order from the same source.
    """
    # The pause bit and the derived archive stop first, each with its own sentence and the way
    # back spelled in it; the human gate beside them is `plan`'s own check, repeated here because
    # this reading is the one every caller of an empty hand lands on.
    blocked = cycle_schedule_block(cycle, nodes)
    if blocked is not None:
        return _stop_action(project, cycle, blocked, [], dag=dag)
    gate = line_stop_gate(cycle, nodes, when_shelved)
    if gate is not None:
        return _stop_action(project, cycle, gate['reason'], [], node_id=gate['node_id'], dag=dag)
    if not scope:
        # An empty subgraph says so itself: "the DAG has no ready node left" would blame the graph
        # for what is the line's own empty coloring -- the honest reason names the way back.
        return _stop_action(project, cycle, cycle_empty_subgraph_reason(cycle), [], dag=dag)
    parallel = cycle_parallel(project, cycle)
    ready = ranked_ready_nodes(project, limit=parallel, scope=scope, dag=dag)
    if ready:
        # A gate sits at the dispatch, and pinning is the first half of one: asked before the pins so
        # a refused dispatch leaves nothing pinned behind it.
        gated = _plugin_gate(project, cycle, [n['id'] for n in ready], dag)
        if gated is not None:
            return gated
        return _open(project, cycle, ready)
    holding = holding_ready_nodes(project, scope=scope, dag=dag)
    if holding:
        return _stop_action(project, cycle, _held_elsewhere_reason(project, holding), [], dag=dag)
    unfinished = [x for x in cycle_unfinished(cycle, nodes) if x not in node_holders(project)]
    if unfinished:
        return _stop_action(
            project, cycle,
            f'this cycle\'s subgraph still has {len(unfinished)} unfinished node(s) waiting on '
            f'their dependencies: {", ".join(x[:8] for x in unfinished)}. Deliver the blockers '
            f'(on this line or another) and it picks again.', [], dag=dag)
    return _stop_action(project, cycle, 'the DAG has no ready node left', [], dag=dag)


def _open(project: Path, cycle: dict, nodes: list) -> dict:
    """Point the cycle at one or more nodes: the claim's own reading, ready to be applied.

    `hold` is the word that writes it, one call per node, and `apply` runs them. The dispatch that
    follows is a separate reading of the same state -- claiming and opening are two words.
    """
    nodes = list(nodes)
    head = nodes[0]
    titles = ', '.join(n.get('title') or n['id'] for n in nodes)
    return {'action': 'open_node', 'cycle': cycle['id'],
            'node_id': head['id'], 'node_title': head.get('title', ''),
            'nodes': [n['id'] for n in nodes],
            'note': f'cycle {cycle["id"]} holds {titles}',
            'commands': [seam.cmd('hold', n['id'], '--cycle', cycle['id']) for n in nodes]}


def _settle_plan(project: Path, cycle: dict, node_id: str, sig: dict,
                 preview: bool = False, when_shelved: str | None = None) -> dict:
    """Record one node's end: the step, the graph mark, the close-time seam. Nothing else.

    **A settle records; it does not advance.** It pins no node, lands no prompt, opens no session
    and moves no slot -- the next node is `advance`'s step (or a human's `hold`), and the session
    that runs it is `dispatch`'s. What it does own is the line's one stop DECISION: a `checkpoint`
    round ends at its close, a non-delivered node the `when_shelved` policy says stop ends it, and
    a graph with nothing ready ends it. The decision is spoken in `note` -- naming, at a gate, the
    one move that clears it -- and the stop itself is written nowhere: it is the gate the line now
    stands behind (`line_stop_gate`), a reading the next `advance` names again. The criterion is
    the node's own `mode` and `when_shelved` in force (read off the chain); there is no
    `--continue` / `--stop` for a
    caller to contradict it with (why the gate sits here, see `docs/conduct-state.md` "the two
    ways in").

    The outcome comes from the signal the worker already wrote ("completed" = it delivered,
    "failed"/"stopped" = it did not), so there is always an answer and nobody to ask. The verdict
    word goes onto the line's path, the graph row lands `completed` / `shelved`.

    The other nodes this line holds stay in hand -- each one is settled by its own worker's call,
    and a settle only ever moves its own node. The slot this close frees is filled by the next
    `advance` (`plan`'s free-slot reading), not here: what this pass reads the ready set for is the
    decision ("is there something to carry on to") and the close seam's target.

    This closing pass **reads the graph once** (the `dag` below) and hands it down as an argument:
    the stop rule (the node's own mode and `when_shelved` in force), the list the decision reads,
    the blocked reason, the plugins' insertion judgement and the attention list all read it that
    one time.
    """
    dag = load_dag(project)
    delivered = sig.get('status') == 'completed'
    # A non-delivered node is always shelved; whether the line goes on is decided separately by
    # `when_shelved` (resolved down the chain: cycle -> project -> global -> stop). The caller in
    # hand hands it down (`plan` reads the chain once); a direct close reads it here.
    policy_carries = ((when_shelved if when_shelved is not None
                       else cycle_when_shelved(project, cycle)) == 'continue')
    carry_on = delivered or policy_carries
    decision = 'continue' if carry_on else 'stop'
    others = [x for x in _holding_ids(cycle) if x != node_id]
    scope = cycle_nodes_of(cycle)
    # The width every branch below plans against: the chain's one reading (the line's own slot, then
    # the project layer, the machine layer, the factory 1) -- `cycle_policy` does not carry it.
    parallel = cycle_parallel(project, cycle)
    slots = max(parallel - len(others), 0)
    several = parallel > 1

    # The close commands have not run yet, so the DAG still has this node `todo`. Reading it as
    # completed is what un-blocks its dependents for this one question -- excluding it would only
    # hide the node, and the reading would then miss the work it just un-blocked.
    assumed = [node_id] if delivered else []

    # ── what the line would carry on to: read for the decision, never pinned here ──
    filled: list = []
    if carry_on and decision == 'continue' and slots:
        filled = ranked_ready_nodes(project, limit=slots, exclude=node_id,
                                    exclude_many=others, assume_completed=assumed,
                                    scope=scope, dag=dag)

    # ── the stop rule: where it sits is the parameter above ──────────────────
    stop_why = ''
    if carry_on and (not several or not filled):
        # A one-slot line's close is its whole round, so the gate is asked whatever the graph has
        # next. A line holding several asks only when nothing was filled: a slot that CAN be
        # refilled carries the line on regardless.
        must_stop, why = stop_criterion(node_row(dag, node_id))
        if must_stop:
            decision, stop_why = 'stop', why

    outcome = 'completed' if delivered else (sig.get('status') or 'failed')
    # The node this close shelves has to be named by this package itself: the DAG command has not
    # run yet, so on disk it is still todo.
    # (`outcome` is the note's verdict, `shelved` is a node status -- each has its own recipient, so
    # do not mix them.)
    shelved = [] if delivered else [node_id]

    # The settle's own commands, built once: every seam below rides on them (they go first, ahead of
    # any insertion's `add`, so the dedupe judgement reads the graph as the settle leaves it).
    settled_cmds = _close_commands(project, cycle, node_id, outcome)
    target = filled[0] if filled else None

    # ── the close-time seam: what the plugins want into the graph at this close ──
    # Asked on every settle round, like the settle's own gates: the settle that closes a node is the
    # only place a reading and the node this close would run next are both in hand. With nothing
    # configured no plugin offers anything and this whole pass costs one dict lookup. An inserted
    # node is wired in front of `filled[0]` -- the next node this line would pick -- so the ordinary
    # ranking takes it first; with nothing ready to fill there is no edge to re-hang, and the node
    # enters behind the one just closed. An insertion pins nothing and opens nothing, exactly like
    # the settle it rides on.
    offers = _plugin_insertions(project, cycle, node_id, sig, dag, target, preview=preview)
    if offers:
        inserted = _insertions_due(project, cycle, node_id, offers, target or {},
                                   close_commands=settled_cmds)
        if inserted is not None:
            titles = ', '.join(item.get('title') or '(untitled)'
                               for item in inserted.get('insertions') or [])
            where = (f'inserted in front of the next pick ({titles})' if target else
                     f'inserted behind the node just closed ({titles})')
            reason = (f'{node_id[:8]} settled; {len(inserted.get("insertions") or [])} node(s) '
                      f'{where} -- commit and push, then '
                      f'run `sw advance --cycle {cycle["id"]} --json`')
            return _settle_action(project, cycle, node_id, outcome, delivered,
                                  list(inserted.get('commands') or []),
                                  reason=reason, shelved=shelved, dag=dag, inserted=inserted)
        # `None` = every offer was skipped (a plugin whose text builder raises): this close goes on
        # below. One broken folder must not freeze the line at its close.

    # ── the drain seam: only a finished subgraph with an empty hand reaches it, and only when the
    # close seam inserted nothing -- ANY insertion ends the round here, and the drain is not asked.
    # The plugins are asked on the state the settle leaves: the line's hand without this node, the
    # graph with this node's verdict marked -- the same scene the gate reads.
    cycle_after = {**cycle, 'holding': list(others)}
    nodes_after = dict(dag.get('nodes') or {})
    row = dict(nodes_after.get(node_id) or {})
    if delivered:
        row['status'] = 'completed'
    nodes_after[node_id] = row
    if cycle_drain_ready(cycle_after, nodes_after):
        # The drain has no "next node" to splice in front of: its insertions hang behind every sink
        # of the subgraph instead, so a landed round is the delivered bundle's downstream -- the
        # line judged as one -- and the map draws it off the line's ends rather than adrift.
        sinks = cycle_sink_ids(cycle_after, nodes_after)
        drain_offers = _plugin_drain_insertions(project, cycle_after, nodes_after, node_id,
                                                preview=preview)
        if drain_offers:
            inserted = _insertions_due(project, cycle, None, drain_offers, {},
                                       close_commands=settled_cmds, sinks=sinks)
            if inserted is not None:
                titles = ', '.join(item.get('title') or '(untitled)'
                                   for item in inserted.get('insertions') or [])
                reason = (f'{node_id[:8]} settled and this line\'s subgraph is drained; '
                          f'{len(inserted.get("insertions") or [])} node(s) entered the graph at '
                          f'the drain ({titles}) -- commit and push, then '
                          f'run `sw advance --cycle {cycle["id"]} --json`')
                return _settle_action(project, cycle, node_id, outcome, delivered,
                                      list(inserted.get('commands') or []),
                                      reason=reason, shelved=shelved, dag=dag, inserted=inserted)
            # `None` = every drain offer was skipped: the drained line goes on as the ordinary
            # settle below, and reads as archived from here (the derived reading).

    if decision == 'stop' or not filled:
        # With other nodes still in flight this line is not done: those nodes are still held, so
        # the derived state stays `running` and the baton is on their own closes -- the note says
        # so, and no word on the line's own record marks any of it.
        cmds = settled_cmds
        open_notes = _holding_tail(others, True) if decision == 'stop' else ''
        if not delivered and not policy_carries:
            slipped = sig.get('summary') or '(no reason written)'
            reason = (f'this node did not deliver ({outcome}): {slipped}; to carry on: '
                      f'sw dag revive {node_id}, then sw advance --cycle {cycle["id"]} --json')
        elif stop_why:
            reason = stop_why
            # The stop rule left the line behind a gate; hand over the one move that clears it, so
            # "carry on" is a command and not a guess.
            if mode_for(node_id, dag) == 'checkpoint':
                reason += (f'; to carry on: sw dag approve {node_id}, then '
                           f'sw advance --cycle {cycle["id"]} --json')
        elif not filled and carry_on:
            # Nothing is being filled: either this line still holds work (the baton is on those
            # closes), or the graph has nothing it can pick -- and then say which of the two.
            if others:
                reason = (f'{node_id[:8]} is settled; still holding '
                          f'{", ".join(x[:8] for x in others)}, their notes are collected as they '
                          f'arrive (sw settle <node id> --json) -- this line keeps running, and '
                          f'the next advance fills the freed slot.')
            else:
                # What a one-slot line's close counts as delivered is this node: the dependents it
                # just unblocked are the work the reader is looking for. A list close reads the
                # graph as it stands on disk. The two honest reasons keep their own words: a ready
                # row of this subgraph that another line occupies, or unfinished rows still
                # waiting on their dependencies. The close commands have not run yet: a delivered
                # node is read as done here, a not-delivered one is still unfinished, exactly as
                # it will stand after the mark lands -- the closing reading's one exception,
                # `cycle_unfinished`'s `exclude`.
                blocked_assumed = assumed if not several else ()
                holding = holding_ready_nodes(project, exclude=node_id, exclude_many=others,
                                              assume_completed=blocked_assumed, scope=scope,
                                              dag=dag)
                if holding:
                    reason = _held_elsewhere_reason(project, holding)
                else:
                    unfinished = cycle_unfinished(cycle, dag.get('nodes') or {},
                                                  exclude=node_id if delivered else None)
                    reason = ('this cycle\'s subgraph still has '
                              f'{len(unfinished)} unfinished node(s) waiting on their dependencies: '
                              f'{", ".join(x[:8] for x in unfinished)}.'
                              if unfinished else 'the graph has no ready node left')
        else:
            reason = f'stopping at the close: {stop_why or "the round is over"}'
        if open_notes:
            reason += open_notes
        return _settle_action(project, cycle, node_id, outcome, delivered, cmds,
                              reason=reason, shelved=shelved, dag=dag)

    following = filled[0].get('title') or filled[0]['id']
    reason = (f'{node_id[:8]} settled; {following} ({filled[0]["id"]}) is what this line would run '
              f'next -- commit and push, then run `sw advance --cycle {cycle["id"]} --json`')
    return _settle_action(project, cycle, node_id, outcome, delivered, settled_cmds,
                          reason=reason, shelved=shelved, dag=dag)


def _settle_action(project: Path, cycle: dict, node_id: str, outcome: str, delivered: bool,
                   cmds: list, *, reason: str, shelved=(), dag: dict | None = None,
                   inserted: dict | None = None) -> dict:
    """One node's settle as the caller reads it: what was recorded, and why the line stands still.

    The shape is deliberately neither a dispatch nor a stop package: a settle records one node's end
    and moves nothing else. Whether the line carries on is a reading (`line_stop_gate`), not a field
    here -- `note` says what this close decided and, at a gate, names the one move that clears it.
    `inserted` is the insertion action the close seam built (a plugin's offer); its graph
    edits ride ahead of this close's own commands, and its minted uuid is filled by the writer.
    """
    title = (node_row(dag or {}, node_id) or {}).get('title', '')
    action = {
        'action': 'settle', 'cycle': cycle['id'], 'node_id': node_id, 'node_title': title,
        'result': outcome, 'delivered': delivered,
        'graph': 'completed' if delivered else 'shelved',
        'note': reason,
        'attention': attention_items(project, cycle, shelved, dag=dag),
        'commands': cmds,
    }
    if inserted is not None:
        # The insertion action's reader-facing cells, mirrored onto the settle it rides on: the
        # renderer prints the first insertion from these top-level keys and the rest from
        # `insertions[1:]`, so a `why` / `before_node` left behind would be a line nobody prints.
        for key in ('insertions', 'steps', 'spec', 'add_command', 'why', 'before_node',
                    'before_title'):
            if key in inserted:
                action[key] = inserted[key]
        # The insertion's own `node_id` is the NEW_NODE placeholder until `apply` mints it; the
        # settled node keeps its own id on this action, so the two never collide.
        action['inserted_node'] = inserted.get('node_id')
    return action


def _plugin_drain_insertions(project: Path, cycle: dict, nodes: dict, node_id: str | None = None,
                             preview: bool = False) -> list:
    """The insertions the plugins want at the DRAIN: the line's subgraph finished, nothing held.

    The second timing an insertion may occupy (`plugin_registry.CELLS` has three cells; a plugin
    declares exactly one). The settle that reaches this seam has just closed `node_id`, and that
    step is in its hand: no node was picked, and the closed node's own step has not landed on the
    record's `path` yet (the close's commands run in apply), so the just-ended node is named
    HERE rather than read off the path -- which is what lets a drain plugin tell "the line just
    ended on my own node" (a passed review round) from any other finish. That is also why
    `sig` is left out: a plugin that ran at a close and one that runs at a drain are different
    folders with different declarations, and this one has no ticket to be handed.

    `preview` rides down to the plugins' context: the rehearsal (`sw settle --dry-run`,
    `sw plan --after`) asks the preview faces, and the plugins it hands the bit to hang their own
    writes off the real timing.
    """
    ctx = plugin_host.Context(project, cycle=cycle, node_id=node_id, dag={'nodes': nodes},
                              preview=preview)
    return plugin_host.insertions('cycle_drain', ctx)


def _plugin_insertions(project: Path, cycle: dict, node_id: str, sig: dict | None, dag: dict,
                       target: dict | None = None, preview: bool = False) -> list:
    """The insertions the plugins want at this close, in registry order (empty is the common case).

    The whole judgement is `plugin_host.insertions`: this only states WHICH state a plugin is
    handed -- the line, the node being closed, that node's ticket, the graph read at the close entry
    and the node the close had picked. A line with nothing configured gets an empty list here, and
    that is what keeps the close byte-for-byte what it was before plugins existed.

    The `dag` handed down is the one read at the close entry: a plugin asking "does this metric
    already have a node open" reads that copy, not the disk again. `preview` marks the rehearsal:
    the plugins are asked through their preview faces, with the bit on their context.
    """
    ctx = plugin_host.Context(project, cycle=cycle, node_id=node_id, sig=sig, dag=dag,
                              target=target, preview=preview)
    return plugin_host.insertions('close', ctx)


def _gate_reasons(project: Path, cycle: dict, node_ids, dag: dict | None = None) -> list:
    """The dispatch gate's answers: one sentence per plugin that says not now; empty is a go.

    The one place the gate is asked, whichever path is asking -- the pick before its pins, the close
    before the fill it hands over, and the dispatch the writer builds from either. The context
    carries the node that would be dispatched, which is what a gate judging "may this node's session
    open now?" reads.
    """
    ctx = plugin_host.Context(project, cycle=cycle, dag=dag,
                               node_id=(list(node_ids) or [None])[0])
    return plugin_host.gates('dispatch', ctx)


def _gate_says(reasons) -> str:
    """A refused dispatch's opening sentence: the gate's own words, verbatim, one per plugin."""
    return 'a plugin gate blocked this dispatch: ' + '; '.join(reasons)


def _plugin_gate(project: Path, cycle: dict, node_ids, dag: dict | None = None) -> dict | None:
    """The stop answer when a plugin gate refuses this dispatch, or `None` for a green light.

    A gate sits at the dispatch -- the one moment "does anybody mind another session opening now?"
    can be answered -- and **it is asked before anything is pinned or written, on every path**: the
    pick asks it before its pins (`_pick_next`), the free-slot fill asks it before its own pins
    (`_fill_slots`), and the dispatch the writer builds from either comes after. A refused dispatch
    therefore leaves no node held, no prompt file and no session.

    **A refused dispatch does not park the line.** The contract's own example is a gate about time,
    and the pipeline is not a resident process: whatever wakes it only knows how to run one more
    step. Taking the line out of service would make that step answer "line not in service", which
    kills the gate's whole purpose -- so this answer carries no commands and says the line stays in
    service; the next step simply asks the gate again. The words name the gate(s) that refused, so a
    human can act on the reason rather than on the tool.
    """
    reasons = _gate_reasons(project, cycle, node_ids, dag)
    if not reasons:
        return None
    answer = _stop_action(
        project, cycle,
        _gate_says(reasons) +
        '. No session was opened, no prompt was written and nothing was pinned; the line stays in '
        'service, and the next step will ask the gate again.',
        [], dag=dag, stop_line=False)
    # Which stop this is: a gate's refusal reads like a plan that stopped, and the writer must not
    # park the line on it (the line is deliberately left in service so the next step asks again).
    answer['gate'] = True
    return answer
