"""The line's life cycle over an explicit subgraph: the doors that color work in, the gates that
keep ownership exclusive, and the readings derived from the records.

Nine cases, one per contract corner this alignment pins: the required `--nodes`, the two-step
intake, the exclusivity gate and the delivered-node refusals, the derived archive (with the old
record's smooth reading), the pause bit, the width read off the whole settings chain, and the
tolerant read of old keys (a bare `holding` row included). The pick's view of the subgraph (scope
drops rows, the three stop reasons) lives in `cases_select.py`; the close end lives in
`cases_node.py`.

    python conduct/tests/cases_subgraph.py         # run this file alone
    python conduct/tests/test_conduct_pipeline.py  # with the whole suite
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cases_base import NODE, NODE2, NODE3, Base, pipeline  # noqa: E402
from harness import run_dag  # noqa: E402

__all__ = ['TestSubgraphLifecycle', 'TestCompatReads', 'TestRemoveSidecarSweep']

#: The graph's own entry, for the one case that removes a node the way a caller does (`sw dag rm`).
DAG_MANAGE = Path(__file__).resolve().parents[2] / 'dag' / 'dag-manage.py'


class TestSubgraphLifecycle(Base):
    """Coloring is the one path to scheduling, and every door judges by the same account."""

    def test_start_without_nodes_is_refused_and_no_line_stands(self):
        """`--nodes` is required: a start that colors nothing in is not a start. The refusal names
        the two-step, and the account keeps not one byte -- no line, and no default-line pointer."""
        sb = self.make(cli=True)
        sb.add_node(NODE, 'UI design', mode='auto')

        proc = sb._tool('cycle', 'start', 'cyc', '--title', 't', '--nodes', '', check=False,
                        cli=True)

        self.assertEqual(2, proc.returncode, 'a call that cannot be taken answers 2')
        self.assertIn('--nodes', proc.stderr)
        self.assertIn('cycle create', proc.stderr, 'the refusal names the two-step way')
        self.assertEqual((sb.state() or {'cycles': []})['cycles'], [])

        sb.start_cycle()
        self.assertEqual('cyc', sb.state().get('current'),
                         'a real start writes the default-line pointer the refused one did not')

    def test_the_two_step_colors_an_unassigned_node_in(self):
        """`cycle create` colors nothing in; `cycle add` is how the unassigned work is taken in
        afterwards -- and only then does the pick see it. The whole batch is one write."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.create_cycle('cyc')

        # before the coloring: the line owns nothing, so the pick has nothing of its own
        self.assertEqual('stop_pipeline', sb.plan('cyc')['action'])

        proc = sb._tool('cycle', 'add', 'cyc', NODE, cli=True)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn('COLORED:', proc.stdout)
        self.assertIn('(its subgraph now holds 1 node(s))', proc.stdout)
        self.assertEqual([NODE], sb.cycle('cyc')['nodes'])

        action = sb.plan('cyc')
        self.assertEqual('open_node', action['action'], 'coloring is the one path to scheduling')
        self.assertEqual(NODE, action['node_id'])

    def test_the_coloring_gate_names_the_line_that_owns_the_node(self):
        """One unfinished node belongs to one line at a time, by subgraph and by claim alike: a
        second line's coloring is refused, and the sentence names the line that owns the work."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.add_node(NODE2, 'the other line\'s job', mode='auto')
        sb.start_cycle('one', nodes=[NODE])
        sb.hold(NODE2, cycle_id='one')      # `one` holds it too: the claim is a coloring
        sb.create_cycle('other')

        colored = sb._tool('cycle', 'add', 'other', NODE, check=False)
        self.assertNotEqual(0, colored.returncode)
        self.assertIn('already colored into cycle "one"', colored.stderr)
        self.assertEqual([], sb.cycle('other').get('nodes') or [],
                         'a refused coloring colors nothing')

        # the claim is a coloring too, so the same gate answers it (a hold colors as it claims)
        held = sb.hold(NODE, cycle_id='other', check=False)
        self.assertNotEqual(0, held.returncode)
        self.assertIn('already colored into cycle "one"', held.stderr)
        self.assertEqual([], sb.holding_ids('other'), 'a refused claim claims nothing')

        # a bare claim without a coloring (an old record's shape) names the holder instead
        state = sb.state()
        for c in state['cycles']:
            if c['id'] == 'one':
                c['holding'] = [{'id': NODE2, 'since': None}]
                c.pop('nodes', None)
        sb.rewrite_state(state)
        bare = sb.hold(NODE2, cycle_id='other', check=False)
        self.assertNotEqual(0, bare.returncode)
        self.assertIn('already held by cycle "one"', bare.stderr)

    def test_a_start_naming_a_delivered_node_creates_nothing(self):
        """A delivered node is history: every door refuses it, and a start that names one leaves the
        account exactly as it was -- no line, no pointer. The refusals are driven through the real
        CLI: the sentence and the tier are the subject here (the in-process harness folds every
        refusal to one code)."""
        sb = self.make()
        sb.add_node(NODE, 'already delivered', status='completed')
        sb.add_node(NODE2, 'live work', mode='auto')

        proc = sb._tool('cycle', 'start', 'cyc', '--title', 'a delivered start',
                        '--nodes', f'{NODE},{NODE2}', check=False, cli=True)

        self.assertEqual(2, proc.returncode, 'a start that cannot be taken answers 2')
        self.assertIn('already delivered', proc.stderr)
        self.assertIn('coloring is for work, and a delivered node cannot enter cycle', proc.stderr)
        self.assertEqual((sb.state() or {'cycles': []})['cycles'], [])
        self.assertIsNone((sb.state() or {}).get('current'),
                          'a refused start wrote no pointer')

        # the same judgement on the intake door, one line standing
        sb.start_cycle('cyc', nodes=[NODE2])
        refused = sb._tool('cycle', 'add', 'cyc', NODE, check=False, cli=True)
        self.assertEqual(1, refused.returncode, "a record verb's refusal is the account saying no")
        self.assertIn('already delivered', refused.stderr)
        self.assertIn('coloring is for work, and a delivered node cannot enter cycle "cyc"',
                      refused.stderr)
        self.assertEqual([NODE2], sb.cycle('cyc')['nodes'], 'the line is exactly as it was')

        # and the claim door: one sentence for the three doors, the tier staying the verb's own
        held = sb._tool('hold', NODE, '--cycle', 'cyc', check=False, cli=True)
        self.assertEqual(1, held.returncode, "a record verb's refusal is the account saying no")
        self.assertIn('coloring is for work, and a delivered node cannot enter cycle "cyc"',
                      held.stderr)

    def test_pause_and_resume_are_idempotent_and_paused_claims_nothing(self):
        """The pause bit is explicit: a paused line claims and opens nothing new -- what it holds
        keeps settling -- and both words are idempotent (a second write moves nothing)."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.add_node(NODE2, 'the next one', mode='auto', deps=[NODE])
        sb.start_cycle(nodes=[NODE, NODE2])
        sb.write_signal('cyc', NODE, 'completed', 'done')

        sb._tool('cycle', 'pause', 'cyc')
        before = sb.cycle()
        sb._tool('cycle', 'pause', 'cyc')
        self.assertEqual(before, sb.cycle(), 'a second pause wrote nothing')
        self.assertEqual('paused', pipeline.cycle_derived_state(sb.cycle(), sb.dag()['nodes']))

        # what it holds keeps settling: the worker's own close still records
        settled = sb.settle(NODE)
        self.assertEqual('settle', settled['action'], settled)

        # ... but the forward motion is stopped, and the reason names the way back
        action = sb.plan()
        self.assertEqual('stop_pipeline', action['action'])
        self.assertIn('paused', action['reason'])
        self.assertIn('cycle resume cyc', action['reason'])
        self.assertEqual('paused', pipeline.cycle_derived_state(sb.cycle(), sb.dag()['nodes']),
                         'the pause bit dominates the derivation while it stands')

        sb._tool('cycle', 'resume', 'cyc')
        after = sb.cycle()
        sb._tool('cycle', 'resume', 'cyc')
        self.assertEqual(after, sb.cycle(), 'a second resume wrote nothing')
        self.assertNotIn('paused', sb.cycle())
        self.assertEqual('idle', pipeline.cycle_derived_state(sb.cycle(), sb.dag()['nodes']))

    def test_parallel_reads_the_whole_chain(self):
        """The width is read off the whole settings chain: a line that states none inherits the
        project layer, then the machine layer, then the factory 1 -- and the opening pin takes as
        many of the ready set as that width allows."""
        sb = self.make()
        for uid in (NODE, NODE2, NODE3):
            sb.add_node(uid, f'job {uid[:4]}', mode='auto')
        # the machine layer states 2: the start pins two, and no line slot exists to read yet
        sb.config('set', 'parallel', '2', '--global')
        sb.start_cycle('one')
        self.assertEqual(sorted(sb.holding_ids('one')), sorted([NODE, NODE2]),
                         'the opening pin read the machine layer')
        self.assertNotIn('parallel', sb.cycle('one').get('policies') or {},
                         'a width nobody stated writes no slot')

        # the project layer is narrower, and the line's own slot beats them both
        sb.config('set', 'parallel', '1')
        sb.config('set', 'parallel', '3', '--cycle', 'one')
        self.assertEqual(3, pipeline.cycle_parallel(sb.root, sb.cycle('one')),
                         'the line\'s own slot sits on top of the fall-through')
        self.assertEqual(1, pipeline.cycle_parallel(sb.root),
                         'a wide reading carries no line slot')

    def test_cycle_rm_removes_an_unstarted_line_and_frees_its_id(self):
        """`cycle rm` takes an unstarted line off the book in one write: the colored-but-unstarted
        node reads `unassigned` again (ownership is the subgraph, and the subgraph is gone), the
        line's signals directory is swept so a removed id may be reused clean, and a pointer that
        named the removed line goes with it."""
        sb = self.make()
        sb.add_node(NODE, 'colored but unstarted', mode='auto')
        sb.create_cycle('draft')
        sb._tool('cycle', 'add', 'draft', NODE)
        sb.write_signal('draft', NODE, 'pending', 'a leftover ticket')
        state = sb.state()
        state['current'] = 'draft'                # `cycle create` writes no pointer; forge the
        sb.rewrite_state(state)                   # shape an older record could carry

        proc = sb._tool('cycle', 'rm', 'draft')

        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn('REMOVED: cycle "draft"', proc.stdout)
        self.assertEqual([], sb.state()['cycles'])
        self.assertNotIn('current', sb.state(), 'the pointer named the removed line')
        self.assertFalse((sb.root / '.superworker' / 'signals' / 'draft').exists(),
                         'the line\'s signals directory is swept with the line')

        # the node is unassigned again: another line's coloring is no conflict, and the id is free
        sb.create_cycle('other')
        sb._tool('cycle', 'add', 'other', NODE)
        self.assertEqual([NODE], sb.cycle('other')['nodes'])
        sb._tool('cycle', 'rm', 'other')
        sb.create_cycle('draft')
        self.assertEqual('draft', sb.cycle('draft')['id'], 'a removed id may be reused')

    def test_cycle_rm_refuses_the_whole_batch_on_any_unremovable_line(self):
        """The batch is all-or-nothing: any named line that is not on the record, holds nodes,
        carries walked `path` history, or is archived refuses the batch with its own sentence --
        and `nothing was changed.` is true, not a tone of voice."""
        sb = self.make()
        for uid in (NODE, NODE2, NODE3):
            sb.add_node(uid, f'work {uid[:4]}', mode='auto')
        sb.create_cycle('clean')
        sb.start_cycle('held', nodes=[NODE])
        sb.start_cycle('walked', nodes=[NODE2])
        sb.write_signal('walked', NODE2, 'completed', 'done')
        sb.settle(NODE2)                          # one step into `path`; the close marks the graph
        sb.start_cycle('archived', nodes=[NODE3])
        run_dag(sb.root, 'status', NODE3, 'completed')   # delivered without a walk: a milestone
        state = sb.state()
        for record in state['cycles']:
            if record['id'] == 'archived':
                record['holding'] = []            # the claim a close would have cleared, cleared
        sb.rewrite_state(state)                   # by hand: clearing one writes a path step, so
        # the shape the archive reading judges on (colored, fully delivered, hand empty, no walk)
        # is one the tools never write, and this fixture forges exactly that shape
        self.assertTrue(pipeline.cycle_archived(sb.cycle('archived'), sb.dag()['nodes']),
                        'the fixture needs a line the archive reading stands on')

        missing = sb._tool('cycle', 'rm', 'clean', 'missing', check=False)
        self.assertNotEqual(0, missing.returncode, missing.stdout)
        self.assertIn('cycle "missing" not found in state.json', missing.stderr)
        self.assertEqual(['archived', 'clean', 'held', 'walked'],
                         sorted(c['id'] for c in sb.state()['cycles']),
                         'a refused batch removes nothing')

        for bad, needle in (('held', 'is currently holding'),
                            ('walked', 'has walked 1 step(s) (history cannot be removed)'),
                            ('archived', 'is archived (a milestone cannot be removed)')):
            with self.subTest(bad=bad):
                refused = sb._tool('cycle', 'rm', 'clean', bad, check=False)
                self.assertNotEqual(0, refused.returncode, refused.stdout)
                self.assertIn(f'cycle "{bad}"', refused.stderr)
                self.assertIn(needle, refused.stderr)
                self.assertIn('nothing was changed.', refused.stderr)
                self.assertEqual(['archived', 'clean', 'held', 'walked'],
                                 sorted(c['id'] for c in sb.state()['cycles']),
                                 'a refused batch removes nothing')

        landed = sb._tool('cycle', 'rm', 'clean')
        self.assertEqual(0, landed.returncode, landed.stderr)
        self.assertEqual(['archived', 'held', 'walked'],
                         sorted(c['id'] for c in sb.state()['cycles']))


class TestCompatReads(Base):
    """The reading of an old record: smooth, tolerant, and migrating nothing."""

    OLD_TAGS = ['coding']
    OLD_STATUS = 'active'

    def test_an_old_record_without_a_nodes_key_reads_as_archived_when_done(self):
        """An old line carries no `nodes` key. The smooth reading: hand empty and every node it
        walked delivered reads as archived -- a milestone -- and one that never colored or walked
        anything does not."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', status='completed')
        sb.add_node(NODE2, 'never walked', status='todo')
        state = {'cycles': [
            {'id': 'old', 'title': 'an old line', 'holding': [],
             'path': [{'node': NODE, 'started_at': '2026-10-01T00:00:00Z',
                       'ended_at': '2026-10-01T01:00:00Z', 'result': 'completed'}]},
            {'id': 'fresh', 'title': 'nothing yet', 'holding': [], 'path': []},
        ]}
        (sb.root / '.superworker' / 'state.json').write_text(
            json.dumps(state, indent=2), encoding='utf-8')
        nodes = sb.dag()['nodes']

        self.assertEqual('archived', pipeline.cycle_derived_state(sb.cycle('old'), nodes),
                         'walked work all delivered, hand empty: the milestone reading')
        self.assertEqual('idle', pipeline.cycle_derived_state(sb.cycle('fresh'), nodes),
                         'nothing colored and nothing walked is not a milestone')

        # the archived line refuses work until nodes are colored back in, and the reason names the way
        action = sb.plan('old')
        self.assertEqual('stop_pipeline', action['action'])
        self.assertIn('archived', action['reason'])
        self.assertIn('cycle add old', action['reason'])

    def test_taking_the_only_walked_node_away_clears_the_milestone_with_it(self):
        """`dag rm` keeps the account free of ids the graph no longer holds, and a `path` step is
        the account too: the line's one evidence of work goes with the node. So a nodes-less line
        whose whole walk was that node reads as a line with nothing finished to archive
        afterwards -- the deliberate reading, never the coincidence of an empty path."""
        sb = self.make()
        sb.add_node(NODE, 'the one walked node', status='completed')
        state = {'cycles': [
            {'id': 'walked', 'title': 'an old line with one step', 'holding': [],
             'path': [{'node': NODE, 'started_at': '2026-01-01T00:00:00Z',
                       'ended_at': '2026-01-01T00:01:00Z', 'result': 'completed'}]},
        ]}
        (sb.root / '.superworker' / 'state.json').write_text(
            json.dumps(state, indent=2), encoding='utf-8')
        nodes = sb.dag()['nodes']
        self.assertTrue(pipeline.cycle_archived(sb.cycle('walked'), nodes),
                        'the milestone reading stands while the walked node is still on the graph')

        env = dict(os.environ, PYTHONIOENCODING='utf-8')
        env.pop('DSH_SESSION_ID', None)
        proc = subprocess.run(
            [sys.executable, '-X', 'utf8', str(DAG_MANAGE), 'rm', NODE], cwd=str(sb.root),
            capture_output=True, text=True, encoding='utf-8', errors='replace', env=env)
        self.assertEqual(0, proc.returncode, proc.stderr or proc.stdout)

        # The step went with the node: the record on disk does not cite the id any more, and the
        # line no longer carries the milestone -- still a stop, but its own.
        self.assertEqual([], sb.cycle('walked').get('path'))
        self.assertNotIn(NODE, json.dumps(sb.state()), 'the account still cites the removed id')
        nodes = sb.dag()['nodes']
        self.assertFalse(pipeline.cycle_archived(sb.cycle('walked'), nodes),
                         'a line with nothing finished left reads as not archived')
        stopped = sb.plan('walked')
        self.assertEqual('stop_pipeline', stopped['action'])
        self.assertNotIn('archived', stopped['reason'],
                         'the line no longer carries the milestone')

    def test_old_keys_are_skipped_not_migrated_and_never_refuse_a_read(self):
        """An old record's retired keys (`tags`, a `status` word) ride along untouched: unknown keys
        are skipped on every read, never migrated, and never a reason to refuse the record."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        state = sb.state()
        state['cycles'][0]['tags'] = self.OLD_TAGS
        state['cycles'][0]['status'] = self.OLD_STATUS
        state['cycles'][0]['holding'] = [{'id': NODE, 'since': None}]   # the canonical claim row
        sb.rewrite_state(state)

        # every reader answers as if the keys were not there, and the keys stay on disk
        self.assertEqual('running', pipeline.cycle_derived_state(sb.cycle(), sb.dag()['nodes']))
        self.assertEqual('dispatch', sb.plan()['action'])
        self.assertEqual(self.OLD_TAGS, sb.cycle()['tags'])
        self.assertEqual(self.OLD_STATUS, sb.cycle()['status'])

        listed = sb._tool('cycle', 'list')
        self.assertEqual(0, listed.returncode, listed.stderr)
        self.assertNotIn('coding', listed.stdout,
                         'the retired range word is nobody\'s reading any more')

    def test_a_bare_holding_row_reads_as_the_canonical_claim(self):
        """An old line's `holding` may be bare id strings. The read canonicalizes on the fly -- a
        bare string is `{'id': ..., 'since': None}` -- and every reader of the claim answers on it:
        the claim order, the derived state, the plan. The record keeps its bare shape on disk."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        state = sb.state()
        state['cycles'][0]['holding'] = [NODE]          # the bare shape an old line wrote
        sb.rewrite_state(state)

        self.assertEqual([{'id': NODE, 'since': None}], pipeline._holding_of(sb.cycle()),
                         'the bare string reads as the canonical claim row, its since unknown')
        self.assertEqual([NODE], sb.holding_ids())
        self.assertEqual('running', pipeline.cycle_derived_state(sb.cycle(), sb.dag()['nodes']),
                         'the claim reads, so the line is running, not empty-handed')
        action = sb.plan()
        self.assertEqual('dispatch', action['action'], 'the plan hands the held node out again')
        self.assertEqual([NODE], sb.cycle()['holding'],
                         'a read migrates nothing: the bare rows stay bare on disk')


class TestRemoveSidecarSweep(Base):
    """`cycle rm`'s sidecar sweep: the machine-local leftovers of a line the ledger no longer knows
    go with it -- signals, the launch papers and the route note -- and each cleanup stands behind
    its own guard, so one leftover the disk refuses never skips the rest of this line's sidecars or
    a sibling line's."""

    def _two_removable_lines(self):
        """Two unstarted lines, each with a signals directory; the first also carries a launch dir
        and a route note (what `dag rm` of held cells and a host-side machine leave behind)."""
        sb = self.make()
        sb.add_node(NODE, 'work one', mode='auto')
        sb.add_node(NODE2, 'work two', mode='auto')
        sb.create_cycle('c1')
        sb.create_cycle('c2')
        ledger = sb.root / '.superworker'
        signals = ledger / 'signals'
        for cycle_id in ('c1', 'c2'):
            (signals / cycle_id).mkdir(parents=True)
            (signals / cycle_id / 'note.json').write_text('{}', encoding='utf-8')
        launch = ledger / 'meta' / 'launch' / 'c1' / NODE
        launch.mkdir(parents=True)
        (launch / 'prompt.txt').write_text('/sw-conduct test\n', encoding='utf-8')
        routes = ledger / 'meta' / 'routes'
        routes.mkdir(parents=True)
        (routes / 'c1.json').write_text('{}', encoding='utf-8')
        return sb, ledger

    def test_the_sweep_takes_the_launch_papers_and_the_route_note_with_it(self):
        sb, ledger = self._two_removable_lines()

        proc = sb._tool('cycle', 'rm', 'c1')

        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn('REMOVED: cycle "c1"', proc.stdout)
        self.assertFalse((ledger / 'signals' / 'c1').exists())
        self.assertFalse((ledger / 'meta' / 'launch' / 'c1').exists(),
                         'the launch papers are machine-local leftovers of the removed line')
        self.assertFalse((ledger / 'meta' / 'routes' / 'c1.json').exists(),
                         'the route note is a leftover of a line the ledger no longer knows')

    def test_one_refused_cleanup_never_skips_the_rest(self):
        """A cleanup the disk refuses folds away: the line is still removed, its other sidecars and
        its sibling's sidecars all go, and only the refused leftover stays behind -- inert, for the
        next attempt or a hand."""
        sb, ledger = self._two_removable_lines()
        refused = ledger / 'signals' / 'c1'
        real_rmtree = shutil.rmtree

        def stuck(path, *args, **kwargs):
            if str(path) == str(refused):
                raise OSError('the disk refused this one')
            return real_rmtree(path, *args, **kwargs)

        with mock.patch.object(shutil, 'rmtree', stuck):
            proc = sb._tool('cycle', 'rm', 'c1', 'c2')

        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(['REMOVED: cycle "c1"', 'REMOVED: cycle "c2"'],
                         [line for line in proc.stdout.splitlines() if line.startswith('REMOVED')])
        self.assertEqual([], sb.state()['cycles'], 'both lines are off the book')
        self.assertTrue(refused.exists(), 'the refused leftover stays where it is')
        self.assertFalse((ledger / 'signals' / 'c2').exists(),
                         'the sibling\'s sidecars do not answer for this line\'s refusal')
        self.assertFalse((ledger / 'meta' / 'launch' / 'c1').exists(),
                         'the rest of THIS line\'s sidecars still go')
        self.assertFalse((ledger / 'meta' / 'routes' / 'c1.json').exists())


if __name__ == '__main__':
    unittest.main()
