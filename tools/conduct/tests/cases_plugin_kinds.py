"""The widened declaration face: the three cells, the type subscription, the dedupe identity, and
the dispatch's rehearsal.

The shape comes from the upstream declaration rules (`docs/upstream-alignment.md`, the declaration
baseline): three timings (`close` / `cycle_drain` / `dispatch`) and two actions, the two axes making
exactly three legal cells -- `close+insert`, `cycle_drain+insert`, `dispatch+block`; anything else is
skipped at runtime and named by `sw doctor`. `applies_to` is the type subscription: a declaration
naming it is asked only on a line whose `kind` is one of its words (there is deliberately no `all` --
the declaration without the cell is the asked-everywhere one). Dedupe is the node record's
`inserted_by` cell, keyed by the offer's `identity`. And `sw dispatch --dry-run` is the plugin gate's
rehearsal: the same gate question the real call asks, then the open list, and nothing opened --
deliberately distinct from the spawn drill (`DSH_CONDUCT_SPAWN_DRY_RUN`), which shapes the real
call's session half.

The lab plugins are temporary folders written per case (`cases_plugin`'s fixtures, reused here), the
same move the upstream helper makes; nothing here depends on the checkout's shipped folders.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cases_base import NODE, NODE2, STATE_MANAGE, pipeline  # noqa: E402
from cases_plugin import (BLOCK_IMPL, PluginBase, block_decl,  # noqa: E402
                          insert_decl, insert_impl)
from harness import TOOLS_DIR, _run_proc, plugins_dir, write_plugin  # noqa: E402

__all__ = ['TestTheThreeCells', 'TestTheTypeSubscription', 'TestTheDispatchRehearsal',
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


class TestTheTypeSubscription(PluginBase):
    """`applies_to` is the type subscription: asked on a line whose kind is named, asked everywhere
    without the cell, and never on a `none` line."""

    def an_art_line(self):
        """A line that declared `art`: no `code`-subscribed plugin is asked on it."""
        sb = self.make()
        sb.add_node(NODE, 'Paint A', mode='auto')
        sb.start_cycle(nodes=[NODE], kind='art')
        sb.advance()['plan']
        sb.write_signal('cyc', NODE, 'completed', 'done', {'deliverable': 'x'})
        return sb

    def test_a_line_outside_the_subscription_never_asks_the_plugin(self):
        """The close on an `art` line does not ask a `["code"]` plugin: the offer list is empty and
        the graph does not grow -- the subscription is the host's gate, not the plugin's judgement."""
        sb = self.an_art_line()
        write_plugin(self.plugins(), 'scoped', {
            'name': 'scoped', 'summary': 'a fixture', 'timing': 'close', 'action': 'insert',
            'applies_to': ['code'], 'knobs': {}, 'readings': {}, 'metrics': {},
        }, insert_impl('sw-scoped'))
        decl = pipeline.registry().load_all()[0]['decl']
        self.assertEqual(['code'], decl.get('applies_to'), 'the fixture lost its subscription')

        ctx = pipeline.Context(sb.root, cycle=sb.cycle(), node_id=NODE,
                               sig=sb.read_signal('cyc', NODE), dag=sb.dag())
        self.assertEqual([], pipeline.insertions('close', ctx),
                         'a plugin subscribed to code was asked on an art line')

    def test_no_applies_to_is_asked_on_every_line_including_none(self):
        """A declaration without the cell is asked on an `art` line and on a `none` line alike --
        `none` stops only the type-subscribed plugins; and a `none` line never asks a subscribed
        one, whatever its declaration claims."""
        root = self.plugins()
        write_plugin(root, 'free', insert_decl('free'), insert_impl('sw-free'))
        write_plugin(root, 'scoped', {
            'name': 'scoped', 'summary': 'a fixture', 'timing': 'close', 'action': 'insert',
            'applies_to': ['code'], 'knobs': {}, 'readings': {}, 'metrics': {},
        }, insert_impl('sw-scoped'))

        for kind in ('art', 'none'):
            sb = self.make()
            sb.add_node(NODE, f'the {kind} job', mode='auto')
            sb.start_cycle(nodes=[NODE], kind=kind)
            sb.advance()['plan']
            sb.write_signal('cyc', NODE, 'completed', 'done', {'deliverable': 'x'})
            ctx = pipeline.Context(sb.root, cycle=sb.cycle(), node_id=NODE,
                                   sig=sb.read_signal('cyc', NODE), dag=sb.dag())
            self.assertEqual(['free'], [offer['plugin'] for offer in
                                        pipeline.insertions('close', ctx)],
                             f'the {kind} line asked the wrong plugins')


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
        opened."""
        sb = self.ready_to_dispatch()
        write_plugin(self.plugins(), 'gate', block_decl('gate'), GATE_WITH_PREVIEW_IMPL)
        prompt = (sb.root / '.superworker' / 'meta' / 'launch' / 'cyc' / NODE / 'prompt.txt')

        proc = self.cli(sb, 'dispatch', 'cyc', '--dry-run')

        self.assertEqual(2, proc.returncode, (proc.stdout, proc.stderr))
        self.assertIn(BLOCKED_SENTENCE, proc.stderr)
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
