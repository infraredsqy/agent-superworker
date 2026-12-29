"""The pipeline's front door: `plan`, `hold`, `settle`, `advance`, and `dispatch`.

One verb per operation, and each owns exactly its own step:

  * `cmd_plan`    -- read-only: what the next step is (and, with `--after <node>`, the closing
                     rehearsal of one node's settle). Writes nothing at all.
  * `cmd_hold`    -- claim the nodes this line will run: the one way work is taken.
  * `cmd_settle`  -- record one node's end: the step into the path, the claim laid down, the graph
                     mark, the close-time plugin seam. Pins nothing, opens nothing.
  * `cmd_advance` -- claim the free slots, land each cell's material, open one session per cell.
  * `cmd_dispatch`-- the session half on its own: open the sessions of the cells a line holds.

The decision logic itself lives in `conduct_pipeline.py`, loaded via `_load_pipeline()`. `dispatch`
lives next to `advance` on purpose: it is the same spawn call, under the same drill switch
(`DSH_CONDUCT_SPAWN_DRY_RUN`), against the same prompt path -- and a second file would be a second
place for that convention to drift.
"""

import json
import sys
from pathlib import Path

from .store import (_closed_steps_of_node, _cycles_holding_node, _holding_ids, _read_state,
                    _resolve_project_root)
from .cycles import claim_nodes as _claim
from .fork import gate_close_on_fork
from .pipeline_loader import _load_pipeline


# ── a node's own line ────────────────────────────────────────────────────────

def resolve_cycle_for_node(cycles: list, node: str) -> dict | None:
    """Which cycle is the one holding `node`? -- None if it is not decidable.

    The closing call names only the node: a worker should not have to learn cycle bookkeeping. The
    node names its own cycle, and this is where that is read.
    """
    holders = _cycles_holding_node(cycles, node)
    return holders[0] if len(holders) == 1 else None


def describe_holders(cycles: list, node: str) -> str:
    """A human sentence for why `--cycle` could not be resolved from the node."""
    holders = _cycles_holding_node(cycles, node)
    if len(holders) > 1:
        return (f'{node} is the node of several cycles '
                f'({", ".join(c["id"] for c in holders)}); name it with --cycle.')
    closed = _closed_steps_of_node(cycles, node)
    if closed:
        return (f'{node} is already closed on {closed}; there is nothing left to settle. '
                f'Reopen it, or start a new cycle.')
    heads = ', '.join(f'{c["id"]}:{", ".join(_holding_ids(c)) or "(none)"}' for c in cycles)
    return (f'{node} does not name a node any cycle is holding. '
            f'Every cycle holds {heads or "none"}.')


def _project(named_project) -> Path:
    """The project root a call means: `--project`, or cwd -- and never inside a linked worktree.

    cwd inside a linked worktree goes back to the main tree: in parallel mode the closing calls run
    from the worktree's cwd, while the record, the pick and the prompt all land in the main tree's
    records and scratch -- the worktree is only the code checkout.
    """
    return (Path(named_project).expanduser().resolve() if named_project
            else _resolve_project_root(Path.cwd()))


def _several(project: Path, pipeline) -> bool:
    """Whether a bare call is ambiguous: no default line, with more than one line running (holding
    nodes).

    The default line is the explicit pointer (`cycle start` wrote it) first, the single line
    holding nodes underneath it -- so a pointed line answers even with an empty hand, and only the
    pointerless several-holding case cannot pick one. Prints the refusal (the candidates, and the
    flag that names one) and answers True, so a caller stops there instead of guessing.
    """
    state = pipeline.load_state(project)
    if pipeline.find_cycle(state, None) is not None:
        return False
    running = [c['id'] for c in pipeline.running_cycles(state)]
    if len(running) > 1:
        print('Error: several cycles are running (' + ', '.join(running)
              + ') and no default line is written; a bare call cannot pick one. '
                'Name the line: --cycle <id>', file=sys.stderr)
        return True
    return False


# ── plan ─────────────────────────────────────────────────────────────────────

def cmd_plan(args) -> None:
    """Print the single next action (and, with `--after`, one node's closing rehearsal).

    Read-only by construction: `pipeline.plan` writes nothing, and the renderer strips the
    mechanical steps of a preview before the answer goes out.
    """
    pipeline = _load_pipeline()
    project = _project(args.project)
    if args.cycle is None and args.after is None and _several(project, pipeline):
        sys.exit(2)
    try:
        action = pipeline.plan(project, args.cycle, after=args.after)
    except (RuntimeError, ValueError) as e:
        print(f'Error: {e}', file=sys.stderr)
        sys.exit(2)
    print(pipeline.render_action(action, args.json, preview=True))


# ── hold ─────────────────────────────────────────────────────────────────────

def cmd_hold(args) -> None:
    """Claim one or more nodes for a line: `hold <node…> [--cycle]`.

    Claiming is the one way work is taken. Several ids in one line are one write, all or none (see
    `cycles.claim_nodes`): every id is judged first, and the batch lands under one lock.
    """
    pipeline = _load_pipeline()
    project = _project(args.project)
    if args.cycle is None and _several(project, pipeline):
        sys.exit(2)
    nodes = [n for n in args.node if n]
    if not nodes:
        print('Error: `hold` needs at least one node id.', file=sys.stderr)
        sys.exit(2)
    state = pipeline.load_state(project)
    cycle_id = args.cycle
    if cycle_id is None:
        # A bare claim takes the default line: the explicit pointer (`cycle start` wrote it) first,
        # the single line holding nodes underneath it -- a pointed line answers even with an empty
        # hand, because the pointer is what makes the default explicit.
        line = pipeline.find_cycle(state, None)
        if line is None:
            print('Error: `hold` needs a line to claim into, and none is the default here '
                  '(no line holds a node and no pointer is written). Name the line: '
                  '--cycle <id>. Nothing was claimed.', file=sys.stderr)
            sys.exit(2)
        cycle_id = line['id']
    elif pipeline.find_cycle(state, cycle_id) is None:
        print(f'Error: no cycle named {cycle_id!r}; nothing was claimed.', file=sys.stderr)
        sys.exit(2)
    try:
        _claim(cycle_id, nodes)
    except (RuntimeError, ValueError) as e:
        print(f'Error: {e}', file=sys.stderr)
        sys.exit(2)


# ── settle ───────────────────────────────────────────────────────────────────

def cmd_settle(args) -> None:
    """Record one node's end -- and nothing else.

    The gates first, each with its own sentence and no writes: the node names its line (or `--cycle`
    says which), the line holds it, and its ticket is on disk with a verdict. Then the plan's closing
    reading is written down: the step into `path`, the claim laid down, the graph mark, and the
    close-time plugin seam.

    `--dry-run` is the same reading with the effect shaped away: it reports the step, the graph mark
    and what the seam would insert, and writes not one byte.
    """
    pipeline = _load_pipeline()
    project = _project(args.project)
    state = pipeline.load_state(project)
    # The caller's spelling becomes the hand's own id before any gate reads it (the one
    # unique-prefix reading, `resolve_node_key`, over the ids the settle gates judge -- the nodes
    # the lines hold, a set the state already answers with no second read). An eight-character
    # citation lands below as the full id; a spelling that names nothing falls through as it came
    # -- the refusals below still name the caller's word -- and a prefix matching several nodes is
    # refused, never guessed.
    held = [nid for cycle in state.get('cycles', []) for nid in _holding_ids(cycle)]
    try:
        node_id = pipeline.resolve_node_key(args.node, held)
    except ValueError as e:
        print(f'Error: {e}', file=sys.stderr)
        sys.exit(2)
    if node_id is None:
        node_id = args.node
    cycles = state.get('cycles', [])
    if args.cycle:
        cycle = pipeline.find_cycle(state, args.cycle)
        if cycle is None:
            print(f'Error: no cycle named {args.cycle!r}; nothing was settled.', file=sys.stderr)
            sys.exit(2)
        cycle_id = args.cycle
    else:
        cycle = resolve_cycle_for_node(cycles, node_id)
        if cycle is None:
            print(f'Error: {describe_holders(cycles, node_id)} Nothing was settled.',
                  file=sys.stderr)
            sys.exit(2)
        cycle_id = cycle['id']
    if node_id not in _holding_ids(cycle):
        print(f'Error: {node_id} does not name a node this cycle is holding '
              f'({"+".join(x[:8] for x in _holding_ids(cycle)) or "none"} of cycle '
              f'{cycle["id"]}). Nothing was settled. '
              f'Name the node whose work you are closing.', file=sys.stderr)
        sys.exit(2)
    try:
        # The parallel mode's backstop: a node that still carries a worktree may only be settled once
        # the merge-back is finished (worktree and exit branch both gone). A node with no worktree
        # passes straight through -- git is not even asked.
        gate_close_on_fork(project, node_id)
        if args.dry_run:
            # The rehearsal is the plan's closing reading, printed as printed: the same action the
            # writing word would carry out, with the effect shaped away -- and the close seam's
            # plugins asked through their preview faces, so a plugin that writes hangs that write
            # off the real timing.
            print(pipeline.render_action(pipeline.plan(project, cycle_id, after=node_id,
                                                       preview=True),
                                         args.json, preview=True))
            return
        # The writing word: `pipeline.settle` plans that same reading and applies it. A `wait` /
        # `ask_user` answer (no ticket yet, or the line does not hold this node) carries no commands,
        # and `settle` hands it back as it stands -- nothing is written.
        action = pipeline.settle(project, cycle_id, node_id)
    except (RuntimeError, ValueError) as e:
        print(f'Error: {e}', file=sys.stderr)
        sys.exit(2)
    print(pipeline.render_action(action, args.json))


# ── advance ──────────────────────────────────────────────────────────────────

def cmd_advance(args) -> None:
    """Claim, land the material, open the sessions -- the composed word, in that order.

    It settles nothing (that is `settle`), and it writes no status on a node or on the line: a stop
    is a reading (`line_stop_gate`), and the plan's answer names the gate and the one move that
    clears it. With no opener behind it, the session half answers `spawn_error` and claims nothing.

    The session half's own shape: one cell the opener refuses is that cell's answer, printed as
    its own `FAILED:` line (`failures` on the receipt), and its ready siblings still open. When
    nothing at all opened and there are failures, the word ran and failed -- the exit is 1, the
    "ran but failed" tier, not the 2 a call that cannot be taken answers.
    """
    pipeline = _load_pipeline()
    project = _project(args.project)
    if args.cycle is None and _several(project, pipeline):
        sys.exit(2)
    try:
        receipt = pipeline.advance(project, args.cycle, spawner=args.spawner)
    except (RuntimeError, ValueError) as e:
        print(f'Error: {e}', file=sys.stderr)
        sys.exit(2)
    print(pipeline.render_advance(receipt, args.json))
    if receipt.get('failures') and not receipt['spawned']:
        sys.exit(1)


# ── dispatch ─────────────────────────────────────────────────────────────────

#: The rehearsal's refusal when a plugin gate would refuse the real dispatch: one sentence on
#: stderr, beside the per-reason lines on stdout. The exit code is the refused dispatch's own (2).
DRY_RUN_BLOCKED = ('dispatch would be blocked by plugin gate(s); nothing was opened, '
                   'nothing was written')


def cmd_dispatch(args) -> None:
    """Open the sessions of the cells this line holds, and nothing else.

    `args` is the parsed `dispatch` line (state-manage's namespace), read here field by field.

    The prompt this verb starts is landed by whichever step PREPARES the cell -- usually `advance`,
    whose `apply` writes each cell's prompt to `.superworker/meta/launch/<cycle>/<node_id>/prompt.txt`.
    The worker that settled its node still has to commit and push its own work, and the next session
    boots in the SAME worktree and pulls on its first line, so starting it before the push would
    hand it a half-finished tree. The two halves are therefore two words:

        sw settle <node> --json          record this node's end
        git commit … && git push         the worker's own work
        sw advance --cycle <cycle>       claim, material, session -- or `dispatch <cycle>`

    It only ever READS the ledger and starts the sessions: no `status`, no `path`, no `holding`, no
    writes anywhere except the spawner's own `.superworker/meta/` bookkeeping (the stale-marker
    cleanup, which lives in `dsh-spawn.ps1` and is untouched here) and the `started` stamp. A real
    spawn drops the delivered launch directory's prompt, exactly as `advance` does;
    `DSH_CONDUCT_SPAWN_DRY_RUN=1` reports the call without opening a session and keeps the prompt
    file, which is what a human retries by hand.

    The one question it asks of the tree before spawning is the dispatch gate (`pipeline.gates`): the
    plugins installed at that timing say whether a session may open now, and this verb is a dispatch
    -- skipping it here would leave `sw dispatch` as the way around a gate. A refused gate writes
    nothing, opens nothing and leaves the line's hand exactly as it is, like `advance`'s refusal.

    `--dry-run` is the rehearsal of that one question and nothing else: the same gate reads the same
    cells, then the answer names what would be opened -- and no session starts and no byte is
    written. It is a reading of THIS word (the plugin gate and the open list), deliberately distinct
    from the spawn drill (`DSH_CONDUCT_SPAWN_DRY_RUN`), which shapes the real call's session half.
    """
    pipeline = _load_pipeline()
    cycle_id, as_json, spawner, named_project = args.id, args.json, args.spawner, args.project
    root = _project(named_project)
    try:
        state = pipeline.load_state(root)
    except (RuntimeError, ValueError) as e:
        print(f'Error: {e}', file=sys.stderr)
        sys.exit(2)
    cycle = pipeline.find_cycle(state, cycle_id)
    if cycle is None:
        print(f'Error: no cycle named {cycle_id!r} in {pipeline.ledger_dir(root)}; nothing to '
              f'dispatch.', file=sys.stderr)
        sys.exit(2)
    holding = _holding_ids(cycle)
    if not holding:
        print(f'Error: cycle "{cycle_id}" is holding no node, so there is nothing to dispatch. '
              f'`sw advance --cycle {cycle_id} --json` claims the next one and lands its prompt.',
              file=sys.stderr)
        sys.exit(2)
    # The three disk facts every branch below reads (read-only): which cells' sessions are out
    # already (the `started` stamp), which have a prompt to start, and which wait for the step that
    # prepares them.
    started = [n for n in holding if pipeline.started_marker(root, cycle_id, n).is_file()]
    pending = [n for n in holding if n not in started]
    unprompted = [n for n in pending
                  if not pipeline.launch_prompt_path(root, cycle_id, n).is_file()]
    ready = [n for n in pending if n not in unprompted]
    titles = {uid: (pipeline.load_dag(root).get('nodes') or {}).get(uid, {}).get('title', '')
              for uid in pending}
    # The dispatch gate belongs HERE as much as on `advance`'s path: "may a session open now?" is
    # the dispatch moment's own question, and this verb is a dispatch. Asked before any spawn, so a
    # refused dispatch writes nothing, opens nothing and leaves the line's hand exactly as it is
    # (`advance` asks the same gate again on the next step). Read-only: one plugin folder scan,
    # no writes. The rehearsal asks the same question through the gates' preview faces (a gate with
    # no preview face is skipped for the rehearsal, with one WARNING) -- refusing is the thing being
    # rehearsed, and the real call re-asks the real door below.
    blocked = pipeline.gates(
        'dispatch', pipeline.Context(root, cycle=cycle,
                                     node_id=(pending or holding)[0],
                                     preview=bool(args.dry_run)))
    if args.dry_run:
        _dispatch_dry_run(pipeline, root, cycle_id, ready, pending, unprompted,
                          started, titles, blocked, as_json)
        return
    if blocked:
        print('Error: a plugin gate blocked this dispatch: ' + '; '.join(blocked), file=sys.stderr)
        sys.exit(2)
    try:
        receipt = pipeline.dispatch_cells(root, cycle_id, spawner=spawner)
    except (RuntimeError, ValueError) as e:
        # The same shape as `advance`: the spawner's failure is reported and its own marker (written
        # by dsh-spawn.ps1) is left exactly as it is. What did start stays started; the retry is
        # this same command, and the SPAWN.claim of every started node refuses a re-spawn.
        print(f'Error: {e}', file=sys.stderr)
        sys.exit(3)
    for failure in receipt.get('failures') or []:
        print(f'FAILED: {failure["node_id"][:8]} {failure["error"]}')
    if not receipt['spawned']:
        if receipt['unprompted']:
            print(f'Error: no prompt file for {", ".join(x[:8] for x in receipt["unprompted"])}. '
                  f'That file is landed by the step that prepares the cell: '
                  f'`sw advance --cycle {cycle_id} --json`.', file=sys.stderr)
        else:
            if receipt.get('failures'):
                print('Error: the opener refused every cell it was handed (its words are on '
                      'stdout); nothing was started. What it refused stays exactly as it is: the '
                      'retry is this same command.', file=sys.stderr)
                sys.exit(3)
            named = ', '.join(x[:8] for x in receipt['skipped']) or '(none)'
            print(f'Error: every node this cycle holds already had its session started ({named}), '
                  f'so there is nothing to dispatch: doing it again would boot a second session '
                  f'onto the same node. To reopen one, retry it the documented way: '
                  f'`sw cycle retry {cycle_id} <node> --drop`, then '
                  f'`sw hold <node> --cycle {cycle_id}`, then '
                  f'`sw advance --cycle {cycle_id} --json`.', file=sys.stderr)
        sys.exit(2)
    if as_json:
        payload = {'action': 'dispatch', 'cycle': cycle_id,
                   'nodes': [n for n in holding if n not in receipt['skipped']],
                   'spawned': receipt['spawned'],
                   'skipped': receipt['skipped']}
        if receipt.get('failures'):
            payload['failures'] = receipt['failures']
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print('\n'.join(receipt['spawned']))


def _dispatch_dry_run(pipeline, root, cycle_id: str, ready: list, pending: list,
                      unprompted: list, started: list, titles: dict, blocked: list,
                      as_json: bool) -> None:
    """The rehearsal's answer: what would open, what the gate says, and not one written byte.

    `ready` are the cells the real call would hand to the opener; `pending` adds the ones whose
    prompt has not landed yet (the real dispatch reports those as errors); `blocked` carries the
    gate's reason sentences, printed as they came. A refusal leaves with the refused dispatch's own
    exit code -- the rehearsal answers the question "would this open?", and the answer is no: the
    refused wave's cell lines print as ones that would not.
    """
    lines = ['dry run: nothing was opened, nothing was written']
    # The opening word is the wave's own boundary: the line names the cell this dispatch would
    # open with, and `blocked` says whether it would open at all -- the gate refuses the wave
    # as one, nothing opens, so every cell prints as one that would not and the reasons below
    # read as a refusal, not as a start.
    open_word = 'would NOT open' if blocked else 'would open'
    for node_id in ready + unprompted:
        lines.append(f'{open_word} {node_id[:8]}  "{titles.get(node_id, "")}"')
        if node_id in unprompted:
            lines.append(f'  prompt   {pipeline.launch_prompt_path(root, cycle_id, node_id)}  '
                         f'(not on disk yet: the step that prepares the cell lands it -- '
                         f'sw advance --cycle {cycle_id} --json)')
        else:
            lines.append(f'  prompt   {pipeline.launch_prompt_path(root, cycle_id, node_id)}  '
                         f'(already on disk)')
    for node_id in started:
        lines.append(f'skipped (already started): {node_id[:8]}')
    for reason in blocked:
        lines.append(f'  blocked  {reason}')
    if as_json:
        print(json.dumps({'action': 'dispatch', 'dry_run': True, 'cycle': cycle_id,
                          'nodes': pending, 'would_open': ready, 'skipped': started,
                          'unprompted': unprompted, 'blocked': blocked},
                         ensure_ascii=False, indent=2))
    else:
        print('\n'.join(lines))
    if blocked:
        print(f'Error: {DRY_RUN_BLOCKED}', file=sys.stderr)
        sys.exit(2)
