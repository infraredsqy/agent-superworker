"""The settle: one worker ends the node it just ran, and what the settle refuses.

`sw settle <node>` is the only thing that ends a step. The outcome is read off the signal the worker
already wrote; the settle decides nothing, pins nothing and opens nothing -- the next round is
`advance`. A stop is written nowhere: it is the gate the line stands behind afterwards, a reading
(`planner.line_stop_gate`) the next plan names again. The guards next to it are the states a settle
may NOT be written over -- no ticket at all, somebody else's node, a node that already left the line.

The picking side (start / filter set / weight) lives in `cases_select.py`; the line's holding and the
two driven paths live in `cases_contract.py`.

    python -m unittest conduct.tests.cases_close         # this file on its own
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cases_base import NODE, NODE2, NODE3, Base  # noqa: E402
from harness import Driver, WorkerSession  # noqa: E402

__all__ = ['TestWorkerSettlesItsOwnNode', 'TestCloseGuards', 'TestCitedNodeIds']


class TestWorkerSettlesItsOwnNode(Base):
    """`sw settle <node>`: the worker closes the node it just ran.

    The outcome is read off the signal the worker already wrote, so settling is one call that says
    "the node I just finished is done" -- and a node that has not finished answers `wait` rather than
    being taken as delivered.
    """

    def finished_node(self, sb, cli=False):
        """Pin the node, let its worker report `completed`."""
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        first = sb.advance()['plan']
        WorkerSession(sb).work(first)
        return first

    def test_the_settle_records_the_node_and_the_next_advance_opens_the_next_one(self):
        """One settle, then one advance: the record lands in this call, the session behind it in the
        next. The two are separate words because the worker still has to push its own work first."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.add_node(NODE2, 'another line', mode='auto')
        sb.start_cycle()
        first = sb.advance()['plan']
        WorkerSession(sb).work(first)

        settled, proc = sb.settle_cli(first['node_id'])

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(settled['action'], 'settle')
        self.assertNotIn('parked', settled,
                         'a settle carries no line-level fact: the gate is a reading')
        self.assertEqual(sb.path_nodes(), [NODE])
        self.assertIsNone(sb.current_node(), 'the settle claimed a successor')

        # The line holds nothing now, so a bare advance cannot find it: the settle's own note
        # names the line, and that is the word the host runs.
        receipt, proc = sb.advance_cli('--cycle', 'cyc', spawner=sb.fake_spawner(), dry_run=False)

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(receipt['pinned'], [NODE2])
        self.assertTrue(receipt['spawned'], 'the advance opened no session for the next cell')
        self.assertIn('spawned:', receipt['spawned'][0])
        self.assertEqual(sb.current_node(), NODE2)

    def test_the_last_node_stops_the_run_without_writing_anything(self):
        """No next node means stop -- and the stop is spoken, not stored: the settle records the
        node and nothing else, and the line is simply holding nothing afterwards."""
        sb = self.make()
        first = self.finished_node(sb)

        settled, proc = sb.settle_cli(first['node_id'])

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(settled['action'], 'settle')
        self.assertEqual(sb.path_nodes(), [NODE])
        self.assertEqual(settled['note'], 'the graph has no ready node left')
        self.assertIsNone(sb.current_node())
        self.assertEqual(sb.state()['cycles'][0]['holding'], [])

    def test_a_node_that_is_still_running_is_not_settled(self):
        """A `running` signal is never a green light -- the rule every path enforces."""
        sb = self.make()
        first = self.finished_node(sb)
        sb.write_signal('cyc', NODE, 'pending', 'not finished yet')

        settled, proc = sb.settle_cli(first['node_id'])

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(settled['action'], 'wait')
        self.assertEqual(sb.current_node(), NODE)
        self.assertEqual(sb.path(), [])

    def test_naming_the_wrong_node_changes_nothing(self):
        """The guard runs before every write, so a mistyped node id leaves the run untouched."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.add_node(NODE2, 'another line', mode='auto')
        sb.start_cycle()
        sb.hold(NODE)
        sb.write_signal('cyc', NODE, 'completed', 'done')
        before = sb.tree_hashes()

        _, proc = sb.settle_cli(NODE2, check=False)

        self.assertEqual(proc.returncode, 2)
        self.assertIn('does not name', proc.stderr)
        self.assertEqual(sb.tree_hashes(), before)
        self.assertEqual(sb.path(), [])

    def test_a_non_delivery_shelves_the_node_and_names_the_way_back(self):
        """A worker that reports `failed` is asking to be looked at, and the DAG's node status is
        where that shows: the node becomes `shelved`, out of play until a human revives it. The
        settle's own note is where the revive command is named."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.add_node(NODE2, 'another line', mode='auto')
        sb.start_cycle()
        first = sb.advance()['plan']
        WorkerSession(sb, fail_nodes={NODE}).work(first)

        settled, proc = sb.settle_cli(first['node_id'])

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(settled['action'], 'settle')
        self.assertEqual(settled['graph'], 'shelved')
        self.assertEqual(sb.dag_status(NODE), 'shelved')
        self.assertIn(NODE, [a.get('node_id') for a in settled.get('attention', [])])
        self.assertIn('did not deliver', settled['note'])
        self.assertIn(f'sw dag revive {NODE}', settled['note'])
        self.assertIn(f'sw advance --cycle cyc', settled['note'])

    def test_a_settled_node_is_not_settled_twice(self):
        """The second call has nothing to settle and must say so rather than closing something
        again. On a one-node run the cycle is finished, which is the honest reason."""
        sb = self.make()
        first = self.finished_node(sb)
        sb.settle_cli(first['node_id'])
        before = sb.tree_hashes()

        _, proc = sb.settle_cli(first['node_id'], check=False)

        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('already closed', proc.stderr)
        self.assertEqual(sb.tree_hashes(), before)

    def test_a_node_nobody_holds_is_refused_by_name(self):
        """`settle` is aimed by node alone, so an id that is not any cycle's node has to be refused
        by name -- with a reading of where every cycle actually stands."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()

        _, proc = sb.settle_cli(NODE3, check=False)

        self.assertEqual(proc.returncode, 2)
        self.assertIn(NODE3, proc.stderr)
        self.assertIn(NODE, proc.stderr)
        self.assertEqual(sb.path(), [])


class TestCloseGuards(Base):
    """A node's step may only be settled over work that actually reports."""

    def test_a_settle_arriving_before_the_worker_reports_is_refused(self):
        """No ticket means nothing to settle. The tool must not read "no signal" as "delivered":
        settling here would throw away the work the session is still doing."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        sb.advance()
        before = sb.tree_hashes()

        action = sb.settle(NODE)

        self.assertEqual(action['action'], 'wait')
        self.assertFalse(action.get('applied'))
        self.assertEqual(sb.tree_hashes(), before)
        self.assertEqual(sb.path(), [])
        self.assertEqual(sb.current_node(), NODE)

    def test_a_running_signal_is_not_a_green_light(self):
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        sb.advance()
        sb.write_signal('cyc', NODE, 'pending', 'retry is ready')
        action = sb.plan()

        self.assertEqual(action['action'], 'wait')
        self.assertIn('cycle retry', action['note'])
        self.assertIn(NODE, action['note'])

    def test_the_settle_reports_a_half_open_state_stably(self):
        """Asked twice with the ticket on disk and the settle not yet run, the answer is the same
        and nothing is consumed -- the whole point of `wait` being a stable state."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        sb.advance()
        sb.write_signal('cyc', NODE, 'completed', 'done')
        before = sb.tree_hashes()

        first, second = sb.plan(), sb.plan()

        self.assertEqual(first['close_with'], second['close_with'])
        self.assertEqual(sb.tree_hashes(), before)

    def test_a_whole_run_of_nodes_settled_by_their_own_workers(self):
        """Three auto nodes, each settled by its own worker's call: the DAG drains, the path lists
        every step in order, and nothing needs a human.

        Two invariants ride along with the drain: the dispatches come out in chain order (a run
        IS the line), and the run's last visible action is the stop reading -- spoken, not stored,
        with the empty graph as the whole reason."""
        sb = self.make()
        ids = sb.add_chain(3)
        sb.start_cycle(nodes=ids)
        final, driver = self.run_to_stop(sb)

        self.assertEqual(final['action'], 'stop_pipeline')
        self.assertIn('archived', final['reason'],
                          'a fully delivered subgraph with an empty hand is the milestone')
        self.assertEqual(sb.path_nodes(), ids)
        self.assertEqual(driver.nodes_closed, ids)
        self.assertEqual([sb.dag_status(uid) for uid in ids], ['completed'] * 3)
        self.assertEqual([uid for uid, _ in driver.dispatched], ids)   # dispatch order = chain order
        self.assertEqual(final['attention'], [], 'a clean run has nothing parked to look at')

    def test_the_cycle_can_be_driven_by_the_cli_alone(self):
        """The shipped path end to end: every word a real process -- `advance` claims and opens,
        `settle` records -- with no session ever started (the dry-run switch)."""
        sb = self.make(cli=True)
        ids = sb.add_chain(2)
        sb.start_cycle(nodes=ids)
        driver = Driver(sb, worker=WorkerSession(sb))
        final = driver.run()

        self.assertEqual(final['action'], 'stop_pipeline')
        self.assertIn('archived', final['reason'],
                          'a fully delivered subgraph with an empty hand is the milestone')
        self.assertEqual(sb.path_nodes(), ids)


class TestCitedNodeIds(Base):
    """An id a caller cites resolves to the graph's own id before any gate reads it: an
    eight-character citation is the full id (`sw settle`'s entry gates and the closing rehearsal
    both go through the one unique-prefix reading). A prefix matching several nodes is refused --
    the tool never guesses a slot -- and one matching nothing falls through as it came, so the
    refusal names the caller's own word."""

    def _ticketed(self):
        """A line holding NODE, its ticket on disk with a verdict."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        sb.advance()                                       # claim, material (the drill)
        sb.write_signal('cyc', NODE, 'completed', 'done', {'deliverable': 'x'})
        return sb

    def test_an_eight_character_citation_settles_the_same_node_as_the_full_id(self):
        sb = self._ticketed()

        settled, proc = sb.settle_cli(NODE[:8])

        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual('settle', settled['action'])
        self.assertEqual(NODE, settled['node_id'], 'the answer names the graph\'s own id')
        self.assertEqual([NODE], sb.path_nodes(), 'the cited spelling closed the node')

    def test_the_closing_rehearsal_resolves_the_citation_too(self):
        sb = self._ticketed()

        action = sb.plan(after=NODE[:8])

        self.assertEqual('settle', action['action'])
        self.assertEqual(NODE, action['node_id'])

    def test_a_prefix_matching_nothing_falls_through_and_the_refusal_names_the_word(self):
        sb = self._ticketed()
        stranger = 'ffffffff-9999-4999-8999-ffffffffffff'
        sb.add_node(stranger, 'on the graph, not in the hand', mode='auto')

        _, proc = sb.settle_cli(stranger[:8], check=False)

        self.assertEqual(2, proc.returncode)
        self.assertIn(stranger[:8], proc.stderr, 'the refusal names the caller\'s own word')
        self.assertEqual([], sb.path(), 'nothing was settled')

    def test_an_ambiguous_prefix_is_refused_not_guessed(self):
        """Two nodes sharing the citation: the tool refuses rather than picking one slot -- a wrong
        guess would close somebody else's work."""
        sb = self.make()
        twin_a = 'deadbeef-1111-4111-8111-aaaaaaaaaaaa'
        twin_b = 'deadbeef-2222-4222-8222-bbbbbbbbbbbb'
        sb.add_node(twin_a, 'twin one', mode='auto')
        sb.add_node(twin_b, 'twin two', mode='auto')
        sb.start_cycle(nodes=[twin_a, twin_b], parallel=2)
        sb.advance()
        sb.write_signal('cyc', twin_a, 'completed', 'done')
        sb.write_signal('cyc', twin_b, 'completed', 'done')
        before = sb.tree_hashes()

        _, proc = sb.settle_cli('deadbeef', check=False)

        self.assertEqual(2, proc.returncode)
        self.assertIn('matches multiple nodes', proc.stderr)
        self.assertIn(twin_a, proc.stderr)
        self.assertIn(twin_b, proc.stderr)
        self.assertEqual(before, sb.tree_hashes(), 'a refused settle changes not one byte')

    def test_the_rehearsal_refuses_an_ambiguous_citation_the_same_way(self):
        sb = self.make()
        twin_a = 'deadbeef-1111-4111-8111-aaaaaaaaaaaa'
        twin_b = 'deadbeef-2222-4222-8222-bbbbbbbbbbbb'
        sb.add_node(twin_a, 'twin one', mode='auto')
        sb.add_node(twin_b, 'twin two', mode='auto')
        sb.start_cycle(nodes=[twin_a, twin_b], parallel=2)

        with self.assertRaises(ValueError) as caught:
            sb.plan(after='deadbeef')

        self.assertIn('matches multiple nodes', str(caught.exception))
        self.assertIn(twin_a, str(caught.exception))
        self.assertIn(twin_b, str(caught.exception))
