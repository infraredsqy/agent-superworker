"""The review plugin's own implementation: the judgement, plus the acceptance node's own body (the
round, the ceiling, the fork grounds, the body verbatim).

This file is loaded **by path**, on its own, from the folder it sits in (`plugin.json` beside it is
this plugin's declaration). It imports nothing from the pipeline package: everything it may touch
arrives in the `ctx` it is handed (`plugin_host.Context`) --

    ctx.knob(name)            the effective value of one knob down the whole chain
    ctx.nodes_inserted_by(id) the ids of the still-open (`todo`) nodes one identity inserted
    ctx.declaration(__file__) this folder's own declaration, parsed by the engine
    ctx.host_capability()     the host's fork statement and where it lives
    ctx.read_route_session(id) this line's route-session anchor, through the seam
    ctx.project               this project's root -- the record tree the two machine-local files
                              the fork grounds live in are read under it (a read, never a write)
    ctx.cycle / ctx.dag / ctx.spec_path / ctx.preview

The declaration this file works from is read through that one seam (`ctx.declaration`): the engine
owns "where a plugin's declaration is and what shape it must have", so this folder carries no reader
of its own -- the same cell the sibling plugin folders take their own declarations from.

**The timing is the drain.** The core asks `offer(ctx)` only when a line's subgraph is delivered,
nothing is held, and no close-time plugin inserted anything this round -- the moment the line would
otherwise read as archived. The judgement, in order:

1. the just-ended step: the node this settle closed (`ctx.node_id` -- the record's `path` step is
   laid down in apply, after this seam, so the closed node is named in the context rather than read
   off the path). When it is one of this plugin's own review nodes, the work was judged and passed --
   the drain without a new insert **is** the archive, and the round ends here in silence;
2. the ceiling (`max_review_rounds`, a count): `unlimited` states no ceiling at all, and a chain
   that states no count this declaration spells is no line at all, so the drain stays silent. A line
   that has already had its last allowed round archives the same way -- the cap round was the last,
   and it was asked to pass or to shelve;
3. the fork grounds: the acceptance rounds are dispatched **forked from a routing conversation** on
   the host that can do that (the capability file stating `fork: true`, and the line's route-session
   anchor `meta/routes/<line>.json` -- both machine-local, both written by that host half, both only
   ever read here; the anchor counts by its session cell and whatever the other implementation adds
   beside it is skipped). Without them there is no ground to insert on: the plugin **lets the line
   archive** and raises -- the raise is the one user-visible WARNING channel a plugin door has
   (`WARNING: plugin review failed: ...`), so the skip is never silent (the `review_auto` switch
   off turns it silent by the host's own gate);
4. otherwise one `mode: auto` review node is offered, deduped by this plugin's own name: while one
   review node is still open the subgraph cannot drain, so rounds run strictly one after another.

**Why the grounds are read and never written here**: this tree's sessions are opened by its own
spawner chain, which starts each one fresh from a prompt file -- there is no conversation fork on
this side, and no session identity the `sw` CLI could note against a line. The two files are the
alignment point with the other implementation of the same records: where that host has driven the
tree, its capability and its anchors are on disk in this shape, and this judgement reads them the
same way it always did. Where they are absent, the honest answer is the degradation path -- the line
archives, out loud -- never a round this tree cannot dispatch the way a review round must go.

`offer_preview` is the same function: the whole judgement reads, and never writes.
"""

from __future__ import annotations

# ── the object shape of one read entry ───────────────────────────────────────
# An entry that does not fit counts as an empty table (declaration problems are the doctor's to
# report, this file only has to not throw).


def _object_of(value) -> dict:
    return value if isinstance(value, dict) else {}


# ── the one guard this judgement takes on its own line id ────────────────────
# The route-session anchor of a line is one file inside the record tree, so the id the seam is asked
# about has to be one file name. This is not a spelling of any landing (`ctx.read_route_session`
# owns that): it is the plugin's own "does this id address anything at all".


def _safe_segment(value) -> str | None:
    """A line id is one file name inside the record tree; anything else addresses nothing."""
    if (isinstance(value, str) and value and value not in ('.', '..')
            and '/' not in value and '\\' not in value):
        return value
    return None


def fork_grounds(ctx, cycle_id: str) -> str | None:
    """The fork grounds of one line, or the reason there are none: the host must have stated it can
    fork (`fork: true`), and the line must carry a route-session anchor with a session id in it.
    The session is the one cell this judgement reads, a `host` cell beside it changes nothing.
    `None` when both hold; the reason sentence names the piece that is missing (and where it was
    looked for, as the doors hand both locations back)."""
    host = ctx.host_capability()
    if not host.get('fork'):
        return ('no host on this machine stated it can fork a review session from the routing '
                f'conversation ({host.get("path")} is absent or carries fork:false), so the review '
                'round has no ground to stand on')
    anchor = ctx.read_route_session(cycle_id)
    if anchor.get('session') is None:
        return (f'no route-session anchor is on record for this line ({anchor.get("path")}), so '
                'the first review round has no routing conversation to fork from')
    return None


# ── the judgement ────────────────────────────────────────────────────────────

def offer(ctx):
    """The insertion wanted right now, or `None`.

    `None` covers every way the plugin stays silent except the grounds: a line that never walked
    anything, a passed review round as the just-ended step (the drain without a new insert is the
    archive), a ceiling already spent or a count this declaration does not spell (no line, no
    judgement), and a review node still open on the graph. The grounds are the one silence
    that must not be quiet: they raise instead, into the plugin door's one user-visible WARNING.
    """
    decl = ctx.declaration(__file__)
    if decl is None:
        return None
    identity = decl.get('name') if isinstance(decl.get('name'), str) and decl.get('name') else 'review'
    cycle = ctx.cycle or {}

    # The just-ended step: the node this settle closed. A drain that closed nothing has nothing to
    # judge (and never happens on the real route; a rehearsal may ask this way).
    last_id = ctx.node_id if isinstance(ctx.node_id, str) else ''
    if not last_id:
        return None
    nodes = _object_of(ctx.dag).get('nodes') if ctx.dag else None
    last_node = _object_of((nodes or {}).get(last_id))
    if not last_node:
        return None

    # A passed review round ends the job -- the drain without a new insert is the archive.
    if last_node.get('inserted_by') == identity:
        return None

    # The rounds this line has already had: every review node colored into its subgraph, open ones
    # included (the open check below is the belt to the suspenders -- a drain cannot fire while one
    # is open).
    subgraph = cycle.get('nodes') if isinstance(cycle.get('nodes'), list) else []
    rounds = [node_id for node_id in subgraph
              if _object_of((nodes or {}).get(node_id)).get('inserted_by') == identity]
    if ctx.nodes_inserted_by(identity):
        return None

    # The ceiling (`max_review_rounds`, a count): `unlimited` = none; the declaration reads 1 and up.
    # A chain that states anything else -- the kind's 0 included, which this plugin no longer spells
    # -- is no line at all, and the answer is the unreadable answer: the drain stays silent, exactly
    # as the other inspections stay silent when their line is unstated. (At the chain itself a stored
    # 0 fails the knob gate on the read side exactly as a write of 0 is refused, so it counts as
    # never stated and the factory 1 is in force.) Past the ceiling the line archives -- the cap
    # round was the last.
    cap = ctx.knob('max_review_rounds')
    if cap != 'unlimited' and not (isinstance(cap, int) and not isinstance(cap, bool) and cap >= 1):
        return None
    ceiling = None if cap == 'unlimited' else cap
    if ceiling is not None and len(rounds) + 1 > ceiling:
        return None

    # The fork grounds: without them the line archives, and the skip says so out loud (the raise is
    # the plugin door's one user-visible WARNING channel).
    cycle_id = _safe_segment(cycle.get('id'))
    if cycle_id is None:
        return None
    grounds = fork_grounds(ctx, cycle_id)
    if grounds is not None:
        raise RuntimeError(
            f'{grounds}; the line archives without an acceptance-review round '
            '(the `review_auto` switch off turns this skip silent)')

    round_no = len(rounds) + 1
    at_cap = ceiling is not None and round_no >= ceiling
    # The previous round is the one whose completion moment is the latest (a round that never
    # completed sorts lowest, the subgraph's own order breaking ties): the node the generated spec
    # points at is the one whose report carries the newest conclusions, not merely the last one
    # inserted.
    previous, moment = None, ''
    for node_id in rounds:
        completed = _object_of((nodes or {}).get(node_id)).get('completed_at')
        key = completed if isinstance(completed, str) else ''
        if previous is None or key >= moment:
            previous, moment = node_id, key
    hit = {'round': round_no, 'at_cap': at_cap, 'capped': ceiling is not None,
           'previous': previous, 'cycle_id': cycle_id}
    hit['title'] = title(hit, cycle)
    # A CALLABLE, not the text: the node's uuid decides where its body lands, and the uuid only
    # exists once the node does.
    hit['spec_of'] = lambda node_id, _hit=hit: spec(_hit, ctx.spec_path(node_id))
    return {
        'title': hit['title'],
        'spec_of': hit['spec_of'],
        'why': (f'drained line {cycle_id}: acceptance review round {round_no}'
                + (' (the last allowed round)' if at_cap else '')),
        'note': (
            f'Acceptance review round {round_no} of cycle {cycle_id} '
            + ('(the last allowed round: it may add no node) ' if at_cap else '')
            + '— the line\'s delivered work is judged as a whole before it reads as archived.'
        ),
    }


#: The rehearsal face (`plugin_host.DOORS`): the whole judgement reads -- the records in the scene,
#: the knob chain, the two machine-local files -- so the same question answers the same way on a
#: rehearsal context. A rehearsal's `ctx.run` refuses -- this file never calls it.
offer_preview = offer


# ── the node's own body ──────────────────────────────────────────────────────

def title(hit: dict, cycle: dict) -> str:
    """The node's title: which round, of which line -- the trace a reader clicks back through."""
    name = cycle.get('title') if isinstance(cycle.get('title'), str) and cycle.get('title') \
        else hit['cycle_id']
    return f'Review round {hit["round"]}: {name}'


def spec(hit: dict, spec_path: str) -> str:
    """The generated spec: why this node exists, the scope of this one pass, which skill owns it,
    and how done is counted -- written by the tool, so the judgement stays mechanical and the node
    never hands it back to the session that runs it.

    The intent this round judges against is **in the records, not in any conversation**: each walked
    node's `intention.md` / `spec.md` and its report. The session itself opens the ordinary way; the
    spec only tells it which round it is walking, which round came before it, and what its verdict
    may do to the line.
    """
    previous = ('the routing intent the line was born with -- the walked nodes\' intention and spec '
                'records, and their reports'
                if hit['previous'] is None else
                f'the previous round\'s review (node {hit["previous"]}); its conclusions live in '
                'that node\'s own report.md -- read it first, and do not redo its comparisons from '
                'scratch')
    if hit['at_cap']:
        verdict = (
            'This is the **last allowed round**, and it may **not add any node** to the line -- '
            'not a fix, not a follow-up, nothing. When the work passes: hand in `completed` and the '
            'line archives by itself. When a blocking defect remains: write the acceptance report '
            'into this node\'s own report.md (what blocks, where, what a person must decide) and '
            'hand in `failed` -- the node lands as not delivered, and the line stops here for a '
            'human to take over.')
    else:
        verdict = (
            'When the work passes: hand in `completed` **without adding any node**, and the line '
            'archives by itself. When you find a defect: for a small, localized bug, dispatch a '
            'subagent to fix and verify it inside this round (do not edit code directly in this '
            'session); for larger defects, add follow-up node(s) to this line (`sw dag add <title> '
            f'--cycle {hit["cycle_id"]}`, with `intention.md` / `spec.md` and dependencies -- do '
            'not manually `sw hold` or `sw dispatch`), then hand this node in as `completed` so '
            'normal close-out (`sw advance`) dispatches them and the next drain inserts the next '
            'review round.')
    if hit['capped'] is False:
        cap_line = ('- no ceiling is in force (`max_review_rounds` is `unlimited`): review rounds '
                    'repeat until the work passes, and every round may add follow-up nodes.\n')
    elif hit['at_cap']:
        cap_line = (f'- the ceiling is in force: **{hit["round"]} of {hit["round"]}** -- this is the '
                    '**last allowed round**.\n')
    else:
        cap_line = ('- a ceiling may be in force (`max_review_rounds`); when this round is the last '
                    'allowed one, the rule below forbids adding nodes.\n')
    return (
        '# Acceptance review node (generated by the tool)\n'
        'This node\'s spec is generated by a review plugin and copied verbatim; it says **why this '
        'node was inserted**, **the scope of this one pass**, **how to do it**, and **the completion '
        'rule fixed from the start**.\n'
        '\n'
        '## Why this node was inserted\n'
        '\n'
        f'- this is acceptance review round **{hit["round"]}** of line `{hit["cycle_id"]}`: its '
        'whole subgraph just came back delivered, and before the line reads as archived the '
        'delivered work is judged against the routing intent -- the goals and boundaries the '
        'planning settled, not only each node\'s own spec.\n'
        f'- what this round judges against: {previous}.\n'
        + cap_line +
        '\n'
        '## Scope\n'
        '\n'
        '- **this pass does one thing only**: judge the line\'s delivered work as a whole -- intent '
        'kept, boundaries respected, the pieces working together. No new features, no refactoring on '
        'the side, no cleanup the work did not ask for.\n'
        '- the evidence this round reads is large: delegate bulk investigation (reading code/diffs, '
        'checking node reports, running tests/probes) and any small localized fix to subagents; '
        'keep this session focused on judging against intent, writing the report, and deciding '
        'follow-up nodes.\n'
        '- the line\'s own records are the evidence: each walked node\'s spec and report, and the '
        'delivered tree itself.\n'
        '\n'
        '## How to do it\n'
        '\n'
        '- `method: sw-review` (how to run it: `~/.zcode/skills/sw-review/SKILL.md`; that skill '
        'declares who runs it, and this spec only points at it)\n'
        '\n'
        '## Completion rule (mechanically judgeable)\n'
        '\n'
        f'- {verdict}\n'
        '- a defect you cannot fix inside this round is exactly the case the rule names: it becomes '
        'a follow-up node (below the ceiling) or the acceptance report (at the ceiling) -- never a '
        'silent pass.\n'
        '\n'
        '## Closing out\n'
        '\n'
        'Follow the "closing out" section of sw-conduct: get a freshly printed note form, then '
        'write the note -> close -> commit and push. When you added follow-up nodes, the line '
        'carries on with them; when you did not, the line archives on this very close.\n'
        f'\n(this spec lands at: {spec_path})\n'
    )
