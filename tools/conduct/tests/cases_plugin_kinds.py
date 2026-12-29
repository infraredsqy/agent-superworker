"""The widened declaration face: the three cells, the requires gate, the dedupe identity, and the
dispatch's rehearsal.

The shape comes from the upstream declaration rules (`docs/upstream-alignment.md`, the declaration
baseline): three timings (`close` / `cycle_drain` / `dispatch`) and two actions, the two axes making
exactly three legal cells -- `close+insert`, `cycle_drain+insert`, `dispatch+block`; anything else is
skipped at runtime and named by `sw doctor`. `requires` is the dependency: a declaration naming
parents is asked only while every parent is installed, usable, and on with its own switch -- a
dependency that does not hold skips the plugin silently, and a parent that is not there is never a
declaration problem (the gate's question, not the validator's). Dedupe is the node record's
`inserted_by` cell, keyed by the offer's `identity`. And `sw dispatch --dry-run` is the plugin gate's
rehearsal: the same gate question the real call asks, then the open list, and nothing opened --
deliberately distinct from the spawn drill (`DSH_CONDUCT_SPAWN_DRY_RUN`), which shapes the real
call's session half.

The lab plugins are temporary folders written per case (`cases_plugin`'s fixtures, reused here), the
same move the upstream helper makes; nothing here depends on the checkout's shipped folders.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cases_base import NODE, NODE2, STATE_MANAGE, pipeline  # noqa: E402
from cases_plugin import (BLOCK_IMPL, PluginBase, block_decl,  # noqa: E402
                          insert_decl, insert_impl)
from harness import TOOLS_DIR, _run_proc, plugins_dir, write_plugin  # noqa: E402

__all__ = ['TestTheThreeCells', 'TestTheRequiresGate', 'TestTheDispatchRehearsal',
           'TestTheDedupeIdentity']

#: The shipped `sw` entry: the doctor runs are real processes against the sandbox.
SW = TOOLS_DIR / 'bin' / 'sw.py'

#: The sentence the rehearsal answers with when a gate would refuse the real dispatch (one home,
#: `state/plancmd.py`; read here as output, not restated as an expectation of wording).
BLOCKED_SENTENCE = 'dispatch would be blocked by plugin gate(s)'

#: A gate that carries both faces and refuses at both: the rehearsal's fixture (a gate with the real
#: face alone is skipped for the rehearsal, with one WARNING -- the preview door's own case).
GATE_WITH_PREVIEW_IMPL = '''
def check(ctx):
    return 'the fixture gate says not now'


def check_preview(ctx):
    return 'the fixture gate says not now'
'''


class TestTheThreeCells(PluginBase):
    """Only the three (timing, action) cells are legal, and an illegal one is skipped + doctor red."""

    def test_the_three_legal_combos_collect_and_answer(self):
        """`close+insert`, `cycle_drain+insert` and `dispatch+block` all validate clean, and each
        one is asked at its own door -- a close offers, a drain offers, the dispatch gate blocks."""
        root = self.plugins()
        write_plugin(root, 'closer', insert_decl('closer', timing='close'), insert_impl())
        write_plugin(root, 'drainer', insert_decl('drainer', timing='cycle_drain'), insert_impl())
        write_plugin(root, 'gate', block_decl('gate'), BLOCK_IMPL)

        registry = pipeline.registry()
        self.assertEqual([], registry.validate(),
                         f'the three legal combos are not all legal: {registry.validate()}')
        self.assertEqual(['closer'], [p['name'] for p in registry.by_timing('close')])
        self.assertEqual(['drainer'], [p['name'] for p in registry.by_timing('cycle_drain')])
        self.assertEqual(['gate'], [p['name'] for p in registry.by_timing('dispatch')])

        sb = self.drained_line()
        drain_ctx = pipeline.Context(sb.root, cycle=sb.cycle(), dag=sb.dag())
        self.assertEqual(1, len(pipeline.insertions('cycle_drain', drain_ctx)),
                         'the drain plugin was not asked at its own door')

    def test_an_illegal_cell_is_skipped_at_runtime_and_named_by_the_doctor(self):
        """`close+block` is a cell nobody serves: the declaration is a `validate()` problem, the
        runtime door answers nothing, and `sw doctor` names it in red -- the human's one place to
        read why a plugin that looks installed never runs."""
        root = self.plugins()
        write_plugin(root, 'wrong', {'name': 'wrong', 'summary': 'a fixture', 'timing': 'close',
                                     'action': 'block'}, BLOCK_IMPL)

        problems = '\n'.join(pipeline.registry().validate())
        self.assertIn("'block' at 'close'", problems)
        self.assertEqual([], pipeline.registry().by_timing('close'),
                         'an illegal cell was served at runtime')
        self.assertEqual([], pipeline.gates('dispatch', pipeline.Context(
            self.drained_line().root, cycle={}, dag={})),
            'an illegal cell answered a door')

        sb = self.drained_line()
        (sb.root / '.superworker' / 'AGENTS.md').write_text('# fixture\n', encoding='utf-8')
        proc = _run_proc(sb.root, [SW, 'doctor'], check=False)
        self.assertNotEqual(0, proc.returncode, 'a red declaration did not redden the doctor')
        self.assertIn("'block' at 'close'", proc.stdout)


class TestTheRequiresGate(PluginBase):
    """`requires` is the dependency: the parent installed, usable and on is what lets the child be
    asked; anything short of that skips it silently, and absence is never a declaration problem."""

    def close_scene(self):
        """A line one ticket away from a close: the scene every gate case is asked at."""
        sb = self.make()
        sb.add_node(NODE, 'Write code A', mode='auto')
        sb.start_cycle(nodes=[NODE])
        sb.advance()['plan']
        sb.write_signal('cyc', NODE, 'completed', 'done', {'deliverable': 'x'})
        return sb

    def asked(self, sb, *names):
        """The plugins the close would hear from, as names."""
        ctx = pipeline.Context(sb.root, cycle=sb.cycle(), node_id=NODE,
                               sig=sb.read_signal('cyc', NODE), dag=sb.dag())
        offers = [offer['plugin'] for offer in pipeline.insertions('close', ctx)]
        return [name for name in offers if not names or name in names]

    def test_a_missing_parent_skips_the_plugin_and_names_no_problem(self):
        """The parent the declaration names is not installed: the close hears nothing from the
        child -- and `validate()` stays green, because "the parent is not here" is the runtime
        gate's question and never a shape problem."""
        root = self.plugins()
        write_plugin(root, 'scoped', insert_decl('scoped', requires=['code']),
                     insert_impl('sw-scoped'))
        sb = self.close_scene()

        self.assertEqual([], self.asked(sb, 'scoped'), 'a missing parent still let the child speak')
        self.assertEqual([], pipeline.registry().validate(),
                         'a declaration naming an uninstalled parent is not a declaration problem')

    def test_a_parent_off_at_the_chain_skips_the_plugin(self):
        """The parent is installed but its own switch reads off: the child stays silent, and
        turning the parent on lets it speak -- the one switch that silences a whole subtree."""
        root = self.plugins()
        write_plugin(root, 'kit', {
            'name': 'kit', 'summary': 'a fixture kit', 'enable_knob': 'kit_on',
            'knobs': {'kit_on': {'kind': 'switch', 'default': 'off',
                                 'summary': 'whether the kit is carried'}},
        }, 'def offer(ctx):\n    return None\n')
        write_plugin(root, 'scoped', insert_decl('scoped', requires=['kit']),
                     insert_impl('sw-scoped'))
        sb = self.close_scene()

        self.assertEqual([], self.asked(sb, 'scoped'),
                         'the parent switch off still let the child speak')
        (sb.root / '.superworker' / 'config.json').write_text('{"kit_on": "on"}', encoding='utf-8')
        self.assertEqual(['scoped'], self.asked(sb, 'scoped'),
                         'the parent on did not let its child back in')

    def test_the_whole_ancestor_chain_is_walked(self):
        """A grandparent off silences the grandchild too: the gate walks the chain transitively,
        and a mutual `requires` between two declarations (the closed-set check refuses a
        self-reference, not a pair) costs one pass, not a hang."""
        root = self.plugins()
        write_plugin(root, 'kit', {
            'name': 'kit', 'summary': 'a fixture kit', 'enable_knob': 'kit_on',
            'knobs': {'kit_on': {'kind': 'switch', 'default': 'off',
                                 'summary': 'whether the kit is carried'}},
        }, 'def offer(ctx):\n    return None\n')
        write_plugin(root, 'mid', insert_decl('mid', requires=['kit', 'scoped']),
                     'def offer(ctx):\n    return None\n')
        write_plugin(root, 'scoped', insert_decl('scoped', requires=['mid']),
                     insert_impl('sw-scoped'))
        sb = self.close_scene()

        self.assertEqual([], self.asked(sb, 'scoped'),
                         'an off grandparent let the grandchild speak through its on middle')
        (sb.root / '.superworker' / 'config.json').write_text('{"kit_on": "on"}', encoding='utf-8')
        self.assertEqual(['scoped'], self.asked(sb, 'scoped'),
                         'the chain on did not let the grandchild back in')

    def test_the_requires_cell_has_a_shape(self):
        """An empty list and a self-reference are declaration problems naming the plugin: the
        first would look dependent while depending on nothing, the second could never hold (the
        gate asks this plugin before any parent could be on)."""
        root = self.plugins()
        write_plugin(root, 'empty', insert_decl('empty', requires=[]),
                     'def offer(ctx):\n    return None\n')
        write_plugin(root, 'selfy', insert_decl('selfy', requires=['selfy']),
                     'def offer(ctx):\n    return None\n')
        write_plugin(root, 'wrong', insert_decl('wrong', requires='code'),
                     'def offer(ctx):\n    return None\n')

        problems = '\n'.join(pipeline.registry().validate())
        self.assertIn("'empty'", problems)
        self.assertIn('requires is an empty list', problems)
        self.assertIn("'selfy'", problems)
        self.assertIn('requires names itself', problems)
        self.assertIn("'wrong'", problems)
        self.assertIn('requires must be a non-empty list of plugin names', problems)


class TestTheDispatchRehearsal(PluginBase):
    """`sw dispatch --dry-run` is the plugin gate's rehearsal: the gates are asked through their
    preview faces (`plugin_host.DOORS`), the refusal stops the rehearsal with its own exit code and
    sentence, and nothing is opened -- the spawn drill is a different switch and stays one. A gate
    that ships the real face alone is skipped for the rehearsal out loud (the preview door's own
    case in `cases_plugin`), so the fixture here carries both faces."""

    def ready_to_dispatch(self):
        """A line holding one pinned cell whose prompt is on disk: what a dispatch opens."""
        sb = self.coding_line(pair=False)
        sb.advance()['plan']
        return sb

    def test_a_blocked_gate_refuses_the_rehearsal_with_the_refusal_sentence(self):
        """The rehearsal runs the dispatch gate's preview faces: refused, it prints the reasons,
        leaves with the refused dispatch's own exit code and the refusal sentence -- and nothing was
        opened. The opening word refuses with the wave: every cell line reads as one that would
        not, so the reasons below read as a refusal, not as a start."""
        sb = self.ready_to_dispatch()
        write_plugin(self.plugins(), 'gate', block_decl('gate'), GATE_WITH_PREVIEW_IMPL)
        prompt = (sb.root / '.superworker' / 'meta' / 'launch' / 'cyc' / NODE / 'prompt.txt')

        proc = self.cli(sb, 'dispatch', 'cyc', '--dry-run')

        self.assertEqual(2, proc.returncode, (proc.stdout, proc.stderr))
        self.assertIn(BLOCKED_SENTENCE, proc.stderr)
        self.assertIn('would NOT open', proc.stdout)
        self.assertNotIn('would open ', proc.stdout)
        self.assertIn('the fixture gate says not now', proc.stdout)
        self.assertIn('dry run:', proc.stdout)
        self.assertTrue(prompt.is_file(), 'the rehearsal consumed the prompt')
        self.assertEqual(['prompt.txt'], sorted(p.name for p in prompt.parent.iterdir()),
                         'the rehearsal opened a session')

    def test_a_green_rehearsal_prints_what_would_open_and_opens_nothing(self):
        """Not blocked: the rehearsal names the cell it would open and where its prompt is -- and
        no session starts and no `started` stamp lands, so the real dispatch stays a real one.

        The spawn drill (`DSH_CONDUCT_SPAWN_DRY_RUN`) is the other switch and is never set here: the
        rehearsal is a reading of the plugin gate and the open list, and its wording says so.
        """
        sb = self.ready_to_dispatch()
        self.plugins()
        prompt = (sb.root / '.superworker' / 'meta' / 'launch' / 'cyc' / NODE / 'prompt.txt')
        self.assertTrue(prompt.is_file(), 'the fixture has no prompt to open')

        proc = self.cli(sb, 'dispatch', 'cyc', '--dry-run')

        self.assertEqual(0, proc.returncode, (proc.stdout, proc.stderr))
        self.assertIn('dry run: nothing was opened, nothing was written', proc.stdout)
        self.assertIn(f'would open {NODE[:8]}', proc.stdout)
        self.assertIn('already on disk', proc.stdout)
        self.assertNotIn(BLOCKED_SENTENCE, proc.stderr)
        self.assertFalse(pipeline.started_marker(sb.root, 'cyc', NODE).is_file(),
                         'the rehearsal stamped the session as started')
        self.assertTrue(prompt.is_file(), 'the rehearsal consumed the prompt')

    def test_the_blocked_rehearsals_json_face_still_carries_the_blocked_cells(self):
        """`--json` is the rehearsal's machine face: the refusal travels as the `blocked` reasons
        it came in, beside the open list -- the wave's word lives on the printed half alone."""
        sb = self.ready_to_dispatch()
        write_plugin(self.plugins(), 'gate', block_decl('gate'), GATE_WITH_PREVIEW_IMPL)

        proc = self.cli(sb, 'dispatch', 'cyc', '--dry-run', '--json')

        self.assertEqual(2, proc.returncode, (proc.stdout, proc.stderr))
        payload = json.loads(proc.stdout)
        self.assertTrue(payload['dry_run'])
        self.assertEqual([NODE], payload['would_open'])
        self.assertEqual(['the fixture gate says not now'], payload['blocked'])


class TestTheDedupeIdentity(PluginBase):
    """Dedupe reads the node record's `inserted_by` cell: one identity, one live node."""

    def test_a_second_crossing_waits_while_the_identitys_node_is_open(self):
        """The plugin crosses twice, but its first node is still open: the second close inserts
        nothing -- the landed node's `inserted_by` cell is what the plugin's own dedupe reads."""
        sb = self.finished_head()
        write_plugin(self.plugins(), 'repeat', insert_decl('repeat'), insert_impl())

        first = sb.settle(NODE)

        self.assertTrue(first.get('insertions'), 'the first crossing inserted nothing')
        made = first['inserted_node']
        self.assertEqual('sw-fixture', sb.dag()['nodes'][made].get('inserted_by'),
                         'the offer\'s identity is not the cell the record landed')
        # the line goes on: NODE2 is claimed by hand, closes with the plugin still asked, and its
        # own node open on the graph
        sb.hold(NODE2)
        sb.write_signal('cyc', NODE2, 'completed', 'done', {'deliverable': 'x'})
        second = sb.settle(NODE2)

        self.assertEqual('settle', second['action'], second)
        self.assertFalse(second.get('insertions'),
                         'a second crossing inserted while the first node is still open')
        self.assertEqual(3, len(sb.dag()['nodes']), 'the graph grew past one node per identity')
