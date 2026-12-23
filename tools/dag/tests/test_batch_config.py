"""Batch rows' optional `config` cell: judged by the settings chain's own table, landed inside
the batch's one transaction.

`add --from-file` and `split --from-file` take the same rows, and a row may carry a `config`
object of node-layer settings. The chain's own rules decide what stands:

  * a key the knob table does not know, a key whose knob takes no node layer, and a value that
    does not pass the knob gate each refuse the whole batch -- the graph and the node directories
    keep exactly what they had;
  * a value that passes lands in `nodes/<id>/config.json`, inside the same transaction the graph
    and the line account land in, and the config chain reads it back as `source: node`;
  * a row without the cell is exactly the batch this word has always taken.

The runner and the base case are `test_cli`'s (one temp project, one real process per command),
so a case here asserts the same kind of fact a case there does -- what landed on the disk, and
what a refusal left untouched.

How to run (either works):

    python -m unittest discover -s dag/tests -t .      (cwd in tools/)
    python dag/tests/test_batch_config.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

try:                                         # discovery: the package's own sibling
    from dag.tests.test_cli import ProjectCase, run
except ImportError:                          # direct run: same folder on sys.path
    from test_cli import ProjectCase, run


STATE_MANAGE = Path(__file__).resolve().parent.parent.parent / 'conduct' / 'state-manage.py'


def run_state(project: Path, home: Path, *argv):
    """One command of the settings word (`state-manage.py`) against the temp project, with the
    machine's own layer pointed at the case's sandbox home -- a read of the chain must not lean
    on whatever this machine happens to have configured."""
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1',
               SUPERWORKER_HOME_DIR=str(home))
    env.pop('DSH_SESSION_ID', None)
    proc = subprocess.run([sys.executable, '-X', 'utf8', str(STATE_MANAGE),
                           *[str(a) for a in argv]],
                          cwd=str(project), capture_output=True, text=True,
                          encoding='utf-8', errors='replace', env=env)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


class BatchConfigCase(ProjectCase):
    """A project whose line account can be written by hand, with the readings the config cases
    need: the batch file, the ids a batch answered with, and the node layer's own files."""

    def setUp(self):
        super().setUp()
        self.home = self.root / 'home'
        self.home.mkdir()

    def write_state(self, cycles: list):
        (self.root / '.superworker' / 'state.json').write_text(
            json.dumps({'cycles': cycles}, ensure_ascii=False), encoding='utf-8')

    def state(self) -> dict:
        path = self.root / '.superworker' / 'state.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'cycles': []}

    def rows(self, payload: list) -> Path:
        path = self.root / 'rows.json'
        path.write_text(json.dumps(payload), encoding='utf-8')
        return path

    def added(self, out: str) -> list:
        return [line.split(': ', 1)[1].split()[0]
                for line in out.splitlines() if line.startswith('Node created:')]

    def nodes_laid(self) -> list:
        """The node directories this project has, or `[]` when none ever landed: a refused batch
        must have set none of them up, and no `config.json` with them."""
        nodes = self.root / '.superworker' / 'nodes'
        return sorted(p.name for p in nodes.iterdir()) if nodes.is_dir() else []

    def config_of(self, uid: str):
        """One node's landed layer file, read back -- `None` when the node has none."""
        path = self.root / '.superworker' / 'nodes' / uid / 'config.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None


class TestTheRowConfig(BatchConfigCase):
    """A row's `config` cell: what lands, what refuses the batch, and what the chain reads back.

    The property under test is the batch's own -- a verdict happens before a byte moves, and the
    landing happens inside the one transaction -- so every refusal below checks the graph and the
    directories as well as the message.
    """

    def test_a_config_cell_lands_the_node_layer_inside_the_batch_write(self):
        self.write_state([{'id': 'web', 'holding': [], 'path': []}])
        batch = self.rows([
            {'ref': 'a', 'title': 'the entry', 'config': {'node_review_rounds': 2}},
            {'ref': 'b', 'title': 'the middle', 'depends_on': ['a'],
             'config': {'on_review_limit': 'continue'}},
            {'ref': 'c', 'title': 'the exit', 'depends_on': ['b']},
        ])

        code, out, err = run(self.root, 'add', '--from-file', batch, '--cycle', 'web')

        self.assertEqual(0, code, err or out)
        first, second, third = self.added(out)
        self.assertEqual({'node_review_rounds': 2}, self.config_of(first))
        self.assertEqual({'on_review_limit': 'continue'}, self.config_of(second))
        self.assertIsNone(self.config_of(third), 'a row without the cell lands no file')
        nodes = self.graph()['nodes']
        for uid in (first, second, third):
            self.assertNotIn('config', nodes[uid],
                             'the cell is the node layer\'s, never the record\'s')
        raw = (self.root / '.superworker' / 'nodes' / first / 'config.json').read_bytes()
        self.assertNotIn(b'\r\n', raw, 'the one spelling every record here is written with')
        # The settings landed inside the same transaction the coloring did: the line's subgraph
        # holds the batch in row order.
        self.assertEqual([first, second, third], self.state()['cycles'][0]['nodes'])

    def test_an_unknown_config_key_refuses_the_batch_whole(self):
        """The table is the one the settings chain reads: a name it does not know is refused with
        the whole batch, the good row before it included -- not a byte of graph or directories."""
        batch = self.rows([
            {'title': 'a good row', 'config': {'node_review_rounds': 1}},
            {'title': 'a bad row', 'config': {'no_such_knob': 1}},
        ])

        code, out, err = run(self.root, 'add', '--from-file', batch)

        self.assertEqual(2, code, out or err)
        self.assertIn("unknown key 'no_such_knob'", err)
        self.assertIn('configurable', err, 'the refusal names the keys that exist')
        self.assertEqual({}, self.nodes_or_empty(), 'a refused batch left a partial graph')
        self.assertEqual([], self.nodes_laid())

    def test_a_key_that_takes_no_node_layer_refuses_the_batch(self):
        """`spawner` is the line's own folded knob: a node layer stating it would be a value
        nothing could ever read, so the batch is refused and the knob's own layers are named."""
        batch = self.rows([{'title': 'one row', 'config': {'spawner': 'dsh'}}])

        code, out, err = run(self.root, 'add', '--from-file', batch)

        self.assertEqual(2, code, out or err)
        self.assertIn('spawner does not take the node layer', err)
        self.assertIn('it takes: cycle', err)
        self.assertEqual({}, self.nodes_or_empty())
        self.assertEqual([], self.nodes_laid())

    def test_a_value_that_fails_the_knob_gate_refuses_the_batch(self):
        """The kind's own rule, then a count's own floor: a value the gate refuses is refused
        with the batch, by key and by the value that was read."""
        for payload in ({'node_review_rounds': -1}, {'on_review_limit': 'whenever'}):
            batch = self.rows([{'title': 'one row', 'config': payload}])

            code, out, err = run(self.root, 'add', '--from-file', batch)

            key, value = next(iter(payload.items()))
            self.assertEqual(2, code, f'{payload}: {out or err}')
            self.assertIn(f'invalid {key}: {value!r}', err)
            self.assertEqual({}, self.nodes_or_empty(), f'{payload} left a partial graph')
            self.assertEqual([], self.nodes_laid())

    def test_split_judges_row_configs_the_same_way(self):
        """The replacement subgraph's rows pass the same table: a bad cell refuses the call with
        the node being replaced standing, a good one lands each row's file and takes the old
        node's directory away, the way a split always does."""
        target = self.add('to be split')
        before = (self.root / '.superworker' / 'ideas.json').read_text(encoding='utf-8')
        bad = self.rows([
            {'ref': 'a', 'title': 'the ok half', 'config': {'node_review_rounds': 1}},
            {'ref': 'b', 'title': 'the bad half', 'depends_on': ['a'],
             'config': {'spawner': 'dsh'}},
        ])

        code, out, err = run(self.root, 'split', target, '--from-file', bad)

        self.assertEqual(2, code, out or err)
        self.assertIn('spawner does not take the node layer', err)
        self.assertEqual(before, (self.root / '.superworker' / 'ideas.json').read_text(
            encoding='utf-8'), 'a refused split left the graph as it was')
        self.assertEqual([target], self.nodes_laid())

        good = self.rows([
            {'ref': 'a', 'title': 'the left half', 'config': {'node_review_rounds': 0}},
            {'ref': 'b', 'title': 'the right half', 'depends_on': ['a'],
             'config': {'on_review_limit': 'continue'}},
        ])
        code, out, err = run(self.root, 'split', target, '--from-file', good)

        self.assertEqual(0, code, err or out)
        left, right = self.added(out)
        self.assertEqual({'node_review_rounds': 0}, self.config_of(left),
                         'a count\'s 0 is a value in force, not an absence')
        self.assertEqual({'on_review_limit': 'continue'}, self.config_of(right))
        self.assertFalse((self.root / '.superworker' / 'nodes' / target).exists(),
                         'the replaced node\'s directory went with the node')

    def test_a_batch_born_into_an_unknown_line_is_refused_with_its_configs(self):
        """The line is resolved before anything lands, configs included: a batch carrying valid
        cells into a line that is not on the account is refused whole, as it is without them."""
        self.write_state([{'id': 'web', 'holding': [], 'path': []}])
        existing = 'aaaaaaaa-1111-4111-8111-111111111111'
        self.write_graph({existing: {'title': 'already on the graph', 'status': 'todo',
                                     'dependencies': []}})
        before = (self.root / '.superworker' / 'ideas.json').read_text(encoding='utf-8')
        batch = self.rows([{'title': 'one of the batch',
                            'config': {'node_review_rounds': 1}}])

        code, out, err = run(self.root, 'add', '--from-file', batch, '--cycle', 'ghost')

        self.assertEqual(2, code, out or err)
        self.assertIn('cycle "ghost" not found', err)
        self.assertEqual(before, (self.root / '.superworker' / 'ideas.json').read_text(
            encoding='utf-8'), 'a refused batch left the graph as it was')
        self.assertEqual([], self.nodes_laid(),
                         'no directory of the batch was set up, no config.json with it')

    def test_rows_without_the_cell_are_exactly_the_old_batch(self):
        """No cell, nothing new: the rows land, the edges wire, and no `config.json` appears
        anywhere -- an empty object states nothing and lands no file either."""
        batch = self.rows([
            {'ref': 'gateway', 'title': 'the gateway seam'},
            {'ref': 'pager', 'title': 'the pager', 'depends_on': ['gateway']},
            {'title': 'the empty cell', 'config': {}},
        ])

        code, out, err = run(self.root, 'add', '--from-file', batch)

        self.assertEqual(0, code, err or out)
        first, second, _third = self.added(out)
        self.assertEqual([first], self.graph()['nodes'][second]['dependencies'])
        self.assertEqual([], self.nodes_laid() and [
            p for p in self.nodes_laid()
            if (self.root / '.superworker' / 'nodes' / p / 'config.json').exists()
        ], 'no row carried a value, so no node has a file')

    def test_the_node_layer_value_reads_back_through_the_config_chain(self):
        """What the batch landed, the chain answers: `config get --node` prints the value, and
        `config list --node` names the layer it came from -- `node`."""
        batch = self.rows([{'title': 'one node',
                            'config': {'node_review_rounds': 2}}])
        code, out, err = run(self.root, 'add', '--from-file', batch)
        self.assertEqual(0, code, err or out)
        uid = self.added(out)[0]

        code, out, err = run_state(self.root, self.home, 'config', 'get',
                                   'node_review_rounds', '--node', uid)
        self.assertEqual(0, code, err)
        self.assertEqual('2', out)

        code, out, err = run_state(self.root, self.home, 'config', 'list', '--node', uid)
        self.assertEqual(0, code, err)
        self.assertIn('"node_review_rounds": {"value": 2, "source": "node"}', out)
