"""The `count` kind, the declaration's `floor` cell and closed key sets, and the record-tree doors
on the plugin context -- the phase-4 framework face, measured against throwaway stand-in plugins (the same move
`cases_plugin`'s fixtures make; the shipped folders are never asserted).

What each group pins, because each fails silently otherwise:

  * the count kind -- a written 0 is "this many, and that is none": a value in force, the one kind
    that takes it; `unlimited` is the one spelling of "no bound at all"; `unset` is the move that
    takes the key off a layer so wider layers show through. The three never alias one another, and a
    value outside the kind is refused by the writer with the one sentence.
  * the `floor` cell and the closed key sets -- a count knob may raise its own floor above the
    kind's 0, and the knob gate then applies it wherever the kind gate runs: a write below the floor
    refuses by name, a stored one reads as never stated, falling through to the factory default. A
    floor on another kind, a malformed one, and a default below it are declaration problems. The
    declaration's top level and every cell's keys go through their own closed sets, and an unknown
    key is a declaration problem that takes the whole plugin out (the runtime skips it, the doctor
    names it).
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

__all__ = ['TestTheCountKind', 'TestTheFloorCell', 'TestTheRecordTreeDoors']

#: The shipped `sw` entry: the doctor runs are real processes against the sandbox.
SW = TOOLS_DIR / 'bin' / 'sw.py'

#: The sentence the writer refuses a count with (read here as output, not restated as wording).
COUNT_REFUSAL = 'wants a count (a whole number 0 or up, or unlimited), but read'

#: The sentence the writer refuses a count that carries its own floor with: the floor is in the
#: sentence where the kind's 0 would be.
FLOOR_REFUSAL = 'wants a count (a whole number 1 and up, or unlimited), but read'

#: The sentence the validator reports a floor on a knob of another kind with.
FLOOR_KIND_REFUSAL = 'takes `floor` on a count knob only'

#: The sentence the validator reports a floor that is not a whole number 1 and up with.
FLOOR_SHAPE_REFUSAL = 'takes `floor` as a whole number 1 and up'

#: The sentence the validator reports a default under the floor with.
FLOOR_DEFAULT_REFUSAL = 'below its floor of'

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
    """A well-formed stand-in: one count knob, nothing else stated."""
    cell = {'kind': 'count', 'default': 1, 'summary': 'a ceiling the knob can lift'}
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


class TestTheFloorCell(_Sandbox):
    """The `floor` cell: a count's own smallest whole number, and the closed key sets around it."""

    def test_a_floor_of_its_own_is_legal_and_shows_on_the_listing(self):
        """A count stating `floor: 1` validates clean, folds into the merged spec the readers hand
        on, and shows on the doctor's knob line where the kind's 0 would sit."""
        write_plugin(self.plugins, 'counter', counter_declaration(floor=1), impl=TRIVIAL_IMPL)

        registry = pipeline.registry()
        self.assertEqual([], registry.validate(), registry.validate())
        self.assertEqual(1, registry.knob_specs()['cap'].get('floor'))
        # The knob gate carries the floor to every reader: a default at the floor is honoured (the
        # factory 1), and a stand-in lifts its count to the floor it states.
        self.assertEqual((1, 'builtin'), knobs().resolve(str(self.root))['cap'])

        proc = self.doctor()
        self.assertIn('1 and up', proc.stdout, proc.stdout)

    def test_a_floor_on_another_kind_or_a_malformed_one_takes_the_plugin_out(self):
        """A floor is a count cell's own: on another kind, or in a shape that is not a whole number
        1 and up, it is a declaration problem naming the plugin -- the runtime door skips the plugin
        and the doctor prints the sentence in red. (`null` reads as absent, like `layers`.)"""
        for cell, sentence in (
                ({'kind': 'switch', 'default': 'on', 'floor': 1, 'summary': 's'}, FLOOR_KIND_REFUSAL),
                ({'kind': 'count', 'default': 1, 'floor': 0, 'summary': 's'}, FLOOR_SHAPE_REFUSAL),
                ({'kind': 'count', 'default': 1, 'floor': None, 'summary': 's'}, None),
        ):
            with self.subTest(cell=cell):
                write_plugin(self.plugins, 'counter', counter_declaration(**cell), impl=TRIVIAL_IMPL)
                problems = '\n'.join(pipeline.registry().validate())
                if sentence is None:
                    self.assertEqual('', problems, problems)
                    continue
                self.assertIn(sentence, problems)
                self.assertIn("'counter'", problems)
                self.assertEqual([], pipeline.registry().by_timing('close'),
                                 'a plugin carrying a bad floor takes no part at runtime')
                proc = self.doctor()
                self.assertNotEqual(0, proc.returncode, 'a red declaration did not redden the doctor')
                self.assertIn(sentence, proc.stdout)

    def test_a_default_below_the_floor_is_a_declaration_problem(self):
        """A default that passes the kind gate but sits under the floor cannot be honoured either:
        the same answer, spelled one tier up -- the whole plugin takes no part until the cell is
        fixed."""
        write_plugin(self.plugins, 'counter', counter_declaration(floor=5, default=2), impl=TRIVIAL_IMPL)

        problems = '\n'.join(pipeline.registry().validate())
        self.assertIn(FLOOR_DEFAULT_REFUSAL, problems)
        self.assertIn("'cap'", problems)
        self.assertEqual([], pipeline.registry().by_timing('close'),
                         'a knob whose default sits under its own floor takes no part at runtime')

    def test_an_unknown_key_in_the_declaration_or_a_cell_takes_the_plugin_out(self):
        """The declaration's top level and every cell's keys go through their own closed sets: an
        unknown key is a declaration problem that names the key and the set, and the whole plugin
        takes no part (its close-time work is skipped) until the cell is fixed."""
        write_plugin(self.plugins, 'counter', dict(counter_declaration(), bogus=True), impl=TRIVIAL_IMPL)
        problems = '\n'.join(pipeline.registry().validate())
        self.assertIn("unknown key 'bogus' in plugin.json", problems)
        self.assertIn("'counter'", problems)
        self.assertEqual([], pipeline.registry().by_timing('close'))

        write_plugin(self.plugins, 'counter',
                     counter_declaration(**{'recommended': 3}), impl=TRIVIAL_IMPL)
        problems = '\n'.join(pipeline.registry().validate())
        self.assertIn("knob 'cap': unknown key(s) 'recommended'", problems, problems)
        self.assertIn("(known: kind, default, values, layers, floor, summary)", problems)
        proc = self.doctor()
        self.assertNotEqual(0, proc.returncode, 'a red declaration did not redden the doctor')

    def test_a_write_below_the_floor_refuses_by_name_and_a_stored_one_reads_as_never_stated(self):
        """The knob gate applies the floor wherever the kind gate runs: a write below the floor is
        refused by name -- the floor is in the sentence where the kind's 0 would be -- and nothing
        lands; a 0 already stored on the line's own record reads as never stated, falling through to
        the factory 1, while `unlimited` still travels whole."""
        write_plugin(self.plugins, 'counter', counter_declaration(floor=1), impl=TRIVIAL_IMPL)

        proc = self.cli('config', 'set', 'cap', '0')
        self.assertNotEqual(0, proc.returncode, (proc.stdout, proc.stderr))
        self.assertIn(FLOOR_REFUSAL, proc.stderr, proc.stderr)
        self.assertEqual({}, self.project_config(), 'a refused value wrote nothing')

        # The line's own layer is a record and reads tolerantly: the stored 0 is not stated, and the
        # factory 1 under it shows through.
        self.assertEqual((1, 'builtin'),
                         knobs().resolve(str(self.root),
                                         cycle={'id': 'c1', 'policies': {'cap': 0}})['cap'])
        self.assertEqual(('unlimited', 'cycle'),
                         knobs().resolve(str(self.root),
                                         cycle={'id': 'c1', 'policies': {'cap': 'unlimited'}})['cap'])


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
