"""Which node a line picks: where the line starts, the subgraph it picks inside, and the weight.

The whole `cycle start` / pick area: how the start is fixed, how far the line's own subgraph
reaches, how the weight is combined -- all of it is read at the pick. The closing end (how one node
counts as done, how it is closed out) lives in `cases_node.py` in this same directory; the line's
life cycle (start / add / pause / archive, and the gates around them) lives in `cases_subgraph.py`.

    python -m unittest conduct.tests.cases_select        # this file on its own
"""

from __future__ import annotations

import importlib.util as importlib_util
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cases_base import NODE, NODE2, Base, added, pipeline  # noqa: E402
from harness import DAG_MANAGE, STATE_MANAGE, _fresh_module, finish_node, run_dag  # noqa: E402


def _state_cycles_module():
    """`state` is a package with relative imports, so it cannot be loaded as a single file: follow
    state-manage.py's own bootstrap and load the whole package by path, then take the loaded cycles
    submodule. Clear stale entries under the same name first, so this file's two loads stay apart.
    """
    name = 'sw_state_for_vocab'
    for stale in [n for n in sys.modules if n == name or n.startswith(name + '.')]:
        del sys.modules[stale]
    pkg_dir = STATE_MANAGE.parent / 'state'
    spec = importlib_util.spec_from_file_location(
        name, pkg_dir / '__init__.py', submodule_search_locations=[str(pkg_dir)])
    mod = importlib_util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod.cycles


# ═══════════════════════════════════════════════════════════════════════════════
#  The start, the line's own subgraph, the weight: what the pick reads
# ═══════════════════════════════════════════════════════════════════════════════

class TestStartCycle(Base):
    def test_start_cycle_pins_the_node_the_rule_picks(self):
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()

        self.assertEqual(sb.current_node(), NODE)
        self.assertNotIn('status', sb.cycle(),
                         'a line is running while it holds a node; the record keeps no status word')
        self.assertEqual(sb.cycle()['nodes'], [NODE],
                         'the opening subgraph is exactly what --nodes named')

    def test_start_cycle_refuses_when_nothing_named_is_ready(self):
        """A start that cannot pin one ready node refuses, and no line stands: coloring and pinning
        and creating are one write, so a launcher never inherits a half-opened line."""
        sb = self.make()
        sb.add_node(NODE, 'blocked on a dependency', mode='auto', deps=[NODE2])
        sb.add_node(NODE2, 'the blocker, itself blocked', status='shelved')
        proc = sb.start_cycle(nodes=[NODE, NODE2], check=False)

        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('none of its opening nodes is ready', proc.stderr)
        self.assertIn(NODE[:8], proc.stderr)
        self.assertEqual((sb.state() or {'cycles': []})['cycles'], [])

    def test_a_created_line_picks_inside_its_subgraph(self):
        """The two-step (`cycle create`, then `cycle add`) leaves the same line a start would: the
        line picks the ranking's head INSIDE its own subgraph, and naming more than one node is a
        human's move (`--node`, `hold`), not a question asked here."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.add_node(NODE2, 'another line', mode='auto')
        sb.create_cycle(cycle_id='cyc')
        sb.cycle_add('cyc', NODE, NODE2)

        self.assertEqual(sorted(sb.cycle()['nodes']), sorted([NODE, NODE2]))
        action = sb.plan('cyc')
        self.assertEqual(action['action'], 'open_node')
        self.assertEqual(action['node_id'], NODE)


# ── the selection layer: what the line's own subgraph does at the pick ──────────

class TestSubgraphScope(Base):
    """A line's `nodes` set is the one range it picks inside.

    There is one criterion -- a node outside the subgraph is never picked, whatever its readiness;
    coloring is the one path to scheduling, so an uncolored node waits for a line to take it in.
    The scope falls only on the "pick the next node" step: a node already running runs to the end,
    and the DAG's dependencies do not change one character (scoping only affects who is picked: it
    moves no status, marks nothing failed, touches no dependency edge).
    """

    K = 'dddddddd-4444-4444-8444-dddddddddddd'          # this line's work
    W = 'eeeeeeee-5555-4555-8555-eeeeeeeeeeee'          # work nobody colored in

    def code_and_words(self, cli=False):
        """This line's job (`K`) and an uncolored job (`W`), both `auto` (otherwise the stop rule
        fires first and the scope never comes up).

        `W` depends on `K`, so `K` is the one that matters most in the graph: who a line picks first
        follows the DAG ranking, and this fixes it here.
        """
        sb = self.make(cli=cli)
        sb.add_node(self.K, 'Write code', mode='auto')
        sb.add_node(self.W, 'Write copy', mode='auto', deps=[self.K])
        return sb

    # ── criterion, first row: the subgraph only drops rows from the DAG ranking ────

    def test_the_subgraph_only_drops_rows_from_the_dag_ranking(self):
        """The scope only deletes rows; the ranking is still the one implementation in `dag-manage`,
        computed over the whole graph.

        The graph's top row (`W`) is uncolored, and this line's subgraph names `K` -- **that** is
        the row deleted, and the one picked is the subgraph's own top row. If conduct_pipeline grew
        a second priority rule, this assertion would pick another node (the ranking is allowed one
        implementation, the rule `ranked_ready_nodes` has always kept).
        """
        sb = self.make()
        sb.add_node(self.W, 'Write copy', mode='auto')
        sb.add_node('aaaa1111-6666-4666-8666-ffffffffffff', "the copy's follow-up", mode='auto',
                    deps=[self.W])              # make W the one that matters most (someone waits on it)
        sb.add_node(self.K, 'Write code', mode='auto')

        # the unscoped ranking reads the whole graph; the scope is the caller's own deletion, and
        # neither re-ranks the other
        self.assertEqual([n['id'] for n in pipeline.ranked_ready_nodes(sb.root)][:1], [self.W])
        self.assertEqual([n['id'] for n in pipeline.ranked_ready_nodes(sb.root, scope=[self.K])],
                         [self.K])

        sb.start_cycle(nodes=[self.K])
        self.assertEqual(sb.current_node(), self.K)
        self.assertEqual(sb.cycle()['nodes'], [self.K])

    # ── criterion, second row: nothing ready in the subgraph -> stop, and say which case ────

    def test_an_empty_hand_says_whether_the_subgraph_waits_on_dependencies(self):
        """When the subgraph holds unfinished nodes whose dependencies have not delivered, the stop
        names them: waiting on dependencies is one of the three honest reasons, and it is not "the
        graph has no ready node left".

        This reason is read to the user as it stands, so one person reading it has to know what to
        do next: deliver the blockers (on this line or another) and the line picks again.
        """
        sb = self.make()
        blocker = 'ffffffff-6666-4666-8666-ffffffffffff'
        sb.add_node(self.K, 'Write code', mode='auto')
        sb.add_node(blocker, 'the blocker, nobody\'s yet', mode='auto')
        sb.add_node(self.W, 'Write copy', mode='auto', deps=[self.K, blocker])
        sb.start_cycle(nodes=[self.K, self.W])
        node = sb.current_node()
        self.assertEqual(node, self.K)

        waiting = finish_node(sb)
        closed = sb.settle(waiting['node_id'])

        self.assertEqual(closed['action'], 'settle')
        reason = closed['note']
        self.assertIn(self.W[:8], reason)                   # the node still waiting
        self.assertIn('waiting on their dependencies', reason)
        self.assertNotIn('the graph has no ready node left', reason)

        # Waiting is not the same as an unmet dependency in the graph's own bookkeeping: no node
        # status, no dependency edge and not one shelved node moved.
        self.assertEqual(sb.dag_status(self.W), 'todo')
        self.assertEqual(sb.node(self.W)['dependencies'], [self.K, blocker])
        # Stopping writes nothing: the stop is a reading, and this line's record carries no word
        # about it. The line holds no node and no gate stands -- and the subgraph still has
        # unfinished work -- so the derived reading is idle.
        self.assertNotIn('status', sb.cycle())
        self.assertEqual('idle', pipeline.cycle_derived_state(sb.cycle(), sb.dag()['nodes']))
        self.assertEqual(waiting['node_id'], node)

    def test_an_empty_subgraph_reads_as_nothing_of_its_own_to_pick(self):
        """A line that owns nothing stops with the honest reason: the uncolored work on the graph
        is real, but it is nobody's to run -- `unassigned` reads as "waiting for a line to take it
        in", and no background collector line exists. "The DAG has no ready node left" would blame
        the graph for what is the line's own empty coloring, so the reason names the way back (a
        legacy line -- walked steps, no `nodes` key -- gets its own words for the same empty
        subgraph)."""
        sb = self.make()
        sb.add_node(self.W, 'Write copy', mode='auto')
        sb.create_cycle('cyc')

        action = sb.plan('cyc')

        self.assertEqual(action['action'], 'stop_pipeline')
        self.assertIn('cycle "cyc" has no nodes in its subgraph', action['reason'])
        self.assertIn('cycle add cyc', action['reason'])
        self.assertNotIn('the DAG has no ready node left', action['reason'])
        self.assertEqual(sb.dag_status(self.W), 'todo',
                         'uncolored work is not shelved, not blocked -- it is just not owned')

        # A legacy line: no `nodes` key, walked steps, the hand empty. The subgraph is the same
        # empty, and the reason says which line and which walk -- never the graph's fault.
        state = sb.state()
        state['cycles'].append({
            'id': 'legacy', 'title': 'an old line', 'holding': [],
            'path': [{'node': self.W, 'started_at': '2026-01-01T00:00:00Z',
                      'ended_at': '2026-01-01T01:00:00Z', 'result': 'failed'}],
        })
        sb.rewrite_state(state)

        legacy = sb.plan('legacy')

        self.assertEqual(legacy['action'], 'stop_pipeline')
        self.assertIn('cycle "legacy" walked 1 step(s) but colors no nodes into its subgraph',
                      legacy['reason'])
        self.assertNotIn('the DAG has no ready node left', legacy['reason'])

    def test_a_running_node_is_never_interrupted_by_the_subgraph(self):
        """The scope is read only at the pick: this line's node already in hand runs to the end,
        whatever the record says it owns."""
        sb = self.make()
        sb.add_node(self.K, 'Write code', mode='auto')
        sb.start_cycle(nodes=[self.K])
        self.assertEqual(sb.current_node(), self.K)

        # narrowing the subgraph must not move the node already in hand
        sb.rewrite_cycle(nodes=[])
        self.assertEqual(sb.current_node(), self.K)
        self.assertEqual(sb.plan()['node_id'], self.K)

    def test_a_named_node_beyond_the_subgraph_runs(self):
        """A name the owner typed by hand reaches past the subgraph: `hold` colors AND claims in one
        write, so the node the ranking would never have picked becomes this line's own work.

        Who runs next is the line's own hand, so the subgraph can only shape what the RANKING
        takes -- a node somebody names in full is work they put on the line themselves.
        """
        sb = self.code_and_words()
        sb.start_cycle(nodes=[self.K])
        sb.hold(self.W)

        self.assertEqual(sorted(sb.cycle()['nodes']), sorted([self.K, self.W]),
                         'the claim colored the node in: it is this line\'s work now')
        self.assertIsNotNone(sb.current_node())
        dispatched = sb.advance()['plan']
        self.assertEqual(dispatched['action'], 'dispatch')
        self.assertIn(self.W, [cell['node_id'] for cell in dispatched['nodes']],
                      'the claimed node is one of the cells this advance opens')

    def test_the_subgraph_travels_with_the_line_for_every_later_step(self):
        """The subgraph belongs to **this line** and travels with it to the last step: every later
        slot picks by it, and a fully delivered subgraph with an empty hand reads as archived."""
        sb = self.make()
        a = sb.add_node(self.K, 'Write code A', mode='auto')
        b = sb.add_node('aaaa2222-6666-4666-8666-ffffffffffff', 'Write code B', mode='auto')
        sb.add_node(self.W, 'Write copy', mode='auto')
        sb.start_cycle(nodes=[a, b])
        terminal, driver = self.run_to_stop(sb)

        picked = [node for node, _ in driver.dispatched]
        self.assertEqual(picked, [a, b])
        # The walk ends at the plan's stop: the settle that closed `b` left the line with no node
        # in hand and a fully delivered subgraph -- a milestone, derived and stored nowhere. The
        # uncolored work stays on the graph untouched.
        self.assertEqual(terminal['action'], 'stop_pipeline')
        self.assertIn('archived', terminal['reason'])
        self.assertNotIn('status', sb.cycle())
        self.assertEqual(sorted(sb.cycle()['nodes']), sorted([a, b]))
        self.assertEqual(sb.dag_status(self.W), 'todo')
        self.assertEqual('archived', pipeline.cycle_derived_state(sb.cycle(), sb.dag()['nodes']))

    def test_start_nodes_reach_the_pick_and_the_record(self):
        """`--nodes` has to reach the pick and stay in the cycle record.

        The pick happens before the line is built, so landing the subgraph only in the record would
        be too late: the first step would pin another line's node. Both faces come from one write:
        the record's `nodes` cell and the pins are the same call."""
        sb = self.make(cli=True)
        sb.add_node(self.W, 'Write copy', mode='auto')
        sb.add_node(self.K, 'Write code', mode='auto')

        sb.start_cycle(nodes=[self.K])

        self.assertEqual(sb.current_node(), self.K)
        self.assertEqual(sb.cycle()['nodes'], [self.K])

    def test_start_refuses_when_the_graph_has_nothing_ready_at_all(self):
        """When no named node is ready (nothing on the graph is), the refusal says plainly that the
        line has no opening to pin, and nothing is created."""
        sb = self.make(cli=True)
        sb.add_node(self.W, 'blocked', mode='auto', deps=[self.K])
        sb.add_node(self.K, 'the blocker, itself blocked', status='shelved')

        proc = sb.start_cycle(nodes=[self.W, self.K], check=False)

        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('none of its opening nodes is ready', proc.stderr)
        self.assertEqual((sb.state() or {'cycles': []})['cycles'], [])

    # ── node tags in the graph: retired, and the record reads around them ──────────

    def test_node_tags_are_retired_and_the_record_reads_around_them(self):
        """`add --tags` / `update --tags` / `list --tags` are lines this tool no longer takes, and a
        `tags` key an older tool left on a node record is an unknown cell: skipped on read, never
        migrated, never written again.

        Ownership is the line's explicit subgraph (`state.json`), so the graph record carries no
        filter vocabulary at all.
        """
        sb = self.make()

        def add(*args):
            return run_dag(sb.root, 'add', *args).stdout.splitlines()[0].split(': ')[1].strip()

        for flag in ('--tags', 'coding'):
            refused = run_dag(sb.root, 'add', 'Write code', flag, 'coding', check=False)
            self.assertNotEqual(0, refused.returncode,
                                f'`add` took {flag} after the tags retirement')
        refused = run_dag(sb.root, 'update', 'no-such-node', '--tags', 'coding', check=False)
        self.assertNotEqual(0, refused.returncode, '`update` took --tags')
        refused = run_dag(sb.root, 'update', 'no-such-node', '--clear-tags', check=False)
        self.assertNotEqual(0, refused.returncode, '`update` took --clear-tags')
        refused = run_dag(sb.root, 'list', '--tags', 'coding', check=False)
        self.assertNotEqual(0, refused.returncode, '`list` took --tags')

        # an old record's `tags` key: tolerated on read, echoed by nothing, untouched by writes
        code = add('Write code')
        plain = add('the other job')
        sb.add_node(plain, 'the other job')          # rewrite the fixture with a tags key on it
        dag = sb.dag()
        dag['nodes'][plain]['tags'] = ['coding']
        sb.write_dag(dag['nodes'])
        listed = json.loads(run_dag(sb.root, 'list', '--verbose').stdout)
        self.assertEqual({n['id'] for n in listed}, {code, plain})
        self.assertNotIn('tags', [n for n in listed if n['id'] == plain][0],
                         'the retired cell is echoed by nothing')
        self.assertIn('tags', sb.node(plain), 'a read must not migrate the record')
        run_dag(sb.root, 'update', plain, '--title', 'renamed')
        self.assertEqual(['coding'], sb.node(plain)['tags'],
                         'an update must not strip the unknown cell it does not know')

    def test_the_borrowed_cycle_policy_tables_read_the_same_by_value(self):
        """impl borrows the one source in `state/cycles.py`, and the two packages each load the same
        file.

        What is pinned here is that boundary: the two readings are **equal by value** (`==`). Each
        package loads under its own name, so the two module objects differ, `is` does not hold across
        the packages and nobody should compare these two with `is`; to change this table, change
        `state/cycles.py` itself.
        """
        cycles_mod = _state_cycles_module()

        self.assertEqual(pipeline.POLICY_DEFAULTS, cycles_mod.POLICY_DEFAULTS)
        self.assertEqual(pipeline.POLICY_VALUES, cycles_mod.POLICY_VALUES)
        self.assertEqual(pipeline.POLICY_NUMBERS, cycles_mod.POLICY_NUMBERS)
        self.assertEqual(pipeline.POLICY_COUNTS, cycles_mod.POLICY_COUNTS)
        self.assertEqual(pipeline.POLICY_WORDS, cycles_mod.POLICY_WORDS)


# ═══════════════════════════════════════════════════════════════════════════════
#  Cycle selection
# ═══════════════════════════════════════════════════════════════════════════════

class TestCycleSelection(Base):
    def test_no_cycle_does_not_invent_one(self):
        sb = self.make()
        action = sb.plan()
        self.assertEqual(action['action'], 'no_cycle')
        self.assertFalse(action.get('commands'))
        self.assertFalse(sb.advance()['plan'].get('applied'))
        state = sb.state() or {'cycles': []}      # nothing was written, not even an empty state
        self.assertEqual(state['cycles'], [])

    def test_unknown_cycle_id_is_not_a_new_cycle(self):
        sb = self.make()
        sb.create_cycle('one')
        action = sb.plan('nope')
        self.assertEqual(action['action'], 'ask_user')
        self.assertEqual(action['requested'], 'nope')

    def test_two_running_cycles_asks(self):
        """The planner asks about two running cycles -- two lines each holding a node, and no
        pointer written (starts by two different names race for it; the last one wins, so the
        fixture clears the pointer to make the ambiguity real). `cycle create` no longer refuses a
        second line, so the state arises by a plain `cycle start` on a graph with two ready nodes,
        and `ask_user` is the answer: an unattended run cannot pick."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.add_node(NODE2, 'another line', mode='auto')
        sb.start_cycle('one', nodes=[NODE])
        sb.start_cycle('two', nodes=[NODE2])
        state = sb.state()
        state.pop('current', None)                # forge the no-pointer shape back
        sb.rewrite_state(state)

        self.assertEqual([NODE, NODE2], sorted([sb.current_node('one'), sb.current_node('two')]),
                         'the fixture needs both lines holding a node')
        action = sb.plan()
        self.assertEqual(action['action'], 'ask_user')
        self.assertEqual(sorted(action['candidates']), ['one', 'two'])

    def test_the_pointer_answers_a_bare_call(self):
        """`cycle start` writes the default-line pointer, and a bare call lands on the pointed line
        even with an empty hand: the pointer is what makes the default explicit. A pointed line
        whose subgraph is fully delivered reads as archived, and says so with the way back in the
        sentence; take the pointer away and the same state is asked about instead."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        sb.write_signal('cyc', NODE, 'completed', 'done')
        sb.settle(NODE)
        self.assertNotIn('status', sb.cycle())

        bare = sb.plan()
        self.assertEqual('stop_pipeline', bare['action'],
                         'the pointed line answers a bare call, and says why it stands still')
        self.assertIn('archived', bare['reason'])
        self.assertIn('cycle add cyc', bare['reason'])

        state = sb.state()
        state.pop('current', None)                # forge the pointerless shape back
        sb.rewrite_state(state)
        asked = sb.plan()
        self.assertEqual('ask_user', asked['action'])
        self.assertIn('no cycle is running', asked['question'])
        self.assertIn('sw advance --cycle cyc', asked['hint'])
        self.assertIsNone(sb.current_node(), 'the bare call picked nothing')

    def test_a_pointer_at_a_completely_empty_line_reads_as_no_pointer(self):
        """A pointer is only as good as the line it names: a line with no colored subgraph, no
        claims and no walked history has nothing to point at, so a `current` naming one reads as
        no pointer and the fallback derivation answers. A hand-edited, half-merged, or emptied
        pointer can never blackhole the unnamed reading."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle('active', nodes=[NODE])
        sb.create_cycle('empty-shell')
        state = sb.state()
        state['current'] = 'empty-shell'          # forge the pointer a merge left behind
        sb.rewrite_state(state)

        bare = sb.plan()

        self.assertEqual('dispatch', bare['action'],
                         'the empty shell is discounted: the line carrying work answers')
        self.assertEqual(NODE, bare['node_id'], 'the fallback landed on the line holding work')

    def test_taking_a_pointed_line_empty_clears_the_pointer(self):
        """`dag rm` taking the last node out of the line the pointer names empties that line
        completely -- and the pointer goes with it: the record does not keep a value that reads
        as no pointer. The bare call afterwards is the pointerless ask, naming the line."""
        sb = self.make(cli=True)
        sb.add_node(NODE, 'the only node', mode='auto')
        sb.start_cycle()
        self.assertEqual('cyc', sb.state().get('current'))

        proc = run_dag(sb.root, 'rm', NODE, check=False)
        self.assertEqual(0, proc.returncode, proc.stderr or proc.stdout)

        self.assertEqual([], sb.cycle().get('nodes') or [],
                         'the tidy-up emptied the line, subgraph included')
        self.assertIsNone(sb.state().get('current'),
                          'the pointer at the emptied line is gone from the record')
        bare = sb.plan()
        self.assertEqual('ask_user', bare['action'],
                         'no line holds a node and no pointer stands')


class TestNodeWeight(Base):
    """`dag-manage --weight`'s half, and where it lands on the invocation line."""

    # ── the key in the graph ─────────────────────────────────────────────────────────────────────

    def test_only_light_lands_the_key(self):
        """`add --weight light` lands the key; leaving it out, or stating `standard` explicitly,
        leaves the record in today's shape.

        The storage shape is itself the compatibility policy: an old graph has no such key and a
        `standard` node has no such key, and the two read as the same thing.
        """
        sb = self.make()

        light = added(run_dag(sb.root, 'add', 'light work', '--weight', 'light'))
        plain = added(run_dag(sb.root, 'add', 'standard work'))
        stated = added(run_dag(sb.root, 'add', 'explicit standard', '--weight', 'standard'))

        self.assertEqual(sb.node(light)['weight'], 'light')
        self.assertNotIn('weight', sb.node(plain))
        self.assertNotIn('weight', sb.node(stated))

    def test_update_moves_the_key_both_ways(self):
        """`update --weight` covers both tiers: writing light lands the key, writing standard makes
        the key disappear from the record."""
        sb = self.make()
        node = added(run_dag(sb.root, 'add', 'work'))

        run_dag(sb.root, 'update', node, '--weight', 'light')
        self.assertEqual(sb.node(node)['weight'], 'light')

        run_dag(sb.root, 'update', node, '--weight', 'standard')
        self.assertNotIn('weight', sb.node(node))

    def test_list_and_info_echo_it_only_for_light(self):
        """Echoed the same way tags are: for a node that never wrote this key, `list` / `info` output
        is byte-for-byte what it is today."""
        sb = self.make()
        light = added(run_dag(sb.root, 'add', 'light work', '--weight', 'light'))
        plain = added(run_dag(sb.root, 'add', 'standard work'))

        listed = {n['id']: n for n in json.loads(run_dag(sb.root, 'list', '--verbose').stdout)}
        self.assertEqual(listed[light]['weight'], 'light')
        self.assertNotIn('weight', listed[plain])

        self.assertEqual(json.loads(run_dag(sb.root, 'info', light).stdout)['weight'], 'light')
        self.assertNotIn('weight', json.loads(run_dag(sb.root, 'info', plain).stdout))

    def test_the_word_outside_the_vocabulary_is_refused_at_the_command_line(self):
        """A word outside the vocabulary is stopped by argparse: the two tiers are a closed set, and
        a typo is reported right there instead of landing in the record to be read later."""
        sb = self.make()
        refused = run_dag(sb.root, 'add', 'work', '--weight', 'heavy', check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn('invalid choice', refused.stderr)

    def test_an_unknown_word_on_disk_reads_as_standard(self):
        """The record says another word (hand-edited, added later, one an old machine does not know)
        -> the reader goes with `standard`.

        When a reading is uncertain, lean conservative: dispatch one more worker rather than have
        the conductor step in over a typo. The reading happens on the session's side (`info` output
        plus the rule in the skill), so this only checks that `info` does not echo it.
        """
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto', weight='misc')

        self.assertNotIn('weight', json.loads(run_dag(sb.root, 'info', NODE).stdout))

    # ── where it lands on the invocation line ────────────────────────────────────────────────────

    def invocation_line(self, sb) -> str:
        """The prompt's first line when this node is dispatched -- the runtime's criterion grows on
        this line."""
        sb.start_cycle()
        action = sb.advance()['plan']
        self.assertEqual('dispatch', action['action'], action)
        return action['prompt_text'].splitlines()[0]

    def test_the_invocation_line_carries_no_weight_token(self):
        """The invocation line carries only the call itself and `[pipeline]`: weight and mode are the
        node's own attributes, and a session reads `info`."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto', weight='light')

        self.assertEqual(self.invocation_line(sb),
                         f'/sw-conduct {NODE} [pipeline]')
