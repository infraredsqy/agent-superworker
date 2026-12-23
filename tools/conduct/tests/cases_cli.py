"""The shipped CLI driven as real processes, plus the failures an unattended run cannot recover from.

Every case here builds a throwaway project in a temp dir and runs the real `state-manage.py` against
it: the flag spelling, the rendering and the exit code are the subject, so nothing here can be
answered in-process. `conduct_pipeline.py`'s own entries are in `cases_cli_entries.py`; the spawner
scripts as real processes are in `cases_spawn_shell.py`.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cases_base import Base, NODE, NODE2, pipeline  # noqa: E402
from harness import (  # noqa: E402
    STATE_MANAGE, WorkerSession, finish_node, patched, run_argv,
    _dag_hook as harness_dag_hook,
)

__all__ = ['TestCLIEntryPoints', 'TestRobustness']


class TestCLIEntryPoints(Base):
    """Tests whose subject is the shipped CLI itself: real processes, no shortcuts."""

    def test_plan_reads_and_advance_writes(self):
        """`plan` is read-only over the same decision; `advance` is what carries it out."""
        sb = self.make(cli=True)
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()

        planned = self.cli(sb, 'plan', '--json')
        self.assertEqual(planned.returncode, 0, planned.stderr)
        self.assertEqual(json.loads(planned.stdout)['action'], 'dispatch')
        self.assertIsNone(sb.read_signal('cyc', NODE), 'the plan wrote a signal')

        receipt, applied = sb.advance_cli()
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertEqual(receipt['plan']['node_id'], NODE)
        self.assertEqual(sb.current_node(), NODE)

    def test_settle_takes_no_decision_flags(self):
        """A settle records one node's end, and the plan decides the line: the old decision flags are
        refused by the parser, before anything is written.

        Driven as processes, since the flags are the subject: an argument the tool does not have is
        an argument the caller must not believe it passed.
        """
        sb = self.make(cli=True)
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        waiting = finish_node(sb)

        for gone in (['--verdict', 'x'], ['--continue'], ['--stop'], ['--note', 'x']):
            refused = self.cli(sb, 'settle', waiting['node_id'], '--json', *gone)
            self.assertNotEqual(refused.returncode, 0, f'{gone} was accepted')
            self.assertIn('unrecognized arguments', refused.stderr)
            self.assertEqual(sb.path(), [])               # every refusal closed nothing

        settled = json.loads(self.cli(sb, 'settle', waiting['node_id'], '--json').stdout)
        self.assertEqual(settled['action'], 'settle')
        self.assertNotIn('parked', settled, 'the settle carried the old park flag')
        self.assertEqual('the graph has no ready node left', settled['note'],
                         'the round ended on the ready set, and the note says so')
        self.assertNotIn('status', sb.cycle(), 'the record carries no status word')
        self.assertIsNone(sb.current_node())

    def test_hold_and_cycle_close_are_the_two_state_commands(self):
        """The CLI surface that claims a node and then closes it: `hold`, `cycle close`.

        Driven as processes: these two verbs are what `conduct_pipeline` itself runs, so their spelling
        is the pipeline's contract with the machine. Claiming is its own word -- not a verb of the
        line group -- because taking work is an act on the node, not on the line.
        """
        sb = self.make(cli=True)
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.create_cycle('cyc')
        self.assertIsNone(sb.current_node())

        pinned = self.cli(sb, 'hold', NODE, '--cycle', 'cyc')
        self.assertEqual(pinned.returncode, 0, pinned.stderr)
        self.assertEqual(sb.current_node(), NODE)
        self.assertTrue(sb.cycle()['holding'][0]['since'])

        closed = self.cli(sb, 'cycle', 'close', 'cyc', NODE, '--result', 'completed')
        self.assertEqual(closed.returncode, 0, closed.stderr)
        self.assertIsNone(sb.current_node())
        step = sb.path()[0]
        self.assertEqual(step['node'], NODE)
        self.assertEqual(step['result'], 'completed')

    def test_the_rendered_output_says_what_the_action_is(self):
        """The human-facing rendering is what a session reads when it is not using --json."""
        sb = self.make(cli=True)
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        proc = self.cli(sb, 'plan')
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('action: dispatch', proc.stdout)
        self.assertIn(NODE, proc.stdout)

    def test_the_rendered_ask_names_the_way_on(self):
        """A question with no visible answer is a dead end: the way on lives in `hint`, so the
        rendering has to print it -- the reader who is not using `--json` is the one who needs it.

        A line holding nothing with no default-line pointer is asked about, and a bare plan says so
        and names the line: naming it (`--cycle`) is what makes the plan say why it stands still.
        (A pointed line answers a bare call by itself -- that is what the pointer is for -- so the
        pointerless shape is what this ask looks like: an old record, or a hand-cleared one.)
        """
        sb = self.make(cli=True)
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        waiting = finish_node(sb)
        settled = self.cli(sb, 'settle', waiting['node_id'])
        self.assertEqual(settled.returncode, 0, settled.stderr)
        state = sb.state()
        state.pop('current', None)
        sb.rewrite_state(state)

        proc = self.cli(sb, 'plan')

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('action: ask_user', proc.stdout)
        self.assertIn('no cycle is running', proc.stdout)
        self.assertIn('advance --cycle cyc', proc.stdout)

    def test_the_rendered_output_carries_what_needs_a_human(self):
        """The `attention` list has to survive the non-`--json` path too.

        A session that reads the rendering instead of the JSON would otherwise be back to the bug
        this list was added to fix: a node parked, stated nowhere it can see. The stop package is
        where the loose ends ride, so the close is what is driven here.
        """
        sb = self.make(cli=True)
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        WorkerSession(sb, fail_nodes={NODE}).work(sb.advance()['plan'])
        waiting = sb.plan_cli()[0]
        self.assertEqual(waiting['action'], 'wait')

        proc = self.cli(sb, 'settle', waiting['node_id'])

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('attention: node_shelved', proc.stdout)
        self.assertIn('revive', proc.stdout)

    def test_the_reading_commands_report_the_node_in_hand(self):
        """`cycle current` / `cycle show` are how a human looks at a run.

        `cycle show` must answer before the node has reported anything: the cycle pins the node when
        the step OPENS, so the reading is available from the start.
        """
        sb = self.make(cli=True)
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        current = self.cli(sb, 'cycle', 'current')
        self.assertEqual(current.returncode, 0, current.stderr)
        self.assertIn(NODE, current.stdout)
        self.assertIn('Steps walked: 0', current.stdout)

        shown = self.cli(sb, 'cycle', 'show', 'cyc', NODE)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn(NODE, shown.stdout)
        self.assertIn('signal: (none)', shown.stdout)

        sb.write_signal('cyc', NODE, 'completed', 'done')
        after = self.cli(sb, 'cycle', 'show', 'cyc', NODE)
        self.assertIn('signal: completed', after.stdout)

    def test_the_line_readings_carry_the_derived_state(self):
        """`cycle list` / `cycle current` print each line's derived state.

        Whether a line moves by itself is the one fact a human needs before deciding who takes the
        next node, and both readings must answer it -- especially for a waiting line, which is
        exactly the one a handoff decision is about. The state word is derived (`running` /
        `waiting` / `paused` / `archived` / `idle`), never stored: the same line reads `running` in
        its hand and `waiting` behind its gate.
        """
        sb = self.make(cli=True)
        sb.add_node(NODE, 'UI design', mode='checkpoint')
        sb.add_node(NODE2, 'carry on', mode='auto', deps=[NODE])
        sb.start_cycle(nodes=[NODE, NODE2])

        listed = self.cli(sb, 'cycle', 'list')
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertIn('running', listed.stdout)

        current = self.cli(sb, 'cycle', 'current')
        self.assertIn('[running]', current.stdout)
        self.assertNotIn('kind:', current.stdout,
                         'the kind is retired: no reading spells it any more')

        waiting = finish_node(sb)
        settled = self.cli(sb, 'settle', waiting['node_id'])
        self.assertEqual(settled.returncode, 0, settled.stderr)

        held_back = self.cli(sb, 'cycle', 'current')
        self.assertIn('[waiting]', held_back.stdout)
        listed_again = self.cli(sb, 'cycle', 'list')
        self.assertIn('waiting', listed_again.stdout)

    def test_cycle_list_reads_the_node_column_by_who_is_held(self):
        """The Node column is the holding read: an empty hand reads `-`, one held node its short
        id, several `id+N` -- the reading a reader scans for "who is on this". Pinned by those
        handles; the sentence around them stays free."""
        sb = self.make(cli=True)
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.add_node(NODE2, 'carry on', mode='auto')
        sb.add_node('n3', 'one more', mode='auto')

        sb.create_cycle('empty')
        sb.create_cycle('solo')
        pinned = self.cli(sb, 'hold', NODE, '--cycle', 'solo')
        self.assertEqual(pinned.returncode, 0, pinned.stderr)
        sb.create_cycle('wide')
        for node in (NODE2, 'n3'):
            pinned = self.cli(sb, 'hold', node, '--cycle', 'wide')
            self.assertEqual(pinned.returncode, 0, pinned.stderr)

        listed = self.cli(sb, 'cycle', 'list')
        self.assertEqual(listed.returncode, 0, listed.stderr)
        rows = {}
        for line in listed.stdout.splitlines()[2:]:      # the header and its rule line
            cells = line.split()
            if cells:
                rows[cells[0]] = cells[-1]
        self.assertEqual('-', rows.get('empty'), 'an empty hand does not read -')
        self.assertEqual(NODE[:8], rows.get('solo'), 'a single hold does not read its short id')
        self.assertEqual(f'{NODE2[:8]}+1', rows.get('wide'), 'several holds do not read id+N')

    def test_the_retired_kind_flag_is_a_usage_refusal(self):
        """`--kind` is gone from the two set-up words: a line that still names it is a usage
        refusal naming the flag, and no line stands behind it."""
        sb = self.make(cli=True)
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.add_node(NODE2, 'carry on', mode='auto')

        refused = self.cli(sb, 'cycle', 'start', 'cyc', '--title', 't',
                           '--nodes', f'{NODE},{NODE2}', '--kind=bogus')
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn('--kind', refused.stderr, 'the refusal names the flag it refused')
        self.assertEqual([], (sb.state() or {'cycles': []})['cycles'],
                         'a refused start leaves no line behind')

        created = self.cli(sb, 'cycle', 'create', 'cyc', '--kind', 'art')
        self.assertNotEqual(created.returncode, 0)
        self.assertIn('--kind', created.stderr)
        self.assertEqual([], (sb.state() or {'cycles': []})['cycles'],
                          'a refused create leaves no line behind')

    def test_plan_help_documents_the_surface(self):
        proc = run_argv([STATE_MANAGE, 'plan', '--help'], check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for flag in ('--cycle', '--after', '--json', '--project'):
            self.assertIn(flag, proc.stdout)
        for gone in ('--record', '--theme-verdict', '--decision-mode', '--verdict', '--round',
                     '--stage', '--launch-mode', '--continue', '--stop', '--spawn', '--note'):
            self.assertNotIn(gone, proc.stdout)
        # The contract body at the tail (the one source is `conduct_pipeline.ACTIONS`): it hangs off
        # the moment help is printed, so this reading pins both "help still carries it" and "the
        # short `-h` flag reached the same action".
        self.assertIn('the full set of actions', proc.stdout)
        self.assertIn('Invariant:', proc.stdout)

    def test_plan_short_help_carries_the_contract_too(self):
        """`-h` and `--help` are the same action: the short one carries the contract body too."""
        proc = run_argv([STATE_MANAGE, 'plan', '-h'], check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('the full set of actions', proc.stdout)


class TestRobustness(Base):
    """The failures an unattended run cannot recover from have to be loud and bounded."""

    def test_a_hung_child_fails_instead_of_blocking_forever(self):
        """No command may wait without a bound; a hung child is unrecoverable overnight.

        The bound is lowered to a few milliseconds for the test, so the child never actually gets
        to hang: what is under test is that `_run` enforces whatever `CMD_TIMEOUT` says, not that
        the shipped number is 120.
        """
        sb = self.make()
        old = pipeline.CMD_TIMEOUT
        pipeline.CMD_TIMEOUT = 0.05
        self.addCleanup(setattr, pipeline, 'CMD_TIMEOUT', old)
        started = time.perf_counter()
        with self.assertRaises(RuntimeError) as caught:
            pipeline._run([sys.executable, '-c', 'import time; time.sleep(30)'], sb.root)
        self.assertLess(time.perf_counter() - started, 10)
        self.assertIn('did not finish within 0.05s', str(caught.exception))

    def test_a_half_applied_action_says_so(self):
        """A command failing midway leaves the state half-applied; the error must say so.

        The closing call is the action with several commands in it (close the node, mark it in the
        DAG, park the cycle or pin the next node), so it is where a mid-way failure is reachable at
        all -- and the message has to say how far it got. The settle is the whole round behind one
        rollback (`_applied_transaction`), so the same failure also proves the other half: the
        records go back byte for byte, no half record left behind.
        """
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        sb.advance()                                         # claim, material, session (drill)
        sb.write_signal('cyc', NODE, 'completed', 'done', {'deliverable': 'x'})

        # Drive the close with the sandbox's own command runner, so the commands under test are the
        # real ones but no process is started per command.
        failure = {'on': None, 'n': 0}

        def exploding(cmd, cwd):
            failure['n'] += 1
            if failure['n'] == failure['on']:
                raise RuntimeError('command failed: boom')
            return sb._run_tool_command(cmd, cwd)

        with harness_dag_hook(sb.root), patched(pipeline, '_run', exploding):
            failure['on'], failure['n'] = 2, 0     # `cycle close` landed; the DAG mark blew up
            before = sb.tree_hashes()
            with self.assertRaises(RuntimeError) as caught:
                pipeline.settle(sb.root, 'cyc', NODE)
        self.assertIn('command failed', str(caught.exception))
        self.assertIn('already ran', str(caught.exception))
        self.assertIn('half-applied', str(caught.exception))
        self.assertEqual(before, sb.tree_hashes(),
                         'the rollback put both records back by their bytes')

    def test_a_rollback_that_cannot_finish_travels_as_the_aggregate(self):
        """A rollback step that fails does not stop the rest of the round, and the error that
        travels names every failed step -- with the round's own error as its cause. A disk failure
        of the rollback must never take the place of the reason the transaction rolled back."""
        from cases_insertion import SECOND_SOURCE_IMPL, second_source_decl
        from harness import plugins_dir, write_plugin

        def broken_spec(project, node_id, spec):
            raise OSError('the spec write refused')

        def stuck_rmdir(directory, attempts=4):
            raise OSError(f'stuck: {directory}')

        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        sb.advance()                                         # claim, material (the drill)
        sb.write_signal('cyc', NODE, 'completed', 'done', {'deliverable': 'x'})
        ran = []

        def recording(cmd, cwd):
            ran.append(' '.join(str(c) for c in cmd))
            return sb._run_tool_command(cmd, cwd)

        ledger = sb.root / '.superworker'
        with plugins_dir(sb.root / 'plugins'):
            write_plugin(sb.root / 'plugins', 'second', second_source_decl(),
                         SECOND_SOURCE_IMPL)
            with harness_dag_hook(sb.root), patched(pipeline, '_run', recording), \
                    patched(pipeline.insertion, 'write_spec', broken_spec), \
                    patched(pipeline.writer, '_rmdir_with_retry', stuck_rmdir):
                before_state = (ledger / 'state.json').read_bytes()
                before_ideas = (ledger / 'ideas.json').read_bytes()
                with self.assertRaises(RuntimeError) as caught:
                    pipeline.settle(sb.root, 'cyc', NODE)
        self.assertIn('rollback did not finish cleanly', str(caught.exception))
        self.assertIn('discard', str(caught.exception), 'the failed step is named')
        self.assertIn('stuck:', str(caught.exception))
        # The chain reaches the landing: `apply` wraps a mid-way failure as "half-applied", and
        # that wrapper -- the reason the round rolled back -- is the aggregate's cause.
        cause = caught.exception.__cause__
        self.assertIn('is on the graph', str(cause))
        self.assertIn('half-applied', str(cause))
        self.assertEqual(before_state, (ledger / 'state.json').read_bytes(),
                         'the steps that could run still put the records back')
        self.assertEqual(before_ideas, (ledger / 'ideas.json').read_bytes())
        self.assertTrue(any('cycle add cyc' in line for line in ran),
                        'the recovery coloring ran for the landed node')

    def test_the_recovery_coloring_fails_into_a_warning_and_never_masks_the_landing(self):
        """A recovery coloring that throws folds into one WARNING line on stderr; the landing's own
        error is the one that raises -- a recovery must never replace the failure it was recovering
        from."""
        import contextlib
        import io
        from cases_insertion import SECOND_SOURCE_IMPL, second_source_decl
        from harness import plugins_dir, write_plugin

        def broken_spec(project, node_id, spec):
            raise OSError('the spec write refused')

        def broken_color(project, action, node_id):
            raise RuntimeError('the coloring refused')

        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        sb.advance()
        sb.write_signal('cyc', NODE, 'completed', 'done', {'deliverable': 'x'})
        ledger = sb.root / '.superworker'
        with plugins_dir(sb.root / 'plugins'):
            write_plugin(sb.root / 'plugins', 'second', second_source_decl(),
                         SECOND_SOURCE_IMPL)
            with harness_dag_hook(sb.root), patched(pipeline, '_run', sb._run_tool_command), \
                    patched(pipeline.insertion, 'write_spec', broken_spec), \
                    patched(pipeline.writer, '_color_insertion', broken_color):
                before_state = (ledger / 'state.json').read_bytes()
                before_ideas = (ledger / 'ideas.json').read_bytes()
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    with self.assertRaises(RuntimeError) as caught:
                        pipeline.settle(sb.root, 'cyc', NODE)
        self.assertIn('WARNING: coloring landed node', stderr.getvalue())
        self.assertIn('the coloring refused', stderr.getvalue())
        self.assertIn('the spec write refused', str(caught.exception),
                      'the landing\'s error is the one that raises')
        self.assertIsInstance(caught.exception.__cause__,
                              pipeline.insertion.HalfLandedInsertion,
                              'the landing is what the half-applied wrapper carries')
        self.assertEqual(before_state, (ledger / 'state.json').read_bytes())
        self.assertEqual(before_ideas, (ledger / 'ideas.json').read_bytes())
