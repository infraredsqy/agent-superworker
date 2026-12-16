"""The DAG ready set, the line's own subgraph, and the pick.

What a cycle may pick next: the ranked ready set, who another cycle is holding, what stays outside
the line's own subgraph, and the reason nothing can be picked.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import seam
from .store import _holding_ids, _ledger, load_dag, load_state, normalize_mode


# ── DAG ──────────────────────────────────────────────────────────────────────

def dag_ready_nodes(project: Path, assume_completed=(), dag: dict | None = None) -> list:
    """Ready = a `todo` node whose every dependency is completed (or absent).

    The dependency rule is mirrored from `tools/dag/graph.py`'s `_is_ready` on purpose: two tools
    answering "is this node ready" differently means a node can be runnable in one and stuck in the
    other -- which is how a hand-built or partial graph ends up with work the DAG calls ready and the
    pipeline refuses to start. A dangling dependency id is `dag-manage validate`'s job to catch.

    `shelved` is out of play and never ready, and neither is anything downstream of it: a node that
    came back not delivered parks its whole subtree until a human revives it. `completed` is done.
    Both are the account's own words here -- `load_dag` hands them over exactly as they are written.

    `assume_completed` names nodes to read as completed for this one call: the close question
    is "the node just worked on is done -- is there anything left?", and the close command is what
    writes that status.

    `dag` is the already-read graph when the caller has one: the close reads the graph once and hands
    the same copy to everything it asks on that path.

    **Being outside a line's subgraph is not an unmet dependency**: the line's own scope
    (`ranked_ready_nodes`) only drops rows, and the DAG does not move for it.
    """
    nodes = (dag if dag is not None else load_dag(project)).get('nodes', {})
    assumed = {n for n in assume_completed if n}
    out = []
    for uid, n in nodes.items():
        if n.get('status') in ('completed', 'shelved') or uid in assumed:
            continue
        deps = n.get('dependencies', []) or []
        if all((nodes.get(d) or {}).get('status') == 'completed'
                or d in assumed or d not in nodes for d in deps):
            out.append({'id': uid, 'title': n.get('title', ''),
                        'mode': normalize_mode(n.get('mode'))})
    return out


# ── the line's own subgraph ──────────────────────────────────────────────────
# A cycle's `nodes` set is its **subgraph**: the work it owns, colored in explicitly (`cycle start
# --nodes`, `cycle add`, or the claim itself). One rule -- a node outside the set is never picked,
# whatever its readiness; coloring is the one path to scheduling, so an uncolored node waits for a
# line to take it in.
#
# The scope only lands on "pick the next node": a node already running runs to the end, and the
# DAG's dependencies are not changed by ownership -- an uncolored node can still wait for a colored
# one to finish before it is ready, and what should wait still waits. Scoping only affects "who is
# picked": no status moves, nothing is marked shelved, no dependency edge moves.

def _rank_ready_nodes(project: Path, exclude=None, exclude_many=(), assume_completed=(),
                      dag: dict | None = None) -> list:
    """The ready set in the DAG's own priority order, unfiltered and untruncated.

    **The ready set comes from `dag_ready_nodes`, and the ranking comes from `dag-manage`.**
    Splitting it this way is what keeps the round-end question honest:

    * `dag-manage list --ready` is a browsing view. It does not exclude COMPLETED nodes, and it
      cannot be told "read this one node as finished" -- which is precisely what the close needs,
      because it asks "is anything left?" *before* the close commands have written the round node's
      status. Excluding the node hides it; assuming it completed un-blocks its dependents. Those
      are different questions and only the second one is the right one.
    * The ranking is a single implementation detail this module must NOT duplicate, so the ready
      set is filtered out of the tool's full (already sorted) listing.
    * The line's own subgraph is applied to this list by `ranked_ready_nodes`, i.e. AFTER the DAG
      has ranked the whole graph: scoping removes rows, it never re-ranks them -- "the subgraph's
      top row" and "the whole graph's top row" stay one and the same ordering.

    `exclude` / `exclude_many` drop ids outright (the nodes a line holds, the node being closed).
    """
    ready = dag_ready_nodes(project, assume_completed=assume_completed, dag=dag)
    drop = set(exclude_many or ())
    if exclude:
        drop.add(exclude)
    if drop:
        ready = [n for n in ready if n.get('id') not in drop]
    if not ready:
        return []
    try:
        # This call goes through the seam (`seam.capture`): **a child process has this one road**, and
        # patching the entry's `_capture` / `_run` as documented stops it. It sits after the ready
        # set: first work it out, then ask for the ranking. The listing opens on the unfinished
        # graph, and every node the ready set can hold is in it, so no row the pick ranks is missing.
        # `--verbose` is the structured face of the word (the whole row per node) -- the thin
        # lines are the face a person looks at, and this caller parses ids.
        out = seam.capture(seam.dag('list', '-n', '0', '--verbose'), project)
    except RuntimeError:
        # The ranking is a bonus: when dag-manage cannot answer (timeout, non-zero exit, will not
        # start), the ready set is handed over in the DAG record's own order -- "no ranking read"
        # must not stall the pick.
        return ready
    order = {}
    if out:
        try:
            rows = json.loads(out)
            if isinstance(rows, list):
                order = {r.get('id'): i for i, r in enumerate(rows) if r.get('id')}
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
    # How child output is decoded is the seam's own convention (always errors='replace'): this
    # machine's console code page is GBK, and PYTHONIOENCODING is not necessarily set. Rather a
    # replacement character in a node title (ids are ASCII, so the pick is unaffected) than a
    # decoding error capsizing the whole pipeline.
    ready.sort(key=lambda n: order.get(n.get('id'), len(order) + 1))
    return ready


def node_holders(project: Path) -> dict:
    """{node_id: cycle_id} -- the set of nodes each cycle holds right now.

    A node belongs to one cycle at a time: once a cycle takes hold of it, the other lines cannot
    pick it at this step. This holding table is the one reading shared by "pick the next node" and
    "who can pick whom" -- both halves of the pick (this line's ready set, the ready set another
    line is holding) have to be deducted against the same table, or one node is counted as pickable
    on one side and as not-its-turn on the other, two sentences contradicting each other.

    Only what is still held counts: the moment a node closes out, the cycle puts it down (the DAG's
    own status takes it out of the ready set). The line's derived state is not part of the
    judgement -- a line paused mid-round still occupies the node it did not finish, until somebody
    closes it out.
    """
    state = load_state(project)
    holders = {}
    for c in state.get('cycles', []):
        for node in _holding_ids(c):
            holders.setdefault(node, c.get('id'))
    return holders


def _free_ready(project: Path, ranked: list, mine=None) -> list:
    """The ready set, minus the nodes another cycle holds right now.

    `mine` is the node(s) in the caller's hand: it belongs to the caller, and must not be deducted
    as "held by somebody else" -- it is not held by anybody else.
    """
    holders = node_holders(project)
    keep = set(mine) if isinstance(mine, (list, tuple, set)) else ({mine} if mine else set())
    return [n for n in ranked if n.get('id') in keep or n.get('id') not in holders]


def ranked_ready_nodes(project: Path, limit: int | None = None, exclude=None, exclude_many=(),
                       assume_completed=(), scope=None, dag: dict | None = None) -> list:
    """The ready set a cycle may pick from, in the DAG's own priority order.

    `scope` is the line's own subgraph (its `nodes` set): rows outside it are dropped, and nothing
    else -- the ranking itself is `dag-manage`'s, computed over the whole graph, so the subgraph's
    top row follows the exact same ordering the full graph would. `None` hands over the whole
    ranking (a reader that asks "what is ready anywhere"); nodes another cycle is holding are not
    in the set at all: the DAG calls them ready (their dependencies are met) and they are not
    available.

    `limit` left out hands over the whole (scoped) ranking: how many slots a line takes at once is
    the caller's business (the width the chain answers for, and the slots `cycle start` pins
    itself). A reader that truncates with a number of its own answers both "is the node I named
    there" and "is there any work left" wrong.
    """
    ranked = _rank_ready_nodes(project, exclude=exclude, exclude_many=exclude_many,
                               assume_completed=assume_completed, dag=dag)
    ranked = _free_ready(project, ranked, [x for x in (exclude, *exclude_many) if x])
    if scope is not None:
        keep = set(scope)
        ranked = [n for n in ranked if n.get('id') in keep]
    return ranked if limit is None else ranked[:limit]


def holding_ready_nodes(project: Path, exclude=None, exclude_many=(), assume_completed=(),
                        scope=None, dag: dict | None = None) -> list:
    """Ready nodes another cycle is holding right now: work this cycle cannot pick.

    A line holds them, an unmet dependency never blocked them -- the two read differently to a
    human, and the planner's stop reasons spell that difference. `scope` names this line's own
    subgraph: only the held rows INSIDE it are this line's stolen work; a held row outside the
    subgraph was never this line's to run.
    """
    holders = node_holders(project)
    drop = set(exclude_many or ())
    if exclude:
        drop.add(exclude)
    ranked = _rank_ready_nodes(project, exclude=exclude, exclude_many=exclude_many,
                               assume_completed=assume_completed, dag=dag)
    keep = set(scope) if scope is not None else None
    return [n for n in ranked if n.get('id') not in drop and n.get('id') in holders
            and (keep is None or n.get('id') in keep)]


def pick_node(project: Path, override: str | None = None, exclude=None, exclude_many=(),
              assume_completed=(), scope=None, dag: dict | None = None) -> dict | None:
    """The next node: an explicit instruction wins, otherwise the top of the ready ranking.

    `override` is the owner naming a node by hand, so the subgraph has no say over it: a node that
    is ready is picked whether or not the line colors it in, and the caller says out loud that it
    came from outside the scope (the alternative -- letting the scope silently swallow a node
    somebody typed out in full -- hides the one decision a human just made). What still refuses is
    a name that is not ready at all, which is the meaning this flag already had.
    """
    ranked = ranked_ready_nodes(project, exclude=exclude, exclude_many=exclude_many,
                                assume_completed=assume_completed, scope=scope, dag=dag)
    if override:
        for n in ranked:
            # Exact match only: a prefix (`--node ab` hitting `abc...`) would aim a round at a
            # node nobody named -- and node ids are uuids, so full ids are always at hand.
            if n['id'] == override:
                return n
        if scope is not None:
            # Named and ready, but outside the line's subgraph: look again in the unscoped ranking
            # rather than reading "no such ready node".
            for n in ranked_ready_nodes(project, exclude=exclude, exclude_many=exclude_many,
                                        assume_completed=assume_completed, dag=dag):
                if n['id'] == override:
                    return n
        # Named but not ready/present: refuse rather than silently substituting another node.
        return None
    return ranked[0] if ranked else None


def node_spec_path(project: Path, node_id: str) -> str:
    """`<project>/.superworker/nodes/<id>/spec.md`, written the way a human reads it (forward slashes).

    This is the one place this path is worked out: the generated spec reports it at the end,
    `insertion.write_spec` writes to it, and the inserted node's directory is made next to it.
    `.superworker` and the `nodes/` under it are settled by `shared/ledger.py`.
    """
    return (_ledger().nodes_dir_for(project) / node_id / 'spec.md').as_posix()


def mode_for(node_id: str | None, dag: dict) -> str:
    """The node's own mode, and `auto` when the record leaves the key out.

    Nothing overrides it: the node's mode decides on its own whether the line keeps going after it
    (see `planner.stop_criterion`), and the line's `when_shelved` then says whether a round that did
    not deliver stops the line. The fallback goes through `normalize_mode`; it reads the graph that
    was handed in, so the caller does not read the disk again for this one value.
    """
    node = ((dag.get('nodes') or {}).get(node_id) or {}) if node_id else {}
    return normalize_mode(node.get('mode'))


def node_row(dag: dict, node_id: str) -> dict:
    """That row in the graph, with the id handed in -- the id is the record's key and is not in the
    row.

    This is the one place a node record's shape is taken: the stop criterion reads this very copy,
    and the entries of the dispatch road grow out of it too. When the graph has no
    such row, it hands over an empty row carrying only the id (callers read with `.get()`, and
    anything missing reads as the default).
    """
    row = dict((dag.get('nodes') or {}).get(node_id) or {})
    row['id'] = node_id
    return row
