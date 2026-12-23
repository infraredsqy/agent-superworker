"""`state-manage.py dispatch <cycle>`: open the sessions of the cells a line holds.

Why the verb exists (and what it must NOT do): `sw settle <node>` records one node's end and
`sw advance` claims the free slots, lands each cell's material and opens it -- but the worker that
settled its node still has to commit and push its own work, and the next session boots in the SAME
worktree and pulls on its first line. So starting a session is a verb of its own, run after the push:

    sw settle <node> --json        record the node's end
    git commit … && git push       the worker's own work
    dispatch <cycle>               open the sessions of the cells in hand

The cases here pin the whole contract of that verb: it dispatches, it refuses (five shapes, each with
a line on stderr), it resolves `--project`, and it touches nothing but the session it starts.

`DSH_CONDUCT_SPAWN_DRY_RUN=1` is held by the harness around every dispatch (`Sandbox.dispatch`): the
spawn call is made and reported, and no session (and no network) is involved. The drill switch is
honoured inside `spawn_session`, which is the seam every spawn call goes through.
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cases_base import NODE, NODE2, Base, pipeline  # noqa: E402
from harness import Sandbox, run_state_manage  # noqa: E402
from harness_env import SPAWN_DRY_RUN  # noqa: E402

__all__ = ['TestDispatchVerb', 'TestAdvanceFailureIsolation', 'TestDrillSwitchReading']


def same_path(left: str, right: str) -> bool:
    """Is `left` in `right`, as a path? `Path.cwd()` and the sandbox's own root can differ in case.

    The sandbox hands the tools an absolute temp path; the tools that resolve from `os.getcwd()`
    report whatever the OS calls that directory back. Same file, occasionally different spelling.
    """
    return os.path.normcase(left) in os.path.normcase(right)


class TestDispatchVerb(Base):
    """`dispatch <cycle>` -- one call, and the only thing it does is start that session."""

    def pinned(self, cli=False):
        """A cycle holding NODE, with the prompt file already on disk (what `advance` writes)."""
        sb = self.ready_sandbox(cli=cli)
        receipt = sb.advance()
        self.assertEqual('dispatch', receipt['plan']['action'])
        return sb, receipt['plan']

    # ── it dispatches ────────────────────────────────────────────────────────
    def test_it_starts_the_session_for_the_node_the_cycle_holds(self):
        for cli in (False, True):
            with self.subTest(cli=cli):
                sb, action = self.pinned(cli=cli)

                proc = sb.dispatch(cli=cli)

                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertTrue(same_path(action['prompt'], proc.stdout),
                                'the spawner line must name the prompt it used')
                self.assertTrue(os.path.exists(action['prompt']),
                                'a dry run must keep the launch dir: that file is what a human retries')

    def test_json_reports_the_cycle_the_node_and_the_spawn_line(self):
        sb, action = self.pinned()

        proc = sb.dispatch(as_json=True)

        self.assertEqual(0, proc.returncode, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual({'action', 'cycle', 'nodes', 'spawned', 'skipped'}, set(payload))
        self.assertEqual('dispatch', payload['action'])
        self.assertEqual('cyc', payload['cycle'])
        self.assertEqual([NODE], payload['nodes'])
        self.assertTrue(payload['spawned'])
        self.assertTrue(same_path(action['prompt'], payload['spawned'][0]))

    def test_it_touches_nothing_but_the_spawn(self):
        """It reads the ledger to find the node, and starts a session. No status, no path, no
        `holding`, no prompt rewrite -- a dispatch that wrote state would be a second close."""
        sb, _action = self.pinned()
        before = sb.tree_hashes()

        proc = sb.dispatch()

        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(before, sb.tree_hashes(), 'dispatch changed the project')
        self.assertEqual(NODE, sb.current_node(), 'dispatch moved the pointer')
        self.assertEqual([], sb.path(), 'dispatch wrote a path step')

    # ── it refuses, loudly ───────────────────────────────────────────────────
    def test_a_cycle_with_no_node_in_hand_refuses(self):
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.create_cycle()                                  # created, but nothing is claimed

        proc = sb.dispatch(check=False)

        self.assertNotEqual(0, proc.returncode)
        self.assertIn('holding no node', proc.stderr)
        self.assertIn('sw advance --cycle cyc --json', proc.stderr)   # names the call that fixes it

    def test_a_missing_prompt_names_the_path_and_the_call_that_writes_it(self):
        sb = self.ready_sandbox()                          # claimed, but `advance` never ran
        proc = sb.dispatch(check=False)

        self.assertNotEqual(0, proc.returncode)
        self.assertIn('no prompt file', proc.stderr)
        self.assertIn(NODE[:8], proc.stderr)
        self.assertIn('sw advance --cycle cyc --json', proc.stderr)

    def test_an_unknown_cycle_refuses_and_names_the_project(self):
        sb = self.ready_sandbox()

        proc = sb.dispatch(cycle_id='nope', check=False)

        self.assertNotEqual(0, proc.returncode)
        self.assertIn("no cycle named 'nope'", proc.stderr)
        self.assertIn('.superworker', proc.stderr)        # which ledger was consulted

    # ── it resolves the project like every other verb ────────────────────────
    def test_project_names_the_ledger_when_the_cwd_is_somewhere_else(self):
        """`--project` beats the cwd: the child process runs in an unrelated project."""
        sb, action = self.pinned()
        elsewhere = self.make()

        proc = run_state_manage(elsewhere.root, 'dispatch', 'cyc', '--project', str(sb.root))

        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertTrue(same_path(action['prompt'], proc.stdout))
        self.assertFalse((elsewhere.root / '.superworker' / 'meta').exists(),
                         'the other project was touched')
        self.assertIsNone(elsewhere.state(), 'the cwd project grew a ledger of its own')

    def test_the_refusal_of_a_project_that_has_no_such_cycle_names_it(self):
        sb, _action = self.pinned()
        elsewhere = self.make()

        proc = run_state_manage(elsewhere.root, 'dispatch', 'cyc', '--project', str(sb.root),
                                check=False)
        other = run_state_manage(elsewhere.root, 'dispatch', 'cyc', check=False)

        self.assertEqual(0, proc.returncode, proc.stderr)      # `--project` finds sb's cycle
        self.assertNotEqual(0, other.returncode)               # the cwd project has no such cycle
        self.assertIn("no cycle named 'cyc'", other.stderr)

    # ── the line policy names a spawner ──────────────────────────────────────
    # `config set spawner dsh|zcode --cycle <cycle>` records the decision on the line: the spawn
    # call reads it, over this machine's environment variable and the host's own guess, yielding to
    # a one-off `--spawner`. The machine-independent assertions lean on "who alone can produce this
    # name": with the environment saying zcode, a `dsh` in argv can only come from the line policy,
    # and a path can only come from the flag.

    def test_a_line_policy_beats_the_machine_setting(self):
        for cli in (False, True):
            with self.subTest(cli=cli):
                sb, _action = self.pinned(cli=cli)
                # `config` always runs as the real process (the in-process harness restates only
                # the verbs the pipeline drives); the two rails under test are the spawn calls.
                sb.set_policy('cyc', 'spawner', 'dsh')

                with mock.patch.dict(os.environ, {'DSH_CONDUCT_SPAWNER': 'zcode'}):
                    receipt, proc = sb.advance_cli()

                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertIn('dsh-spawn.ps1', receipt['spawned'][0],
                              'the line policy must name the spawner the argv uses')

    def test_without_a_policy_the_machine_setting_answers(self):
        for cli in (False, True):
            with self.subTest(cli=cli):
                sb, _action = self.pinned(cli=cli)

                with mock.patch.dict(os.environ, {'DSH_CONDUCT_SPAWNER': 'zcode'}):
                    receipt, proc = sb.advance_cli()

                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertIn('zcode-spawn.ps1', receipt['spawned'][0],
                              'a line that named no policy changes nothing')

    def test_off_returns_the_answer_to_the_machine_setting(self):
        sb, _action = self.pinned()
        sb.set_policy('cyc', 'spawner', 'dsh')
        sb.config('unset', 'spawner', cycle='cyc')

        with mock.patch.dict(os.environ, {'DSH_CONDUCT_SPAWNER': 'zcode'}):
            receipt, proc = sb.advance_cli()

        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn('zcode-spawn.ps1', receipt['spawned'][0],
                      'unset drops the entry, so the machine setting answers again')

    def test_a_per_call_flag_beats_the_line_policy(self):
        sb, _action = self.pinned()
        sb.set_policy('cyc', 'spawner', 'dsh')
        flag_spawner = sb.root / 'fake-spawner.ps1'

        with mock.patch.dict(os.environ, {'DSH_CONDUCT_SPAWNER': 'zcode'}):
            proc = sb.dispatch(spawner=flag_spawner)

        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn('fake-spawner.ps1', proc.stdout,
                      'only the flag can put a path in that argv')

    def test_an_out_of_table_word_refuses(self):
        sb, _action = self.pinned()

        refused = sb.set_policy('cyc', 'spawner', 'claude', check=False)

        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("'dsh', 'zcode'", refused.stderr,
                      'the refusal names the words the policy takes')

    def test_the_advance_call_names_the_line_policy_spawner_too(self):
        """`advance`'s own spawn is the same spawn call as `dispatch`: the line policy reaches it
        too."""
        sb = self.ready_sandbox()
        sb.set_policy('cyc', 'spawner', 'dsh')

        with mock.patch.dict(os.environ, {'DSH_CONDUCT_SPAWNER': 'zcode'}):
            receipt, proc = sb.advance_cli()

        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn('dsh-spawn.ps1', receipt['spawned'][0],
                      'the machine setting said zcode; only the line policy can answer dsh')


FAILING_SPAWNER = "[Console]::Error.WriteLine('the opener refused'); exit 1\n"


class TestDrillSwitchReading(unittest.TestCase):
    """`DSH_CONDUCT_SPAWN_DRY_RUN` reads like every other switch: trimmed first, a blank value is
    no value at all (the switch says nothing, so the default answers -- off), then `0` / `false` /
    `False` are off and the rest is on. A padded injection an outer script leaves behind no longer
    turns a plain run into a drill, and an on-word still is one with whitespace around it.

    Every reading runs against its own sandbox: a real spawn consumes the cell (the stamp lands,
    the prompt goes), so the next value must not inherit it."""

    def _one_cell(self):
        sb = Sandbox()
        self.addCleanup(sb.close)
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        prompt = (sb.root / '.superworker' / 'meta' / 'launch' / 'cyc' / NODE / 'prompt.txt')
        prompt.parent.mkdir(parents=True, exist_ok=True)
        prompt.write_text('/sw-conduct test\n', encoding='utf-8')
        return sb

    def _read(self, value):
        """One `dispatch_cells` with the switch left to the environment (`dry_run=None`)."""
        sb = self._one_cell()
        calls = []

        def record(project, cycle_id, prompt_file, dry_run=False, spawner=None):
            calls.append(dry_run)
            return 'spawned: session session-stub (node session)'

        env = {} if value is None else {SPAWN_DRY_RUN: value}
        with mock.patch.dict(os.environ, env):
            if value is None:
                os.environ.pop(SPAWN_DRY_RUN, None)
            with mock.patch.object(pipeline.writer, 'spawn_session', record):
                receipt = pipeline.dispatch_cells(sb.root, 'cyc')
        return calls, receipt

    def test_the_switch_reads_trimmed_blank_as_off_and_off_words_stay_off(self):
        for value in (' 0 ', '   ', '\t0\n', ' false ', None):
            with self.subTest(value=repr(value)):
                calls, receipt = self._read(value)
                self.assertEqual([False], calls,
                                 f'{value!r} is the switch saying nothing or an off word')
                self.assertNotIn('failures', receipt)

    def test_an_on_word_is_still_on_with_whitespace_around_it(self):
        for value in ('1', '  1  ', '\ttrue', 'True '):
            with self.subTest(value=repr(value)):
                calls, _receipt = self._read(value)
                self.assertEqual([True], calls, f'{value!r} states the drill')


class TestAdvanceFailureIsolation(Base):
    """`advance`'s session wave, one cell at a time: a cell the opener refuses is that cell's
    answer, and its ready siblings still open.

    Every case here drives a stand-in spawner that refuses (or refuses once), on the rail that has
    taken the drill switch back out -- no real session and no host spawner is ever reached.
    """

    def _two_cells(self):
        """A line at width 2 with both cells claimed and their prompts landed (the drill)."""
        sb = self.make()
        sb.add_node(NODE, 'first cell', mode='auto')
        sb.add_node(NODE2, 'second cell', mode='auto')
        sb.start_cycle(parallel=2)
        receipt = sb.advance()
        self.assertEqual('dispatch', receipt['plan']['action'])
        self.assertNotIn('failures', receipt,
                         'the absence of failures is the shape a clean wave leaves')
        return sb

    def test_one_refusal_does_not_abort_its_ready_sibling(self):
        """One host's refusal is that cell's row in `failures` -- the sibling opens, the wave does
        not die, and the receipt carries both."""
        sb = self._two_cells()
        counter = sb.root / 'spawn-counter.txt'
        spawner = sb.fake_spawner(name='half.ps1', body=(
            "$n = 0\n"
            f"if (Test-Path '{counter.as_posix()}') "
            f"{{ $n = [int](Get-Content '{counter.as_posix()}') }}\n"
            "$n++\n"
            f"Set-Content -Path '{counter.as_posix()}' -Value $n\n"
            "if ($n -eq 1) { [Console]::Error.WriteLine('the opener refused the first cell'); "
            "exit 1 }\n"
            "Write-Output 'spawned: session session-stub (node session)'\n"))

        receipt = sb.advance(spawner=spawner, dry_run=False)

        self.assertEqual(1, len(receipt['spawned']),
                         'the refused first cell did not keep its sibling from opening')
        launch = sb.root / '.superworker' / 'meta' / 'launch' / 'cyc'
        self.assertFalse((launch / NODE2 / 'prompt.txt').exists(),
                         'the sibling opened: a successful spawn takes the prompt away')
        self.assertTrue((launch / NODE2 / 'started').is_file(),
                        'the sibling opened: its `started` stamp is the landing point')
        self.assertTrue((launch / NODE / 'prompt.txt').is_file(),
                        'the refused cell keeps its prompt: that is what a human retries')
        self.assertEqual(1, len(receipt['failures']))
        self.assertEqual(NODE, receipt['failures'][0]['node_id'])
        self.assertIn('the opener refused the first cell', receipt['failures'][0]['error'])

    def test_all_failed_answers_the_ran_but_failed_tier_with_failed_lines(self):
        """Every cell refused and none opened: the word ran and failed, so the exit is the
        "ran but failed" tier (1), and each refused cell carries its own `FAILED:` line on the
        text face -- beside the skipped lines, before the plan."""
        sb = self._two_cells()
        failing = sb.fake_spawner(name='failing.ps1', body=FAILING_SPAWNER)

        proc = sb._spawn_proc(['advance', '--cycle', 'cyc'], spawner=failing,
                              dry_run=False, check=False)

        self.assertEqual(1, proc.returncode, proc.stdout)
        self.assertEqual(2, proc.stdout.count('FAILED: '), 'one line per refused cell')
        self.assertIn(f'FAILED: {NODE[:8]}', proc.stdout)
        self.assertIn('the opener refused', proc.stdout)

    def test_the_json_receipt_carries_the_failures_array(self):
        """The JSON receipt names the refused cells in `failures`, and the same tier answers."""
        sb = self._two_cells()
        failing = sb.fake_spawner(name='failing-json.ps1', body=FAILING_SPAWNER)

        receipt, proc = sb.advance_cli(spawner=failing, dry_run=False, check=False)

        self.assertEqual(1, proc.returncode, proc.stdout)
        self.assertEqual([], receipt['spawned'])
        self.assertEqual([NODE, NODE2], [f['node_id'] for f in receipt['failures']])

    def test_dispatch_reports_the_cells_its_spawner_refused(self):
        """`dispatch` rides the same wave: the refused cells print their `FAILED:` lines, and a
        dispatch that started nothing answers with the session tier (3) it always did."""
        sb = self._two_cells()
        failing = sb.fake_spawner(name='failing-dispatch.ps1', body=FAILING_SPAWNER)

        proc = sb._spawn_proc(['dispatch', 'cyc'], spawner=failing, dry_run=False, check=False)

        self.assertEqual(3, proc.returncode, proc.stdout)
        self.assertIn(f'FAILED: {NODE[:8]}', proc.stdout)
        self.assertIn('refused every cell', proc.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
