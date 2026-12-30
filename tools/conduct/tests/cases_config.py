"""`config`: one knob on one chain, and the layer the value in force came from.

A setting is a **knob** with a kind -- `number`, `integer`, `word`, `switch` -- and it lives on one
chain, narrowest first:

    node -> this line -> this project -> this machine -> factory default

What is worth a case here, because each fails silently otherwise:

  * no file anywhere reads as the factory defaults, and every value says that is where it came from
  * the whole chain resolves narrowest first, and `unset` lets the next wider layer show through
  * `set` / `unset` write exactly one layer: `--global`, `--cycle <id>` and `--node <id>` each land in
    their own store and leave the others untouched -- the cycle layer rides on the cycle record, the
    node layer is `<project>/.superworker/nodes/<id>/config.json`
  * which layers a knob takes is its own business: a core setting takes the project and global layers
    only, while a declared knob takes all four unless its own `layers` cell names a narrower set -- a
    write anywhere else is refused, naming the layers it does take
  * the line's own knobs are two grades: a folded knob (`spawner`) takes the cycle layer only --
    `set` / `unset` name the line with `--cycle <id>` and land on the line record's `policies`
    cell, a wide write of one is refused, a wide `list` leaves it out, and a wide `get` refuses
    naming the flag that is missing -- while `when_shelved`, `parallel` and `model` take the
    project layer too (`when_shelved` and the width the global layer as well): a wide read answers
    what a line inherits and `--cycle <id>` carries the line's own on top
  * `list` prints one JSON document (one key per line, `{"value": ..., "source": ...}` under it,
    the layer as the layer's own word); `get` prints the value alone (that one line is what a
    skill reads), and `-` when no layer states it and there is no factory value
  * `--global` reads the machine layer alone: the person's own default, before any project states
    anything -- the chain stops there, and a knob the layer cannot carry is refused
  * a kind's boundary is refused loudly -- on the command line and off disk -- so a broken setting
    never reads as "never configured"; the refusal names the key and what the kind takes
  * `off` is a value for a switch and a refused word for the other kinds (`unset` is how an entry is
    dropped)
  * `config --help` names each built-in knob's own layers, and `set` / `unset` state the
    write-layer criteria: a key whose cell does not take the target layer is refused by the
    write (a line-only knob needs `--cycle <id>`, a global-only one `--global`)
  * `worktree_mode` has no constant default: it follows whether the project is a git checkout
  * a key this tool does not own survives a write untouched
  * the settings verbs' `key` positional carries no hand-kept name list: its metavar and its choices
    are compiled at run time off the merged table, so the help page cannot offer a name the engine
    would refuse
  * `init` lands the starter preset's fields into a fresh config.json (the machine's effective
    starter fields, named after the preset they match or `custom`) and never clobbers what was
    written into it afterwards -- the landing is the fresh workspace's act, not a repeat
  * the global layer needs no project at all, and `sw` really forwards the verb

The number and switch kinds have no built-in member: they arrive as a **plugin's declaration**, so
this file installs a throwaway one under `SUPERWORKER_PLUGINS_DIR` rather than leaning on whatever plugins
this checkout happens to ship. The suite has to stay green with `plugins/` empty, so nothing here
names a shipped plugin or one of its knobs.

Every case points `SUPERWORKER_HOME_DIR` at its own sandbox: without that, a case would read (and one would
write) the machine's real `~/.superworker/config.json`. `_child_env()` inherits both variables, so the child
process the CLI runs in sees the same sandbox.
"""

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from harness import STATE_MANAGE, TOOLS_DIR, init_markers, run_argv  # noqa: E402

__all__ = ['TestConfig', 'TestDescribe']

SW = TOOLS_DIR / 'bin' / 'sw.py'

#: A node id the graph knows nothing about: the node layer is one run's own file, not a DAG lookup.
NODE = 'deadbeef-0000-1111-2222-333344445555'


def _install_plugin(plugins: Path) -> None:
    """Put a throwaway plugin under `plugins/`, declaring the two kinds the built-ins lack.

    A plugin is a folder: a declaration (data) and an implementation (code). Nothing here runs the
    implementation -- what is wanted is only that its knobs exist, one `number` and one `switch`, so
    the word kind this file pins travels with them, and all four kinds are reachable through the
    same merged table.
    """
    folder = plugins / 'sandbox'
    folder.mkdir(parents=True)
    (folder / 'impl.py').write_text('def offer(ctx):\n    return None\n', encoding='utf-8')
    (folder / 'plugin.json').write_text(json.dumps({
        'name': 'sandbox',
        'timing': 'close',
        'action': 'insert',
        'knobs': {
            'sandbox_on': {'kind': 'switch', 'default': 'on'},
            'sandbox_number': {'kind': 'number', 'default': None},
            'test_tier': {'kind': 'word', 'values': ['full', 'minimal'], 'default': 'full'},
        },
    }), encoding='utf-8')


def _install_describe_kit(plugins: Path) -> None:
    """The describe word's sandbox kit: a plugin with its own switch and three declared guides
    (one `{lang}` path, one plain file, one role card named for a subagent), and a child that
    hangs off it by `requires`.

    The kit answers every shape the word prints for a declared knob -- its own switch hiding
    everything but itself, a chain reason naming the parent, a `when_knob`-gated guide -- without
    any shipped plugin being installed.
    """
    folder = plugins / 'describable'
    folder.mkdir(parents=True)
    (folder / 'impl.py').write_text('def offer(ctx):\n    return None\n', encoding='utf-8')
    for lang in ('en', 'zh'):
        (folder / 'docs' / lang).mkdir(parents=True)
        (folder / 'docs' / lang / 'kit.md').write_text(f'# kit ({lang})\n', encoding='utf-8')
    (folder / 'docs').mkdir(exist_ok=True)
    (folder / 'docs' / 'plain.md').write_text('# plain\n', encoding='utf-8')
    (folder / 'docs' / 'card.md').write_text('# card\n', encoding='utf-8')
    (folder / 'plugin.json').write_text(json.dumps({
        'name': 'describable',
        'summary': 'the describe word\'s sandbox kit',
        'enable_knob': 'describe_kit',
        'knobs': {
            'describe_kit': {'kind': 'switch', 'default': 'on'},
            'describe_tier': {'kind': 'word', 'values': ['full', 'minimal'], 'default': 'full'},
        },
        'guides': {
            'kit-doc': {'path': 'docs/{lang}/kit.md', 'when_knob': 'describe_kit',
                        'summary': 'the kit reading'},
            'plain-doc': {'path': 'docs/plain.md', 'summary': 'one file, no placeholder'},
            'sub-doc': {'path': 'docs/card.md', 'reader': 'subagent',
                        'summary': 'a card for a session the close dispatches'},
        },
    }), encoding='utf-8')
    child = plugins / 'describable-child'
    child.mkdir(parents=True)
    (child / 'impl.py').write_text('def offer(ctx):\n    return None\n', encoding='utf-8')
    (child / 'plugin.json').write_text(json.dumps({
        'name': 'describable-child',
        'requires': ['describable'],
        'knobs': {'child_knob': {'kind': 'integer', 'default': 2}},
    }), encoding='utf-8')


class TestConfig(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sw-config-')
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / 'proj'
        self.home = self.base / 'home'
        self.home.mkdir()
        # What `init` writes, and the only thing that says this `.superworker/` was put there on purpose:
        # a write into the project layer is refused without them.
        self.ledger = init_markers(self.root)
        # The two non-built-in kinds arrive from a plugin's declaration; a sandbox one keeps this
        # file independent of the plugins this checkout ships.
        self.plugins = self.base / 'plugins'
        _install_plugin(self.plugins)
        env = mock.patch.dict(os.environ, {'SUPERWORKER_HOME_DIR': str(self.home),
                                           'SUPERWORKER_PLUGINS_DIR': str(self.plugins)})
        env.start()
        self.addCleanup(env.stop)

    # ── helpers ──────────────────────────────────────────────────────────────
    def state(self, *args, cwd=None):
        return run_argv([STATE_MANAGE, *args], cwd=cwd or self.root, check=False)

    def sw(self, *args, cwd=None):
        return run_argv([SW, *args], cwd=cwd or self.root, check=False)

    def effective(self, *context, cwd=None):
        """`list`, read back as {key: (value, layer)} -- the tool's own answer, parsed.

        `context` is the read context a `list` may carry (`--cycle <id>` / `--node <id>`): the narrow
        layers only join the resolution when they are named. The answer is one JSON document, one
        key per line, so the whole stdout parses in one `json.loads`; the layer is the layer's own
        word (`project` / `cycle` / `global` / `node` / `builtin`), and the value arrives typed --
        a count is a number, a switch is a word.
        """
        proc = self.state('config', 'list', *context, cwd=cwd)
        self.assertEqual(0, proc.returncode, proc.stderr)
        doc = json.loads(proc.stdout)
        return {key: (cell['value'], cell['source']) for key, cell in doc.items()}

    def set_(self, key, value, *extra, cwd=None):
        return self.state('config', 'set', key, value, *extra, cwd=cwd)

    def unset(self, key, *extra, cwd=None):
        return self.state('config', 'unset', key, *extra, cwd=cwd)

    def write_project(self, body: str):
        (self.ledger / 'config.json').write_text(body, encoding='utf-8')

    def read_project(self):
        return self.read_file(self.ledger / 'config.json')

    def read_file(self, path: Path):
        self.assertTrue(path.is_file(), f'{path} is not there')
        return json.loads(path.read_text(encoding='utf-8'))

    def read_state(self):
        return self.read_file(self.ledger / 'state.json')

    # ── the chain ────────────────────────────────────────────────────────────
    def test_no_file_anywhere_reads_as_the_factory_defaults(self):
        values = self.effective()
        self.assertEqual(3, values['max_agents'][0])
        self.assertEqual('full', values['test_tier'][0])
        # The sandbox is not a git checkout, so the conditional default lands on `off`.
        self.assertEqual('off', values['worktree_mode'][0])
        # The declared pair: the switch's own default is a value, the number's is "not configured".
        self.assertEqual('on', values['sandbox_on'][0])
        self.assertIsNone(values['sandbox_number'][0])
        self.assertEqual({'builtin'}, {layer for _, layer in values.values()},
                         'with no file anywhere, every value must be reported as the factory one')
        # The document's own shape: one key per line, the cell spelled under its name, the layer
        # as the layer's own word -- a parser reads the whole stdout as one JSON value.
        proc = self.state('config', 'list')
        self.assertIn('  "max_agents": {"value": 3, "source": "builtin"}', proc.stdout)

    def test_a_folded_knob_is_written_through_the_cycle_layer_only(self):
        """A folded knob takes the cycle layer only: `config set spawner dsh --cycle c1` lands on
        the line record's `policies` cell (whose one writer takes it), a wide write of the same
        name is refused, a wide `list` leaves it out, and a wide `get` refuses naming the flag."""
        self.assertEqual(0, self.state('cycle', 'create', 'c1').returncode)

        wide = self.set_('spawner', 'dsh')
        self.assertNotEqual(0, wide.returncode, 'a wide write of a folded knob is refused')
        self.assertIn('spawner', wide.stderr)
        self.assertIn('does not take the', wide.stderr)
        self.assertIn('it takes: cycle', wide.stderr,
                      'the refusal names the one layer the knob takes')
        self.assertFalse((self.ledger / 'config.json').exists(),
                         'a refused write leaves no file behind')

        # The wide reading does not answer for it either: `list` leaves it out, and `get` says
        # what is missing instead of printing a dash that would read as "unset".
        self.assertNotIn('spawner', self.effective())
        refused = self.state('config', 'get', 'spawner')
        self.assertNotEqual(0, refused.returncode)
        self.assertIn('takes the cycle layer only', refused.stderr)
        self.assertIn('--cycle', refused.stderr)

        accepted = self.set_('spawner', 'dsh', '--cycle', 'c1')
        self.assertEqual(0, accepted.returncode, accepted.stderr)
        self.assertEqual({'spawner': 'dsh'},
                         self.read_state()['cycles'][0]['policies'],
                         'the cycle layer rides on the record, whose one writer takes the value')
        self.assertEqual(('dsh', 'cycle'), self.effective('--cycle', 'c1')['spawner'])
        self.assertNotIn('spawner', self.effective(),
                         'a reading that names no line still does not answer for the folded knob')
        self.assertEqual('dsh\n',
                         self.state('config', 'get', 'spawner', '--cycle', 'c1').stdout)

        self.assertEqual(0, self.unset('spawner', '--cycle', 'c1').returncode)
        self.assertEqual({}, self.read_state()['cycles'][0].get('policies') or {},
                         'unset drops the entry, it does not write the default down')

    def test_config_help_names_each_built_in_knobs_own_layers(self):
        """The group help enumerates the layers knob by knob, off the table itself: every
        built-in name is named, and the sentence each width carries is the cell's own answer
        (`spawner` the line layer alone, `starter_preset` the global layer alone, `model` the
        line and project layers, the chain knobs all four)."""
        from cases_knobs import knobs
        proc = self.state('config', '--help')
        self.assertEqual(0, proc.returncode, proc.stderr)
        text = proc.stdout
        for key in knobs().BUILTIN:
            self.assertIn(key, text, f'the layer enumeration must name {key}')
        for sentence in (
            '`max_agents` and `answer` take the two wide layers (project, global)',
            '`starter_preset` takes the global layer alone',
            '`when_shelved`, `parallel` and `worktree_mode` take cycle, project, global',
            '`node_review_rounds` and `on_review_limit` take all four',
            '`model` takes cycle and project (the wide read answers the route this line inherits)',
            '`spawner` takes only the line layer (`--cycle <id>`)',
        ):
            self.assertIn(sentence, text, 'the per-knob enumeration must state the width')

    def test_config_set_and_unset_help_state_the_write_layer_criteria(self):
        """`set` / `unset` write exactly one layer, and their help says what follows from that:
        the key candidates are the whole table, but a key whose cell does not take the target
        layer is refused by the write -- the line-only knob behind `--cycle <id>`, the
        global-only one behind `--global` (the write side, not the help, is the door)."""
        for verb in ('set', 'unset'):
            proc = self.state('config', verb, '--help')
            self.assertEqual(0, proc.returncode, proc.stderr)
            text = ' '.join(proc.stdout.split())
            self.assertIn('exactly one layer', text)
            self.assertIn('a line-only knob such as `spawner` needs `--cycle <id>`', text)
            self.assertIn('a global-only one such as `starter_preset` needs `--global`', text)

    def test_describe_answers_no_roster_block(self):
        """The wide `describe` names the knobs in force and the guides that hold, and nothing
        else: A's host-routing roster has no block here (its words are recorded pending, and no
        knob of this table is named roster)."""
        proc = self.state('config', 'describe', '--all')
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertNotIn('roster', proc.stdout)

    def test_config_set_takes_a_flag_shaped_value_after_the_terminator(self):
        """`--` ends the flags on a settings line too: a value that starts with a dash travels
        whole once it is past the terminator, and the layer write records it as it was named."""
        proc = self.set_('model', '--', '--provider/x')
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual('--provider/x\n', self.state('config', 'get', 'model').stdout)

    def test_when_shelved_reads_the_whole_chain(self):
        """`when_shelved` is a chain knob, in the same grades as the width: a line that states no
        answer inherits the project layer, then the machine layer, then the factory `stop` -- and
        the line's own slot still rides on the record, written through `--cycle`."""
        self.assertEqual(0, self.state('cycle', 'create', 'c1').returncode)

        # The factory `stop` underneath, in every reading that names no narrower layer.
        self.assertEqual(('stop', 'builtin'), self.effective()['when_shelved'])
        self.assertEqual(('stop', 'builtin'),
                         self.effective('--cycle', 'c1')['when_shelved'])

        self.assertEqual(0, self.set_('when_shelved', 'continue', '--global').returncode)
        self.assertEqual(('continue', 'global'),
                         self.effective()['when_shelved'])
        self.assertEqual(('continue', 'global'),
                         self.effective('--cycle', 'c1')['when_shelved'],
                         'a line that states no answer inherits the machine layer')

        self.assertEqual(0, self.set_('when_shelved', 'stop').returncode)
        self.assertEqual(('stop', 'project'),
                         self.effective()['when_shelved'])
        self.assertEqual(('stop', 'project'),
                         self.effective('--cycle', 'c1')['when_shelved'],
                         'the project layer covers the machine one')

        self.assertEqual(0, self.set_('when_shelved', 'continue', '--cycle', 'c1').returncode)
        self.assertEqual(('continue', 'cycle'),
                         self.effective('--cycle', 'c1')['when_shelved'],
                         'the line\'s own slot is the narrowest layer, so it wins')
        self.assertEqual({'when_shelved': 'continue'},
                         self.read_state()['cycles'][0]['policies'])
        self.assertEqual(('stop', 'project'),
                         self.effective()['when_shelved'],
                         'a wide reading carries no line slot')

        self.assertEqual(0, self.unset('when_shelved', '--cycle', 'c1').returncode)
        self.assertEqual(('stop', 'project'),
                         self.effective('--cycle', 'c1')['when_shelved'],
                         'unset steps back to the fall-through, it does not pin the factory value')

    def test_parallel_reads_the_whole_chain(self):
        """`parallel` is a chain knob: a line that states no width inherits the project layer, then
        the machine layer, then the factory 1 -- and the line's own slot sits on top of that
        fall-through. A wide write of the same name is a real write now, not a refusal."""
        self.assertEqual(0, self.state('cycle', 'create', 'c1').returncode)

        # The factory 1 underneath, in every reading that names no narrower layer.
        self.assertEqual((1, 'builtin'), self.effective()['parallel'])
        self.assertEqual((1, 'builtin'), self.effective('--cycle', 'c1')['parallel'])

        self.assertEqual(0, self.set_('parallel', '4', '--global').returncode)
        self.assertEqual((4, 'global'), self.effective()['parallel'])
        self.assertEqual((4, 'global'),
                         self.effective('--cycle', 'c1')['parallel'],
                         'a line that states no width inherits the machine layer')

        self.assertEqual(0, self.set_('parallel', '3').returncode)
        self.assertEqual((3, 'project'), self.effective()['parallel'])
        self.assertEqual((3, 'project'),
                         self.effective('--cycle', 'c1')['parallel'],
                         'the project layer covers the machine one')

        self.assertEqual(0, self.set_('parallel', '2', '--cycle', 'c1').returncode)
        self.assertEqual((2, 'cycle'), self.effective('--cycle', 'c1')['parallel'],
                         'the line\'s own slot is the narrowest layer, so it wins')
        self.assertEqual({'parallel': 2}, self.read_state()['cycles'][0]['policies'])
        self.assertEqual((3, 'project'), self.effective()['parallel'],
                         'a wide reading carries no line slot')

        self.assertEqual(0, self.unset('parallel', '--cycle', 'c1').returncode)
        self.assertEqual((3, 'project'),
                         self.effective('--cycle', 'c1')['parallel'],
                         'unset steps back to the fall-through, it does not pin the factory value')

    def test_the_line_knobs_read_their_kinds(self):
        """One line knob per kind boundary: the word knob with a vocabulary refuses a word off it,
        and `unset` is how an entry is dropped. A retired policy word (`stop_after_nodes`) refuses
        like any unknown key."""
        self.assertEqual(0, self.state('cycle', 'create', 'c1').returncode)
        self.assertEqual(0, self.set_('when_shelved', 'continue', '--cycle', 'c1').returncode)
        self.assertEqual(0, self.set_('spawner', 'dsh', '--cycle', 'c1').returncode)
        policies = self.read_state()['cycles'][0]['policies']
        self.assertEqual({'when_shelved': 'continue', 'spawner': 'dsh'}, policies)

        for key, value in (('when_shelved', 'maybe'), ('stop_after_nodes', '3'),
                           ('spawner', 'claude'), ('parallel', '1.5')):
            with self.subTest(key=key, value=value):
                refused = self.set_(key, value, '--cycle', 'c1')
                self.assertNotEqual(0, refused.returncode, f'{key}={value} must be refused')
                self.assertIn(key, refused.stderr)
        self.assertEqual({'when_shelved': 'continue', 'spawner': 'dsh'},
                         self.read_state()['cycles'][0]['policies'],
                         'a refused write leaves the line record untouched')

    def test_the_model_route_takes_the_line_layer_and_the_project_layer(self):
        """`model` is a chain knob: `--cycle <id>` carries the line's own route on top, a wide write
        lands on the project layer and a wide read answers the route the line inherits -- and a
        word route is free text, so any word is a route."""
        self.assertEqual(0, self.state('cycle', 'create', 'c1').returncode)
        self.assertEqual(0, self.set_('model', 'prov/line', '--cycle', 'c1').returncode)
        self.assertEqual({'model': 'prov/line'}, self.read_state()['cycles'][0]['policies'])
        self.assertEqual(('prov/line', 'cycle'), self.effective('--cycle', 'c1')['model'])

        self.assertEqual(0, self.set_('model', 'prov/project').returncode)
        self.assertEqual(('prov/project', 'project'),
                         self.effective()['model'],
                         'the project layer answers the route every line inherits')
        self.assertEqual(('prov/line', 'cycle'), self.effective('--cycle', 'c1')['model'],
                         "the line's own slot sits on top of the project's fall-through")

        self.assertEqual(0, self.unset('model', '--cycle', 'c1').returncode)
        self.assertEqual(('prov/project', 'project'),
                         self.effective('--cycle', 'c1')['model'],
                         'unset steps back to the fall-through, it does not pin anything')

    def test_a_setting_takes_the_two_wide_layers_only(self):
        """`--node` and `--cycle` are refused for a core setting, naming the layers it does take: a
        value there would be one nothing could ever read."""
        self.assertEqual(0, self.state('cycle', 'create', 'c1').returncode)
        for extra in (('--cycle', 'c1'), ('--node', NODE)):
            with self.subTest(layer=extra[0]):
                refused = self.set_('max_agents', '4', *extra)
                self.assertNotEqual(0, refused.returncode, f'max_agents accepted {extra[0]}')
                self.assertIn('max_agents', refused.stderr)
                self.assertIn('project, global', refused.stderr,
                              'the refusal names the layers the knob takes')
        self.assertFalse((self.ledger / 'config.json').exists(), 'a refused write wrote a file')
        self.assertEqual({}, self.read_state()['cycles'][0].get('policies') or {},
                         'a refused cycle-layer write still landed on the record')

    def test_a_declared_knob_takes_only_the_layers_its_declaration_names(self):
        """A declaration may narrow its own knob (`layers: ["project"]`): the write side obeys that
        cell, so `--node` and `--cycle` are refused naming what it takes, and `--project` lands."""
        folder = self.plugins / 'narrow'
        folder.mkdir()
        (folder / 'impl.py').write_text('def offer(ctx):\n    return None\n', encoding='utf-8')
        (folder / 'plugin.json').write_text(json.dumps({
            'name': 'narrow', 'timing': 'close', 'action': 'insert',
            'knobs': {'narrow_limit': {'kind': 'number', 'layers': ['project'], 'default': None}},
        }), encoding='utf-8')

        for extra in (('--cycle', 'c1'), ('--node', NODE)):
            with self.subTest(layer=extra[0]):
                refused = self.set_('narrow_limit', '5', *extra)
                self.assertNotEqual(0, refused.returncode, f'narrow_limit accepted {extra[0]}')
                self.assertIn('narrow_limit', refused.stderr)
                self.assertIn('does not take the', refused.stderr)
                self.assertIn('it takes: project', refused.stderr,
                              'the refusal names the one layer the declaration kept')
        self.assertFalse((self.ledger / 'config.json').exists(), 'a refused write wrote a file')

        accepted = self.set_('narrow_limit', '5')
        self.assertEqual(0, accepted.returncode, accepted.stderr)
        self.assertEqual((5, 'project'), self.effective()['narrow_limit'])

    def test_the_whole_chain_resolves_narrowest_first(self):
        """Four layers, one key: each write covers the wider ones, and each `unset` steps back.

        The key is the **declared** number knob: a knob a plugin declares takes every layer, which
        is what the chain is for. (A core setting takes the two wide ones, and the case above pins
        that.)
        """
        self.assertEqual(0, self.set_('sandbox_number', '5', '--global').returncode)

        self.assertEqual(0, self.set_('sandbox_number', '4').returncode)
        self.assertEqual((4, 'project'), self.effective()['sandbox_number'])

        self.assertEqual(0, self.state('cycle', 'create', 'c1').returncode)
        self.assertEqual(0, self.set_('sandbox_number', '2', '--cycle', 'c1').returncode)
        self.assertEqual((2, 'cycle'), self.effective('--cycle', 'c1')['sandbox_number'])

        self.assertEqual(0, self.set_('sandbox_number', '7', '--node', NODE).returncode)
        self.assertEqual((7, 'node'),
                         self.effective('--node', NODE)['sandbox_number'])

        self.assertEqual(0, self.unset('sandbox_number', '--node', NODE).returncode)
        self.assertEqual((2, 'cycle'), self.effective('--cycle', 'c1')['sandbox_number'])
        self.assertEqual(0, self.unset('sandbox_number', '--cycle', 'c1').returncode)
        self.assertEqual((4, 'project'), self.effective()['sandbox_number'])
        self.assertEqual(0, self.unset('sandbox_number').returncode)
        self.assertEqual((5, 'global'), self.effective()['sandbox_number'])
        self.assertEqual(0, self.unset('sandbox_number', '--global').returncode)
        self.assertEqual((None, 'builtin'), self.effective()['sandbox_number'],
                         'a knob with no factory value steps back to "not configured"')

    def test_a_global_get_answers_the_machine_layer_alone(self):
        """`config get --global` stops the chain at the machine layer: the person's own default,
        before any project states anything. The project layer's word and a line's own slot are not
        part of that reading, and a knob the machine layer cannot carry is refused, not guessed."""
        self.assertEqual(0, self.set_('max_agents', '4', '--global').returncode)
        self.assertEqual(0, self.set_('max_agents', '5').returncode,
                         'the project layer states the same name too')
        self.assertEqual(0, self.state('cycle', 'create', 'c1').returncode)
        self.assertEqual(0, self.set_('parallel', '2', '--cycle', 'c1').returncode)

        self.assertEqual('4\n', self.state('config', 'get', 'max_agents', '--global').stdout,
                         'the machine layer answers, not the project one that covers it')
        self.assertEqual('1\n', self.state('config', 'get', 'parallel', '--global').stdout,
                         'the line\'s own slot does not join: the factory 1 shows')
        self.assertEqual('2\n', self.state('config', 'get', 'parallel', '--cycle', 'c1').stdout,
                         'the same knob still answers on the layer that carries it')

        self.assertEqual('stop\n', self.state('config', 'get', 'when_shelved', '--global').stdout,
                         'a chain knob answers on the machine layer: the factory stop shows')
        refused = self.state('config', 'get', 'spawner', '--global')
        self.assertNotEqual(0, refused.returncode,
                            'a folded knob takes the cycle layer only: the machine layer has '
                            'no answer for it')
        self.assertIn('does not take the global layer', refused.stderr)
        self.assertIn('it takes: cycle', refused.stderr)

    def test_a_global_list_names_the_machine_layer_alone(self):
        """`config list --global` lists what the machine layer carries, and nothing any narrower
        layer states on top: the layer's word where it states one, the factory value where it does
        not, and the line's own knobs left out (they are behind `--cycle`)."""
        self.assertEqual(0, self.set_('test_tier', 'minimal', '--global').returncode)
        self.assertEqual(0, self.set_('test_tier', 'full').returncode)
        self.assertEqual(0, self.state('cycle', 'create', 'c1').returncode)
        self.assertEqual(0, self.set_('sandbox_number', '2', '--cycle', 'c1').returncode)
        self.assertEqual(0, self.set_('sandbox_number', '7', '--node', NODE).returncode)

        values = self.effective('--global')
        self.assertEqual(('minimal', 'global'), values['test_tier'],
                         'the machine layer\'s word, though the project one states it too')
        self.assertEqual((3, 'builtin'), values['max_agents'],
                         'a knob the layer takes but does not state rests on the factory value')
        self.assertEqual((None, 'builtin'), values['sandbox_number'],
                         'a knob with no factory value reads as not configured here')
        self.assertEqual(('stop', 'builtin'), values['when_shelved'],
                         'a chain knob the layer takes but does not state rests on the factory')
        self.assertNotIn('spawner', values,
                         'the folded knob takes the cycle layer, not the machine one')

    def test_a_write_lands_on_exactly_one_layer(self):
        """`set` names one layer and writes it; everything else stays as it was."""
        self.assertEqual(0, self.set_('max_agents', '4').returncode)
        written = self.set_('max_agents', '5', '--global')
        self.assertEqual(0, written.returncode, written.stderr)
        self.assertEqual({'max_agents': 5}, self.read_file(self.home / '.superworker' / 'config.json'))
        self.assertEqual({'max_agents': 4}, self.read_project(),
                         'writing the global layer must not disturb the project one')
        self.assertIn('effective max_agents = 4 (from project .superworker/config.json)', written.stdout,
                      'a write that is not in force must say so, and say what is in force')

        self.assertEqual(0, self.set_('sandbox_number', '7', '--node', NODE).returncode)
        self.assertEqual({'sandbox_number': 7}, self.read_file(self.ledger / 'nodes' / NODE
                                                               / 'config.json'))
        self.assertEqual({'max_agents': 4}, self.read_project(),
                         'writing the node layer must not disturb the project one')

        self.assertEqual(0, self.state('cycle', 'create', 'c1').returncode)
        self.assertEqual(0, self.set_('sandbox_number', '2', '--cycle', 'c1').returncode)
        self.assertEqual({'sandbox_number': 2}, self.read_state()['cycles'][0]['policies'],
                         'the cycle layer rides on the record, whose one writer takes the value')
        self.assertEqual({'max_agents': 4}, self.read_project(),
                         'writing the cycle layer must not open the project layer')

    def test_the_node_layer_is_one_nodes_own_file(self):
        """`<project>/.superworker/nodes/<id>/config.json`: a file, not a record lookup -- an id the graph does
        not know still has a layer, and it is read only when that node is named."""
        self.assertFalse((self.ledger / 'nodes' / NODE).exists())
        proc = self.set_('sandbox_number', '7', '--node', NODE)
        self.assertEqual(0, proc.returncode, proc.stderr)

        path = self.ledger / 'nodes' / NODE / 'config.json'
        self.assertTrue(path.is_file(), 'the node layer is not where a reader looks for it')
        self.assertEqual({'sandbox_number': 7}, self.read_file(path))
        self.assertEqual('-\n', self.state('config', 'get', 'sandbox_number').stdout,
                         'the node layer must not join a reading that names no node')
        self.assertEqual('7\n',
                         self.state('config', 'get', 'sandbox_number', '--node', NODE).stdout)

    def test_the_cycle_layer_rides_on_the_cycle_record(self):
        self.assertEqual(0, self.state('cycle', 'create', 'c1').returncode)
        self.assertEqual(0, self.set_('sandbox_number', '2', '--cycle', 'c1').returncode)

        self.assertEqual({'sandbox_number': 2},
                         self.read_state()['cycles'][0].get('policies'))
        self.assertFalse((self.ledger / 'config.json').exists(),
                         'a cycle-layer write must not create the project layer')
        self.assertEqual('2\n',
                         self.state('config', 'get', 'sandbox_number', '--cycle', 'c1').stdout)

        self.assertEqual(0, self.unset('sandbox_number', '--cycle', 'c1').returncode)
        self.assertEqual({}, self.read_state()['cycles'][0].get('policies') or {},
                         'unset drops the entry, it does not write the default down')

    def test_an_unknown_cycle_id_is_refused(self):
        """A read with that line in context and a write into it both need the line to exist."""
        for verb in (('list',), ('set', 'sandbox_number', '2')):
            with self.subTest(verb=verb):
                proc = self.state('config', *verb, '--cycle', 'nope')
                self.assertNotEqual(0, proc.returncode, f'{" ".join(verb)} accepted an unknown id')
                self.assertIn('nope', proc.stderr)

    def test_the_four_kinds_are_settable_and_readable(self):
        """One knob per kind, one write each, and one reading that gives every value with its layer."""
        cases = (('max_agents', '4', 4, 'integer'), ('test_tier', 'minimal', 'minimal', 'word'),
                 ('sandbox_number', '12.5', 12.5, 'number'), ('sandbox_on', 'off', 'off', 'switch'))
        for key, value, _read_back, kind in cases:
            with self.subTest(kind=kind, key=key):
                proc = self.set_(key, value)
                self.assertEqual(0, proc.returncode, proc.stderr)
        values = self.effective()
        for key, _value, read_back, kind in cases:
            with self.subTest(read_back=kind):
                self.assertEqual((read_back, 'project'), values[key])
        self.assertEqual({'max_agents': 4, 'test_tier': 'minimal',
                          'sandbox_number': 12.5, 'sandbox_on': 'off'}, self.read_project(),
                         'each kind is written as its own JSON shape, not as the string typed')

    def test_get_prints_the_value_and_nothing_else(self):
        self.assertEqual(0, self.set_('test_tier', 'minimal').returncode)
        proc = self.state('config', 'get', 'test_tier')
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual('minimal\n', proc.stdout)
        self.assertEqual('-\n', self.state('config', 'get', 'sandbox_number').stdout,
                         'a knob with no value and no factory value prints the dash')

    def test_worktree_mode_follows_the_git_checkout(self):
        self.assertEqual('off', self.effective()['worktree_mode'][0])
        (self.root / '.git').mkdir()
        self.assertEqual('fork', self.effective()['worktree_mode'][0],
                         'the same project, one `.git` later, changes its own default')
        (self.root / '.git').rmdir()
        self.assertEqual('off', self.effective()['worktree_mode'][0])

    def test_worktree_mode_cycle_override_explicit_off_and_node_lookup(self):
        """Two cycles in one git project can run different `worktree_mode`s (`fork` vs explicit
        `off`): explicit `off` persists on the cycle record, `unset` restores inheritance, `--node`
        reads see the holding cycle's value, `--node` writes are still refused, and `cycle current`
        prints each line's effective `worktree_mode`."""
        (self.root / '.git').mkdir()
        n_fork = '11111111-0000-1111-2222-333344445555'
        n_off = '22222222-0000-1111-2222-333344445555'
        (self.ledger / 'ideas.json').write_text(json.dumps({
            'nodes': {
                n_fork: {'title': 'editor-task', 'status': 'todo', 'mode': 'auto', 'dependencies': []},
                n_off: {'title': 'plugin-task', 'status': 'todo', 'mode': 'auto', 'dependencies': []},
            },
        }), encoding='utf-8')
        self.assertEqual(0, self.state('cycle', 'start', 'c-fork', '--nodes', n_fork).returncode)
        self.assertEqual(0, self.state('cycle', 'start', 'c-off', '--nodes', n_off).returncode)

        # Global off -> project fork -> cycle explicit off.
        self.assertEqual(0, self.set_('worktree_mode', 'off', '--global').returncode)
        self.assertEqual(('off', 'global'), self.effective()['worktree_mode'])
        self.assertEqual(0, self.set_('worktree_mode', 'fork').returncode)
        self.assertEqual(('fork', 'project'), self.effective('--cycle', 'c-fork')['worktree_mode'])

        # Explicit `off` on c-off must persist as 'off' (not be treated as a clear sentinel).
        self.assertEqual(0, self.set_('worktree_mode', 'off', '--cycle', 'c-off').returncode)
        cycles = {c['id']: c for c in self.read_state()['cycles']}
        self.assertEqual('off', cycles['c-off']['policies']['worktree_mode'])
        self.assertEqual(('off', 'cycle'), self.effective('--cycle', 'c-off')['worktree_mode'])
        self.assertEqual(('off', 'cycle'), self.effective('--node', n_off)['worktree_mode'])
        self.assertEqual('off\n', self.state('config', 'get', 'worktree_mode', '--node', n_off).stdout)
        self.assertEqual(('fork', 'project'), self.effective('--node', n_fork)['worktree_mode'])
        self.assertEqual('fork\n', self.state('config', 'get', 'worktree_mode', '--node', n_fork).stdout)

        # `cycle current` surfaces each cycle's effective worktree_mode on its Policy line.
        cur = self.state('cycle', 'current')
        self.assertEqual(0, cur.returncode, cur.stderr)
        self.assertIn('worktree_mode=fork', cur.stdout)
        self.assertIn('worktree_mode=off', cur.stdout)

        # Node layer write is still refused (allowed read != allowed write).
        refused = self.set_('worktree_mode', 'off', '--node', n_fork)
        self.assertNotEqual(0, refused.returncode)
        self.assertIn('does not take the node layer', refused.stderr)

        # Unset drops the cycle override and restores project inheritance (`fork`).
        self.assertEqual(0, self.unset('worktree_mode', '--cycle', 'c-off').returncode)
        cycles = {c['id']: c for c in self.read_state()['cycles']}
        self.assertNotIn('worktree_mode', cycles['c-off'].get('policies') or {})
        self.assertEqual(('fork', 'project'), self.effective('--node', n_off)['worktree_mode'])

        # Direct cycle policy parser also preserves explicit 'off' for worktree_mode while keeping
        # 'off' as clearing word for parallel.
        from harness import CONDUCT_DIR, shared_loader
        pkg = shared_loader().load_by_path('sw_state_wt_parse', CONDUCT_DIR / 'state' / '__init__.py',
                                           package_dir=CONDUCT_DIR / 'state', register=True, fresh=True)
        self.assertEqual('off', pkg.cycles._parse_policy_value('worktree_mode', 'off'))
        self.assertIsNone(pkg.cycles._parse_policy_value('parallel', 'off'))

    def test_short_node_prefix_resolves_cycle_and_node_layers_together(self):
        """A unique short node prefix (e.g. 8-char UUID prefix) resolves to the full node id so
        `config get/list/describe --node <short>` reads both the holding cycle's layer and the
        node's own layer, while an ambiguous prefix is refused loudly."""
        (self.root / '.git').mkdir()
        full_a = '7af9d990-0f54-4573-bf6a-bdbaa5f50b36'
        full_b = '7af9ffff-0f54-4573-bf6a-bdbaa5f50b36'
        (self.ledger / 'ideas.json').write_text(json.dumps({
            'nodes': {
                full_a: {'title': 'edit-a', 'status': 'todo', 'mode': 'auto', 'dependencies': []},
                full_b: {'title': 'edit-b', 'status': 'todo', 'mode': 'auto', 'dependencies': []},
            },
        }), encoding='utf-8')
        self.assertEqual(0, self.set_('worktree_mode', 'off').returncode)
        self.assertEqual(0, self.state('cycle', 'start', 'edit', '--nodes', full_a).returncode)
        self.assertEqual(0, self.set_('worktree_mode', 'fork', '--cycle', 'edit').returncode)
        self.assertEqual(0, self.set_('node_review_rounds', '2', '--node', full_a).returncode)

        short = full_a[:8]
        self.assertEqual('fork\n', self.state('config', 'get', 'worktree_mode', '--node', short).stdout)
        self.assertEqual(('fork', 'cycle'), self.effective('--node', short)['worktree_mode'])
        self.assertEqual((2, 'node'), self.effective('--node', short)['node_review_rounds'])
        desc = self.state('config', 'describe', 'worktree_mode', 'node_review_rounds', '--node', short)
        self.assertEqual(0, desc.returncode, desc.stderr)
        self.assertIn('value: fork (from cycle edit)', desc.stdout)
        self.assertIn(f'value: 2 (from node {short})', desc.stdout)

        ambiguous = self.state('config', 'get', 'worktree_mode', '--node', '7af9')
        self.assertNotEqual(0, ambiguous.returncode)
        self.assertIn('matches multiple nodes', ambiguous.stderr)

    # ── what the CLI prints / where it writes ────────────────────────────────
    def test_the_global_layer_needs_no_project_at_all(self):
        """The global layer travels with the person: standing somewhere with no `.superworker/` should still
        allow a write and a read back."""
        self.assertFalse((self.base / '.superworker').exists())
        proc = self.set_('max_agents', '4', '--global', cwd=self.base)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual('4\n', self.state('config', 'get', 'max_agents', cwd=self.base).stdout)
        self.assertFalse((self.base / '.superworker').exists(),
                         'writing the global layer must not conjure a project ledger')

    def test_the_written_shape_is_a_flat_object_of_named_keys(self):
        self.assertEqual(0, self.set_('test_tier', 'minimal').returncode)
        self.assertEqual({'test_tier': 'minimal'}, self.read_project())

    def test_sw_forwards_the_verb(self):
        self.assertEqual('full\n', self.sw('config', 'get', 'test_tier').stdout)

    # ── refusals ─────────────────────────────────────────────────────────────
    def test_a_value_the_kind_refuses_is_refused_before_anything_is_written(self):
        refusals = (('max_agents', '0'), ('max_agents', 'three'), ('max_agents', 'True'),
                    ('test_tier', 'ful'), ('test_tier', 'off'), ('sandbox_on', 'maybe'),
                    ('sandbox_number', '-2'))
        for key, value in refusals:
            with self.subTest(key=key, value=value):
                proc = self.set_(key, value)
                self.assertNotEqual(0, proc.returncode, f'{key}={value} must be refused')
                self.assertIn(key, proc.stderr)
                self.assertFalse((self.ledger / 'config.json').exists(),
                                 'a refused write leaves no file behind')

    def test_an_unknown_key_is_refused(self):
        proc = self.set_('nope', '1')
        self.assertNotEqual(0, proc.returncode)
        self.assertIn('nope', proc.stderr)
        self.assertIn('choose from', proc.stderr, 'the refusal lists the keys that do exist')
        self.assertFalse((self.ledger / 'config.json').exists(),
                         'a refused write leaves no file behind')

    def test_the_key_positional_is_compiled_from_the_merged_table(self):
        """`set` / `get` / `unset` share one `key` positional and it carries no hand-kept name
        list: the metavar and the choices are compiled at run time off the merged table -- the
        knob the throwaway declaration installs shows up beside the built-ins -- and a word off
        that list refuses with the parser's own invalid-choice sentence, naming `key`."""
        page = self.state('config', 'set', '--help')
        self.assertEqual(0, page.returncode, page.stderr)
        self.assertIn('sandbox_number', page.stdout,
                      'the declared knob is on the page, off the same merged table the write '
                      'side judges with')
        self.assertIn('{answer,', page.stdout,
                      'the metavar is the table\'s candidates, not a bare word')

        refused = self.set_('nope', '1')
        self.assertNotEqual(0, refused.returncode)
        self.assertIn("argument key: invalid choice: 'nope'", refused.stderr)
        self.assertRegex(refused.stderr, r"choose from (?:'answer', 'max_agents'|answer, max_agents)",
                         'the candidates are the table\'s, in its own sorted order')

    def test_a_refusal_names_the_words_the_key_takes(self):
        """A refusal has to spell out the values it takes: naming that vocabulary in the error is how
        a human knows what to change it to."""
        word = self.set_('test_tier', 'ful')
        self.assertNotEqual(0, word.returncode)
        self.assertIn("['full', 'minimal']", word.stderr)

        switch = self.set_('sandbox_on', 'maybe')
        self.assertNotEqual(0, switch.returncode)
        self.assertIn('on or off', switch.stderr)

    def test_a_value_off_the_table_on_disk_is_reported_not_swallowed(self):
        """A value written wrongly on disk must not quietly fall back to the default: that makes the
        key look "never configured" when it is in fact configured wrongly."""
        self.write_project('{"max_agents": "three"}')
        proc = self.state('config', 'get', 'max_agents')
        self.assertNotEqual(0, proc.returncode)
        self.assertIn('max_agents', proc.stderr)
        self.assertIn('config.json', proc.stderr, 'the complaint must name the file to go fix')

    def test_a_quoted_number_on_disk_is_the_same_number(self):
        """`integer` only asks "is this a positive whole number": `"3"` on disk and 3 on disk go by
        the same rule.

        The command line hands over a string and the disk hands over a JSON value, and both inputs
        come through the same door -- a kind's boundary lives in one place, so what is let through
        here is exactly "the shape that writes back the same".
        """
        self.write_project('{"max_agents": "3"}')

        proc = self.state('config', 'get', 'max_agents')

        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual('3\n', proc.stdout)

    def test_a_key_this_tool_does_not_own_survives_a_write(self):
        self.write_project('{"something_else": 1}')
        proc = self.state('config', 'list')
        self.assertEqual(0, proc.returncode, 'an unknown key is not fatal')
        self.assertIn('something_else', proc.stderr, 'it is worth one warning')

        self.assertEqual(0, self.set_('test_tier', 'minimal').returncode)
        self.assertEqual({'something_else': 1, 'test_tier': 'minimal'}, self.read_project(),
                         'the tool must not drop keys it does not own')

    def test_a_ledger_nobody_initialized_refuses_the_project_layer(self):
        raw = self.base / 'raw'
        (raw / '.superworker').mkdir(parents=True)         # the shape, none of the markers
        proc = self.state('config', 'set', 'test_tier', 'minimal', cwd=raw)
        self.assertNotEqual(0, proc.returncode)
        self.assertIn('init', proc.stderr, 'the refusal must hand over the command that fixes it')
        self.assertFalse((raw / '.superworker' / 'config.json').exists())

    # ── init ─────────────────────────────────────────────────────────────────
    def test_init_lands_the_starter_fields_and_never_clobbers_them(self):
        fresh = self.base / 'fresh'
        fresh.mkdir()
        init = self.state('init', '--project', str(fresh), '--no-own-repo', cwd=fresh)
        self.assertEqual(0, init.returncode, init.stderr)
        blank = fresh / '.superworker' / 'config.json'
        self.assertTrue(blank.is_file(), 'init puts the file where a reader will find it')
        # The machine's effective starter fields land whole, in the record writers' byte rule
        # (indent-2 JSON, LF, no trailing newline): the project is born stating them, decoupled
        # from the machine's `starter_preset` from that moment on. The sandboxed home is empty,
        # so the effective fields are the factory `general` table.
        self.assertIn('(written with the general starter preset; '
                      '`sw config set` is how to change one)', init.stdout)
        self.assertIn('Starter preset: general (landed into config.json; later changes of the '
                      'global starter preset never reach back)', init.stdout)
        self.assertEqual('{\n  "code": "off",\n  "node_review_rounds": 0,\n'
                         '  "worktree_mode": "off"\n}',
                         blank.read_text(encoding='utf-8'),
                         'the preset\'s fields land explicitly, in the one byte rule of a record')

        self.assertEqual(0, self.set_('test_tier', 'minimal', cwd=fresh).returncode)
        again = self.state('init', '--project', str(fresh), '--no-own-repo', cwd=fresh)
        self.assertEqual(0, again.returncode, again.stderr)
        self.assertEqual('minimal\n', self.state('config', 'get', 'test_tier', cwd=fresh).stdout,
                         're-running init is idempotent and must not wipe what was written')
        self.assertIn('Starter preset: not landed (config.json was already there — re-init and '
                      'global starter-preset changes never overwrite it)', again.stdout)


class TestDescribe(unittest.TestCase):
    """`config describe`: one scope's knobs in force, and the guides that hold.

    The word walks the same merged table `list` answers from, and what it adds is the zero-leak
    default -- a knob whose declaring plugin is dormant this round stays out of the default
    listing, while the top switch itself stays listed whatever it reads -- plus the `guides:` block
    and the starter preset's tail notice. The kit is a throwaway plugin, so nothing here names a
    shipped one; `SUPERWORKER_HOME_DIR` is the same sandbox the other cases build, which also keeps
    the `{lang}` resolution and the machine's language record inside the fixture.
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sw-describe-')
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / 'proj'
        self.home = self.base / 'home'
        self.home.mkdir()
        self.ledger = init_markers(self.root)
        self.plugins = self.base / 'plugins'
        _install_describe_kit(self.plugins)
        env = mock.patch.dict(os.environ, {'SUPERWORKER_HOME_DIR': str(self.home),
                                           'SUPERWORKER_PLUGINS_DIR': str(self.plugins)})
        env.start()
        self.addCleanup(env.stop)

    def state(self, *args):
        return run_argv([STATE_MANAGE, *args], cwd=self.root, check=False)

    def describe(self, *args):
        proc = self.state('config', 'describe', *args)
        self.assertEqual(0, proc.returncode, proc.stderr)
        return proc.stdout

    def write_project(self, body: str):
        (self.ledger / 'config.json').write_text(body, encoding='utf-8')

    def test_the_face_answers_kind_default_layers_value_and_source(self):
        """One knob per block -- its summary line, its kind with its vocabulary, its factory
        default, its layers, and the value in force with the layer it came from -- blank-line
        separated, and an unknown key refused at the same gate every settings verb shares. The
        default answer carries the facts and leaves the meanings out; `--verbose` adds them back,
        the knob summaries and the guides' one-line descriptions together."""
        self.write_project('{"describe_tier": "minimal"}')
        out = self.describe()
        self.assertIn('  word: full / minimal — default: full — layers: node, cycle, project, '
                      'global\n  value: minimal (from project .superworker/config.json)', out)
        self.assertIn('\n\ndescribe_kit\n  switch — default: on', out,
                      'one blank line between two knob blocks; a knob with no summary spells '
                      'its name bare')
        self.assertIn('  integer — default: 2 — layers: node, cycle, project, global\n'
                      '  value: 2 (from factory default)', out,
                      'the child plugin\'s knob answers, its chain holding')
        self.assertIn('  value: None (from factory default)', out,
                      'a knob with no factory value answers None, spelled the way the chain spells it')
        refused = self.state('config', 'describe', 'nope')
        self.assertNotEqual(0, refused.returncode)
        self.assertIn("invalid choice: 'nope'", refused.stderr)

        # The meanings ride behind --verbose, on the knobs and on the guides alike.
        self.assertNotIn(' — how many subagents', out, 'the default answer leaves the meanings out')
        self.assertNotIn(' — the kit reading', out, 'the guides\' summaries sit behind --verbose too')
        loud = self.describe('--verbose')
        self.assertIn('max_agents — how many subagents one session may have in flight at once\n',
                      loud)
        self.assertIn('/describable/docs/zh/kit.md — the kit reading', loud)
        self.assertIn('/describable/docs/plain.md — one file, no placeholder', loud)
    def test_a_switched_off_kit_hides_its_knobs_but_not_the_switch(self):
        """The default listing keeps a dormant knob out; the switch itself stays listed whatever it
        reads. Naming a dormant key answers it marked `(inactive: ...)`, with the switch's name as
        the reason; `--all` lists every known knob that way; and a plugin whose `requires` parent
        reads off sleeps with its own reason naming the parent."""
        self.write_project('{"describe_kit": "off"}')
        out = self.describe()
        self.assertIn('\ndescribe_kit\n  switch', out,
                      'the top switch itself stays listed whatever it reads')
        self.assertNotIn('describe_tier — ', out)
        self.assertNotIn('child_knob', out)
        named = self.describe('describe_tier')
        self.assertIn('describe_tier (inactive: describe_kit = off)\n', named)
        child = self.describe('child_knob')
        self.assertIn('child_knob (inactive: requires describable = off)\n', child)
        everything = self.describe('--all')
        self.assertIn('describe_tier (inactive: describe_kit = off)', everything)
        self.assertIn('child_knob (inactive: requires describable = off)', everything)

    def test_on_review_limit_sleeps_while_the_rounds_are_zero(self):
        """The core's own moot rule: a review ceiling of 0 skips the loop, so `on_review_limit` has
        nothing left to govern -- it answers marked while the ceiling is 0, plain once a ceiling is
        in force."""
        self.assertIn('on_review_limit (inactive: node_review_rounds = 0)',
                      self.describe('on_review_limit'))
        self.assertEqual(0, self.state('config', 'set', 'node_review_rounds', 'unlimited').returncode)
        plain = self.describe('on_review_limit', '--verbose')
        self.assertIn('on_review_limit — what a node does', plain)
        self.assertNotIn('inactive', plain)
        self.assertNotIn(' — what a node does', self.describe('on_review_limit'),
                         'the default answer spells the name bare')

    def test_the_guides_block_names_the_in_force_paths(self):
        """The tail names the resolved absolute paths of the guides in force; the machine's
        language record picks the `{lang}` copy, the fallbacks behind it; and nothing in force
        leaves the block out entirely."""
        out = self.describe()
        self.assertIn('guides:', out)
        self.assertIn('/describable/docs/zh/kit.md', out,
                      'no language recorded: the fallback order answers, zh first')
        self.assertIn('/describable/docs/plain.md', out)
        (self.home / '.superworker').mkdir(exist_ok=True)
        (self.home / '.superworker' / 'lang.txt').write_text('en', encoding='utf-8')
        wanted = self.describe()
        self.assertIn('/describable/docs/en/kit.md', wanted,
                      'the install\'s own record is the wanted language')
        self.write_project('{"describe_kit": "off"}')
        self.assertNotIn('guides:', self.describe('--all'),
                         'the switch is off: no guide of this kit is in force, so no block')

    def test_a_guide_named_for_a_subagent_stays_out_of_the_block(self):
        """The `guides:` block is what the session reading it follows: a role card declared for a
        subagent is material for a session the close dispatches, so it is not listed here -- and
        neither face of the word lists it."""
        out = self.describe()
        self.assertNotIn('card.md', out)
        self.assertNotIn('card.md', self.describe('--verbose'))
        self.assertIn('guides:', out, 'the runbooks this session follows still carry the block')

        # The declaration saying otherwise is the one road in: drop the reader cell and the card
        # is a runbook like any other, listed in the block.
        folder = self.plugins / 'describable'
        decl = json.loads((folder / 'plugin.json').read_text(encoding='utf-8'))
        del decl['guides']['sub-doc']['reader']
        (folder / 'plugin.json').write_text(json.dumps(decl), encoding='utf-8')
        self.assertIn('/describable/docs/card.md', self.describe())

    def test_the_wide_tail_carries_the_starter_preset_notice(self):
        """A wide read of a project whose config states no explicit `code` setting carries the
        doctor's own hint plus the confirm-with-the-user advice; a `--global` or `--cycle` read
        names a different scope than the one the notice speaks about, so neither carries it."""
        self.write_project('{"describe_tier": "minimal"}')
        wide = self.describe()
        self.assertIn('notice: Project config has no explicit "code" setting;', wide)
        self.assertIn('Confirm with the user whether this workspace is code-engineering '
                      '(`code = on`) or general/office (`code = off`).', wide)
        self.assertNotIn('notice:', self.describe('--global'))
        self.assertEqual(0, self.state('cycle', 'create', 'c1').returncode)
        self.assertNotIn('notice:', self.describe('--cycle', 'c1'))

    def test_describe_node_follows_holding_cycle_worktree_mode_and_guides(self):
        """`config describe --node <id>` inherits the holding cycle's `worktree_mode`, prints the
        cycle provenance, and gates any `when_knob: worktree_mode` guide accordingly."""
        (self.root / '.git').mkdir()
        folder = self.plugins / 'wt-guide'
        folder.mkdir()
        (folder / 'impl.py').write_text('def offer(ctx):\n    return None\n', encoding='utf-8')
        (folder / 'docs').mkdir()
        (folder / 'docs' / 'wt.md').write_text('# wt\n', encoding='utf-8')
        (folder / 'plugin.json').write_text(json.dumps({
            'name': 'wt-guide',
            'guides': {'wt': {'path': 'docs/wt.md', 'when_knob': 'worktree_mode', 'summary': 'wt'}},
        }), encoding='utf-8')

        n_fork = 'aaaa1111-0000-1111-2222-333344445555'
        n_off = 'bbbb2222-0000-1111-2222-333344445555'
        (self.ledger / 'ideas.json').write_text(json.dumps({
            'nodes': {
                n_fork: {'title': 'f', 'status': 'todo', 'mode': 'auto', 'dependencies': []},
                n_off: {'title': 'o', 'status': 'todo', 'mode': 'auto', 'dependencies': []},
            },
        }), encoding='utf-8')
        self.assertEqual(0, self.state('cycle', 'start', 'c-fork', '--nodes', n_fork).returncode)
        self.assertEqual(0, self.state('cycle', 'start', 'c-off', '--nodes', n_off).returncode)
        self.assertEqual(0, self.state('config', 'set', 'worktree_mode', 'off', '--cycle', 'c-off').returncode)

        fork_out = self.describe('worktree_mode', '--node', n_fork)
        self.assertIn('value: fork (from factory default)', fork_out)
        self.assertIn('/wt-guide/docs/wt.md', fork_out)

        off_out = self.describe('worktree_mode', '--node', n_off)
        self.assertIn('value: off (from cycle c-off)', off_out)
        self.assertNotIn('/wt-guide/docs/wt.md', off_out)


if __name__ == '__main__':
    unittest.main()
