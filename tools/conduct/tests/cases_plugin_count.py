"""The `count` kind, the declaration's `recommended` cell, and the record-tree doors on the plugin
context -- the phase-4 framework face, measured against throwaway stand-in plugins (the same move
`cases_plugin`'s fixtures make; the shipped folders are never asserted).

What each group pins, because each fails silently otherwise:

  * the count kind -- a written 0 is "this many, and that is none": a value in force, the one kind
    that takes it; `unlimited` is the one spelling of "no bound at all"; `unset` is the move that
    takes the key off a layer so wider layers show through. The three never alias one another, and a
    value outside the kind is refused by the writer with the one sentence.
  * the `recommended` cell -- display metadata a listing shows beside the knob; the engine never
    reads it as a value in force. A stated one has to be a value the knob could take, so a bad one
    is a declaration problem that takes the whole plugin out (the runtime skips it, the doctor names
    it); `null` reads as unstated, like `layers`.
  * the record-tree doors -- the layouts the engine owns, handed over so a plugin folder never
    spells `.superworker` itself: the record directory, the settings file's own tolerant reading, a
    node's parallel worktree, the line table with `holding` normalized, the two machine-local files
    the fork grounds live on, and the plugin's own declaration beside its implementation (read once
    per process, a `None` answer never cached). The reading door's other half is here too: a key a
    declaration names but nobody serves reads nothing, while a key no declaration names at all is
    the ticket's own number.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cases_base import NODE, pipeline  # noqa: E402
from harness import (STATE_MANAGE, TOOLS_DIR, _child_env, _run_proc,  # noqa: E402
                     init_markers, run_argv, shared_loader, write_plugin)

__all__ = ['TestTheCountKind', 'TestTheRecommendedCell', 'TestTheRecordTreeDoors']

#: The shipped `sw` entry: the doctor runs are real processes against the sandbox.
SW = TOOLS_DIR / 'bin' / 'sw.py'

#: The sentence the writer refuses a count with (read here as output, not restated as wording).
COUNT_REFUSAL = 'wants a count (a whole number 0 or up, or unlimited), but read'

#: The sentence the validator reports a recommended outside its kind with.
RECOMMENDED_REFUSAL = 'has a recommended that is not a'

STATE_DIR = TOOLS_DIR / 'conduct' / 'state'

#: The trivial implementation the stand-ins carry: both doors answer "nothing from me this pass",
#: so a `validate()` run judges the declaration and never the code.
TRIVIAL_IMPL = 'def offer(ctx):\n    return None\n\n\ndef check(ctx):\n    return None\n'


def knobs():
    """`state/knobs.py`, through the package it lives in -- the same door `cases_knobs` uses."""
    package = shared_loader().load_by_path('sw_state_knobs_count_case', STATE_DIR / '__init__.py',
                                           package_dir=STATE_DIR, register=True, reuse=True)
    return package.knobs


class _Sandbox(unittest.TestCase):
    """A throwaway project, home and plugins directory, and the two variables pointed at them
    (the same ground `cases_knobs` stands on: the shipped tree's plugins are never asserted)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sw-count-')
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / 'proj'
        self.root.mkdir()
        self.home = self.base / 'home'
        self.home.mkdir()
        self.ledger = init_markers(self.root)
        self.plugins = self.base / 'plugins'
        self.plugins.mkdir()
        env = mock.patch.dict(os.environ, {'SUPERWORKER_HOME_DIR': str(self.home),
                                           'SUPERWORKER_PLUGINS_DIR': str(self.plugins)})
        env.start()
        self.addCleanup(env.stop)

    def cli(self, *args):
        """The shipped `state-manage.py` as a real process, the plugins variable following."""
        env = _child_env()
        env['SUPERWORKER_PLUGINS_DIR'] = str(self.plugins)
        return run_argv([STATE_MANAGE, *args], cwd=self.root, env=env, check=False)

    def doctor(self):
        """`sw doctor` as a real process against this project."""
        return _run_proc(self.root, [SW, 'doctor'], check=False)

    def project_config(self):
        """The project layer as it stands on disk: `{}` when the file is there empty, `{}`-shaped."""
        path = self.ledger / 'config.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def counter_declaration(**knob_extra) -> dict:
    """A well-formed stand-in: one count knob, a recommended value of its own kind, nothing else."""
    cell = {'kind': 'count', 'default': 1, 'recommended': 3, 'summary': 'a ceiling the knob can lift'}
    cell.update(knob_extra)
    return {'name': 'counter', 'summary': 'counter, a stand-in', 'timing': 'close',
            'action': 'insert', 'knobs': {'cap': cell}, 'readings': {}, 'metrics': {}}


class TestTheCountKind(_Sandbox):
    """`count`: 0 is a value in force, `unlimited` is no bound, `unset` is the absence."""

    def test_count_writes_and_reads_its_three_states(self):
        """The written 0 reads back as 0 (and judges as "none"), the written `unlimited` reads back
        as the word, and only `unset` takes the entry off so the factory 1 shows through."""
        write_plugin(self.plugins, 'counter', counter_declaration(), impl=TRIVIAL_IMPL)

        self.assertEqual(0, self.cli('config', 'set', 'cap', '0').returncode)
        self.assertEqual('0\n', self.cli('config', 'get', 'cap').stdout,
                         'the written 0 is the value in force')
        self.assertEqual(0, self.cli('config', 'set', 'cap', 'unlimited').returncode)
        self.assertEqual('unlimited\n', self.cli('config', 'get', 'cap').stdout,
                         'the one word for "no bound at all" travels whole')
        self.assertEqual(0, self.cli('config', 'unset', 'cap').returncode)
        self.assertEqual('1\n', self.cli('config', 'get', 'cap').stdout,
                         'only unset is the absence: the factory 1 shows through')

        # The line layer rides on the record and reads tolerantly, so the same three states hold
        # there: the written 0 is in force, and a word the kind refuses is simply not stated.
        self.assertEqual((0, 'cycle'),
                         knobs().resolve(str(self.root),
                                         cycle={'id': 'c1', 'policies': {'cap': 0}})['cap'])
        self.assertEqual((1, 'builtin'),
                         knobs().resolve(str(self.root),
                                         cycle={'id': 'c1', 'policies': {'cap': 'none'}})['cap'])

    def test_count_refuses_a_value_outside_the_kind_with_the_sentence(self):
        """Negative, fractional, a stranger word: all refused by the writer with the one sentence,
        and nothing lands on the layer."""
        write_plugin(self.plugins, 'counter', counter_declaration(), impl=TRIVIAL_IMPL)
        for value in ('-1', '2.5', 'foo', 'off'):
            with self.subTest(value=value):
                proc = self.cli('config', 'set', 'cap', value)
                self.assertNotEqual(0, proc.returncode, (proc.stdout, proc.stderr))
                self.assertIn(COUNT_REFUSAL, proc.stderr)
                self.assertIn('cap', proc.stderr)
        self.assertEqual({}, self.project_config(), 'a refused value wrote nothing')


class TestTheRecommendedCell(_Sandbox):
    """The `recommended` cell: display metadata, gated by the knob's own kind."""

    def test_a_recommended_of_its_own_kind_is_clean_and_shows_on_the_listing(self):
        """A stated recommendation the knob could take validates clean, folds into the merged spec
        the readers hand on, and shows beside the knob on the doctor's listing."""
        write_plugin(self.plugins, 'counter', counter_declaration(), impl=TRIVIAL_IMPL)

        registry = pipeline.registry()
        self.assertEqual([], registry.validate(), registry.validate())
        self.assertEqual(3, registry.knob_specs()['cap'].get('recommended'))

        proc = self.doctor()
        self.assertIn('recommended 3', proc.stdout, proc.stdout)

    def test_a_recommended_outside_the_kind_takes_the_whole_plugin_out(self):
        """A recommendation the knob would refuse is a declaration problem naming the plugin: the
        runtime door skips the plugin and the doctor prints the sentence in red."""
        write_plugin(self.plugins, 'counter', counter_declaration(recommended='plenty'), impl=TRIVIAL_IMPL)

        problems = '\n'.join(pipeline.registry().validate())
        self.assertIn(RECOMMENDED_REFUSAL, problems)
        self.assertIn("'counter'", problems)
        self.assertEqual([], pipeline.registry().by_timing('close'),
                         'a plugin carrying a bad recommended takes no part at runtime')

        proc = self.doctor()
        self.assertNotEqual(0, proc.returncode, 'a red declaration did not redden the doctor')
        self.assertIn(RECOMMENDED_REFUSAL, proc.stdout)

    def test_a_null_recommended_reads_as_unstated(self):
        """`null` and absence are the same spelling of "no recommendation here" -- neither is a
        problem, and neither reaches the merged spec."""
        write_plugin(self.plugins, 'counter', counter_declaration(recommended=None), impl=TRIVIAL_IMPL)

        registry = pipeline.registry()
        self.assertEqual([], registry.validate(), registry.validate())
        self.assertNotIn('recommended', registry.knob_specs()['cap'])


class TestTheRecordTreeDoors(_Sandbox):
    """The doors that hand the engine's own layouts to a plugin's context."""

    def _ctx(self, **kw):
        return pipeline.Context(str(self.root), **kw)

    def test_the_doors_answer_the_engine_spelling(self):
        """Record directory, settings file's tolerant reading, a node's worktree with the short id
        cut by the engine, the line table with `holding` normalized, and the two machine-local
        files reading absences as absences."""
        ctx = self._ctx()

        self.assertEqual(self.ledger, Path(ctx.record_dir()))
        self.assertIsNone(ctx.project_settings())
        (self.ledger / 'config.json').write_text('{"split_exclude": ["x"]}', encoding='utf-8')
        self.assertEqual({'split_exclude': ['x']}, ctx.project_settings())
        (self.ledger / 'config.json').write_text('{ half a record', encoding='utf-8')
        self.assertIsNone(ctx.project_settings(),
                          'a hand-edited settings file reads as "nothing stated", never a stop')

        self.assertIsNone(ctx.worktree_dir(None), 'no id names no area')
        self.assertEqual(str(self.ledger / 'worktrees' / NODE[:8]), ctx.worktree_dir(NODE),
                         'the short spelling is the engine\'s, never sliced by the caller')

        # The line table: an old bare-string `holding` reads back in the canonical shape, and an
        # entry that is not a line record drops. (The bare string is a shape the tools stopped
        # producing; the fixture forges it, which is what fixtures may write directly.)
        (self.ledger / 'state.json').write_text(json.dumps({
            'cycles': [{'id': 'c1', 'holding': [NODE]}, 'not-a-record'],
        }), encoding='utf-8')
        lines = ctx.read_cycles()
        self.assertEqual(['c1'], [line['id'] for line in lines])
        self.assertEqual([{'id': NODE, 'since': None}], lines[0]['holding'])

        # The two machine-local files: absent or unusable reads as an absence, never a refusal.
        host = ctx.host_capability()
        self.assertFalse(host['fork'])
        self.assertEqual((self.ledger / 'meta' / 'host.json').as_posix(), host['path'])
        (self.ledger / 'meta').mkdir(exist_ok=True)
        (self.ledger / 'meta' / 'host.json').write_text('{"fork": true}', encoding='utf-8')
        self.assertTrue(ctx.host_capability()['fork'])
        (self.ledger / 'meta' / 'host.json').write_text('{"fork": "yes"}', encoding='utf-8')
        self.assertFalse(ctx.host_capability()['fork'],
                         'only the exact statement `fork: true` answers true')

        anchor = ctx.read_route_session('c1')
        self.assertIsNone(anchor['session'])
        self.assertEqual((self.ledger / 'meta' / 'routes' / 'c1.json').as_posix(), anchor['path'])
        routes = self.ledger / 'meta' / 'routes'
        routes.mkdir(parents=True, exist_ok=True)
        (routes / 'c1.json').write_text('{"session": "s-1"}', encoding='utf-8')
        self.assertEqual('s-1', ctx.read_route_session('c1')['session'])
        (routes / 'c1.json').write_text('{"session": ""}', encoding='utf-8')
        self.assertIsNone(ctx.read_route_session('c1')['session'])

    def test_the_declaration_door_reads_once_and_rereads_after_a_failure(self):
        """The declaration beside an implementation reads once per process: a parsed one is kept
        (the file is a static fact of its folder), while an unreadable one answers `None` and
        leaves nothing cached, so a repaired file is really read again. And the reading door tells
        a key nobody declared (the ticket's own number) apart from one a declaration names with a
        source nobody serves (no number at all)."""
        folder = write_plugin(self.plugins, 'counter', counter_declaration(), impl=TRIVIAL_IMPL)

        ctx = self._ctx()
        impl = folder / 'impl.py'
        (folder / 'plugin.json').write_text('{ half', encoding='utf-8')
        self.assertIsNone(ctx.declaration(str(impl)),
                          'a broken declaration answers None -- and caches nothing')
        (folder / 'plugin.json').write_text(json.dumps(counter_declaration()), encoding='utf-8')
        decl = ctx.declaration(str(impl))
        self.assertEqual('counter', decl.get('name'),
                         'a repaired declaration is really read again: a None left no cache')
        self.assertIs(ctx.declaration(str(impl)), decl,
                      'the second ask is the one parse this process already made')
        (folder / 'plugin.json').write_text('{ half', encoding='utf-8')
        self.assertEqual('counter', ctx.declaration(str(impl)).get('name'),
                         'a parsed one is kept: the file is a static fact of its folder')

        # The reading door's two sides of the same scan: undeclared is the ticket's, declared but
        # unserved (the doctor's sentence) is no number at all.
        write_plugin(self.plugins, 'hollow', {
            'name': 'hollow', 'summary': 'a stand-in', 'timing': 'close', 'action': 'insert',
            'knobs': {}, 'readings': {'ghost': {'source': 'nobody'}}, 'metrics': {},
        }, impl=TRIVIAL_IMPL)
        problems = '\n'.join(pipeline.registry().validate())
        self.assertIn("'ghost'", problems, 'the unserved claim is the doctor\'s sentence')

        served = self._ctx(sig={'outputs': {'reading': {'ghost': 5, 'fresh': 7}}})
        self.assertIsNone(served.reading('ghost'),
                          'a declaration named it, nobody serves it: no number')
        self.assertEqual(7.0, served.reading('fresh'),
                         'a key no declaration names is the ticket\'s own number')


if __name__ == '__main__':
    unittest.main()
