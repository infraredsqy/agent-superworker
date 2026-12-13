"""The starter presets: the tables, the landing at `init`, and the doctor's two migration hints.

What is worth a case here, because each fails silently otherwise:

  * the tables are the one spelling of "what a starter carries", and the factory word is `general`
    -- `init` lands them and the standing reads them, so a table that drifts here drifts everywhere
  * `init --preset <name>` lands that preset's fields whole; with no name, the machine's effective
    starter fields land -- under the preset's name when they match a table whole, as `custom` when
    they match none
  * an existing config.json is never touched by a landing: the landing is the fresh workspace's
    act, not a repeat -- `config set` is the only writer afterwards
  * the machine's effective starter fields follow the rule the named table and the explicit global
    fields agree on: a valid explicit field overlays the table, and `worktree_mode` follows `code`
    (a pinned value wins, `code on` unpinned drops the cell, otherwise `off`)
  * the matcher answers a preset only when the map states its table whole -- a code table carrying
    `worktree_mode` matches nothing, and that guard is the matcher's, so both sides of the standing
    give the same fields the same answer
  * the machine knob is the global layer's alone, and a raw value off the vocabulary reads as
    unset -- `init` is the bottom line and does not refuse over the machine layer's own state
  * the doctor's two preset cells are green, each present only when the state it names is here, and
    each detail is the one fixed hint sentence -- spelled out verbatim, so a rewording is a red test
    and not a silent drift

Every case points `SUPERWORKER_HOME_DIR` at its own sandbox (the machine layer is an input here:
the landing reads it and the knobs' factory name lives next to it), and every `init` runs with
`--no-own-repo`, so no case needs git.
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

from harness import CONDUCT_DIR, STATE_MANAGE, TOOLS_DIR, _child_env, init_markers, \
    run_argv, shared_loader  # noqa: E402

__all__ = ['TestStarterPresets', 'TestDoctorPresetCells']

STATE_DIR = CONDUCT_DIR / 'state'
SW = TOOLS_DIR / 'bin' / 'sw.py'

#: The two tables as the expectation, never asked of the tool: what `init` lands and what the
#: standing compares against, in the record writers' byte rule (indent-2 JSON, LF, no newline).
CODE_TABLE = {'code': 'on', 'node_review_rounds': 'unlimited'}
GENERAL_TABLE = {'code': 'off', 'node_review_rounds': 0, 'worktree_mode': 'off'}
CODE_BODY = '{\n  "code": "on",\n  "node_review_rounds": "unlimited"\n}'
GENERAL_BODY = '{\n  "code": "off",\n  "node_review_rounds": 0,\n  "worktree_mode": "off"\n}'

#: The fixed hint sentences, verbatim -- the doctor must answer in exactly these words.
LEGACY_KIND_HINT = ('Legacy cycle field "kind" detected; cycle.kind has been retired — manage '
                    'code-engineering plugins via the "code" knob.')
MISSING_CODE_HINT = ('Project config has no explicit "code" setting; set "code" (on/off) or apply '
                     'a starter preset to decouple from global defaults.')


def state():
    """The `state` package, loaded by path like every caller -- one copy per process."""
    return shared_loader().load_by_path('sw_state_presets_case', STATE_DIR / '__init__.py',
                                        package_dir=STATE_DIR, register=True, reuse=True)


def write_home(home: Path, body: str) -> None:
    """One machine layer, hand-written: fixture data for the reads the landing and the standing make."""
    path = home / '.superworker' / 'config.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding='utf-8')


class TestStarterPresets(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sw-presets-')
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / 'proj'
        self.ledger = init_markers(self.root)
        self.home = self.base / 'home'
        self.home.mkdir()
        env = mock.patch.dict(os.environ, {'SUPERWORKER_HOME_DIR': str(self.home)})
        env.start()
        self.addCleanup(env.stop)

    def run_init(self, root: Path, *args):
        root.mkdir(parents=True, exist_ok=True)   # a subprocess needs a cwd that is there
        return run_argv([STATE_MANAGE, 'init', '--project', str(root), '--no-own-repo', *args],
                        cwd=root, check=False)

    def config_body(self, root: Path) -> str:
        return (root / '.superworker' / 'config.json').read_text(encoding='utf-8')

    # ── the tables ───────────────────────────────────────────────────────────
    def test_the_tables_are_the_one_spelling_and_general_is_the_factory(self):
        presets = state().presets
        self.assertEqual(('code', 'general'), presets.STARTER_PRESET_NAMES,
                         'display order: the code starter first')
        self.assertEqual('general', presets.DEFAULT_STARTER_PRESET)
        self.assertEqual('starter_preset', presets.STARTER_PRESET_KNOB)
        self.assertEqual(CODE_TABLE, presets.STARTER_PRESETS['code'])
        self.assertEqual(GENERAL_TABLE, presets.STARTER_PRESETS['general'])
        self.assertEqual(CODE_BODY.encode('utf-8'), presets.starter_preset_body('code'),
                         'the landing is the record writers\' byte rule, not a second spelling')

    # ── the landing ──────────────────────────────────────────────────────────
    def test_init_lands_the_named_preset_whole(self):
        root = self.base / 'named'
        proc = self.run_init(root, '--preset', 'code')
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn('(written with the code starter preset; '
                      '`sw config set` is how to change one)', proc.stdout)
        self.assertIn('Starter preset: code (landed into config.json; later changes of the global '
                      'starter preset never reach back)', proc.stdout)
        self.assertEqual(CODE_BODY, self.config_body(root))

    def test_with_no_name_the_machine_layer_answers_under_its_own_name(self):
        write_home(self.home, json.dumps({'starter_preset': 'code'}))
        code_root = self.base / 'machine-code'
        proc = self.run_init(code_root)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn('(written with the code starter preset;', proc.stdout)
        self.assertEqual(CODE_BODY, self.config_body(code_root),
                         'the named preset lands whole when the machine names one')

        # The machine's *effective* fields may match no table: one explicit overlay turns the
        # code starter into a mix, and the landing states that mix under the word `custom`.
        write_home(self.home, json.dumps({'starter_preset': 'code', 'code': 'off'}))
        custom_root = self.base / 'machine-custom'
        proc = self.run_init(custom_root)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn('(written with the custom starter preset;', proc.stdout)
        self.assertEqual('{\n  "code": "off",\n  "node_review_rounds": "unlimited",\n'
                         '  "worktree_mode": "off"\n}', self.config_body(custom_root))

    def test_an_existing_config_is_never_touched_by_a_landing(self):
        fresh = self.base / 'fresh'
        self.assertEqual(0, self.run_init(fresh).returncode)
        (self.ledger_of(fresh) / 'config.json').write_text('{"my_key": 1}', encoding='utf-8')

        proc = self.run_init(fresh, '--preset', 'code')

        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual('{"my_key": 1}',
                         self.config_body(fresh),
                         'the landing is the fresh workspace\'s act; `config set` is the only '
                         'writer afterwards')
        self.assertIn('(already there, left alone; `sw config set` is how to change one)',
                      proc.stdout)
        self.assertIn('Starter preset: not landed (config.json was already there — re-init and '
                      'global starter-preset changes never overwrite it)', proc.stdout)

    def ledger_of(self, root: Path) -> Path:
        return root / '.superworker'

    # ── the machine's effective fields ───────────────────────────────────────
    def test_effective_fields_overlay_valid_explicit_fields_and_worktree_follows_code(self):
        presets = state().presets
        # Nothing anywhere: the factory table, whole.
        self.assertEqual(GENERAL_TABLE, presets.effective_global_starter_fields())
        # A valid explicit field overlays the named table; an invalid one is not stated.
        write_home(self.home, json.dumps({'worktree_mode': 'fork', 'code': 'maybe',
                                          'node_review_rounds': -1}))
        self.assertEqual({**GENERAL_TABLE, 'worktree_mode': 'fork'},
                         presets.effective_global_starter_fields())
        # The code starter carries no `worktree_mode`: a workspace doing code work follows the
        # conditional default, and the machine pinning nothing leaves the cell out.
        write_home(self.home, json.dumps({'starter_preset': 'code'}))
        self.assertEqual(CODE_TABLE, presets.effective_global_starter_fields())
        write_home(self.home, json.dumps({'starter_preset': 'code', 'worktree_mode': 'off'}))
        self.assertEqual({**CODE_TABLE, 'worktree_mode': 'off'},
                         presets.effective_global_starter_fields())
        # A machine layer that cannot be read states nothing: the factory table answers, because
        # `init` is the bottom line and does not refuse over the machine layer's own state.
        write_home(self.home, '{bogus')
        self.assertEqual(GENERAL_TABLE, presets.effective_global_starter_fields())
        self.assertEqual('general', presets.global_starter_preset())
        write_home(self.home, json.dumps({'starter_preset': 'bogus'}))
        self.assertEqual('general', presets.global_starter_preset(),
                         'a raw value off the vocabulary reads as unset')

    def test_the_matcher_reads_whole_tables(self):
        match = state().presets.match_starter_preset
        self.assertEqual('code', match(dict(CODE_TABLE)))
        self.assertEqual('general', match(dict(GENERAL_TABLE)))
        self.assertIsNone(match({**CODE_TABLE, 'worktree_mode': 'off'}),
                          'a code table carrying `worktree_mode` matches nothing: the guard is '
                          'the matcher\'s, so both sides of the standing answer alike')
        self.assertIsNone(match({'code': 'off'}),
                          'a map that states part of a table states none of it')

    def test_the_machine_knob_takes_the_global_layer_only(self):
        knobs = state().knobs
        self.assertEqual(('global',), knobs.layers_of(knobs.specs()['starter_preset']))
        self.assertEqual('general', knobs.default_of('starter_preset'))
        proc = run_argv([STATE_MANAGE, 'config', 'set', 'starter_preset', 'code',
                         '--project', str(self.root)], cwd=self.root, check=False)
        self.assertNotEqual(0, proc.returncode, 'the project layer has nothing to say about '
                            'what the next workspace starts with')
        self.assertIn('starter_preset', proc.stderr)


class TestDoctorPresetCells(unittest.TestCase):
    """The two preset cells of `sw doctor`, green, each present only when its state is here."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sw-presets-doctor-')
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / 'proj'
        self.home = self.base / 'home'
        self.home.mkdir()
        self.plugins = self.base / 'plugins'
        self.plugins.mkdir()
        env = mock.patch.dict(os.environ, {'SUPERWORKER_HOME_DIR': str(self.home),
                                           'SUPERWORKER_PLUGINS_DIR': str(self.plugins)})
        env.start()
        self.addCleanup(env.stop)

    def doctor(self):
        return run_argv([SW, 'doctor'], cwd=self.root, env=_child_env(), check=False)

    def init(self):
        self.root.mkdir(parents=True, exist_ok=True)
        return run_argv([STATE_MANAGE, 'init', '--project', str(self.root), '--no-own-repo'],
                        cwd=self.root, check=False)

    def test_the_cells_come_and_go_with_the_states_they_name(self):
        # A fresh init lands the preset's fields explicitly: no cell names a state that is not here.
        self.assertEqual(0, self.init().returncode)
        proc = self.doctor()
        self.assertEqual(0, proc.returncode, proc.stdout)
        self.assertNotIn('config-code', proc.stdout)
        self.assertNotIn('cycle-kind', proc.stdout)

        # An empty config is the shape an older generation left: the fixed hint, green -- the
        # workspace works, and the report still passes.
        config = self.root / '.superworker' / 'config.json'
        config.write_text('{}', encoding='utf-8')
        proc = self.doctor()
        self.assertEqual(0, proc.returncode, proc.stdout)
        self.assertIn(f'✓ config-code: {MISSING_CODE_HINT}', proc.stdout)
        self.assertIn('every health check passed.', proc.stdout)

        # A config this standing cannot take earns no hint: a guess over unreadable bytes is not
        # a migration fact (the settings verbs are what name that state).
        config.write_text('not json', encoding='utf-8')
        proc = self.doctor()
        self.assertEqual(0, proc.returncode, proc.stdout)
        self.assertNotIn('config-code', proc.stdout)

        # A line record still carrying the retired key earns the other hint, green.
        state_path = self.root / '.superworker' / 'state.json'
        state_path.write_text(json.dumps({'cycles': [{'id': 'old-line', 'kind': 'code',
                                                      'holding': [], 'path': []}]}),
                              encoding='utf-8')
        proc = self.doctor()
        self.assertEqual(0, proc.returncode, proc.stdout)
        self.assertIn(f'✓ cycle-kind: {LEGACY_KIND_HINT}', proc.stdout)


if __name__ == '__main__':
    unittest.main()
