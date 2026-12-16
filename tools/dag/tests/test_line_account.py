"""The graph tool's half of the line account: split, birth coloring, `unassigned`, the receipts.

`state.json` is the cycle book the conduct side owns; three verbs of this tool read it or write it,
and these cases pin the meeting. The runner and the base case are `test_cli`'s (one temp project,
one real process per command), so a case here asserts the same kind of fact a case there does --
what landed on the disk, and what a refusal left untouched.

How to run (either works):

    python -m unittest discover -s dag/tests -t .      (cwd in tools/)
    python dag/tests/test_line_account.py
"""

from __future__ import annotations

import json
import types
import unittest
from pathlib import Path
from unittest import mock

try:                                         # discovery: the package's own sibling
    from dag.tests.test_cli import ProjectCase, load_module, run
except ImportError:                          # direct run: same folder on sys.path
    from test_cli import ProjectCase, load_module, run


#: Three slots one graph can be built from: the coarse middle is the one a split replaces, with a
#: dependency above it and a dependent below it -- the smallest seam there is.
U = 'aaaaaaaa-1111-4111-8111-111111111111'
M = 'bbbbbbbb-2222-4222-8222-222222222222'
D = 'cccccccc-3333-4333-8333-333333333333'


class LineAccountCase(ProjectCase):
    """A project whose line account can be written by hand: the state side owns the writer, the
    cases only need the record to stand somewhere."""

    def write_state(self, cycles: list):
        (self.root / '.superworker' / 'state.json').write_text(
            json.dumps({'cycles': cycles}, ensure_ascii=False), encoding='utf-8')

    def state(self) -> dict:
        path = self.root / '.superworker' / 'state.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {'cycles': []}

    def make_node_dir(self, uid: str):
        """The directory `add` lays down (the cases build the graph by hand, so this goes by hand
        too): `rm` and `split` both take it away with the node."""
        (self.root / '.superworker' / 'nodes' / uid).mkdir(parents=True, exist_ok=True)

    def batch(self, rows: list) -> Path:
        path = self.root / 'rows.json'
        path.write_text(json.dumps(rows), encoding='utf-8')
        return path

    def node_dir(self, uid: str) -> str:
        """The one spelling a `Node dir:` receipt line carries: forward slashes, no file named."""
        return (self.root / '.superworker' / 'nodes' / uid).as_posix()

    def thin(self, stdout: str) -> list:
        """The thin listing read back off stdout: one `(status, id, cells)` per row."""
        rows, status = [], ''
        for line in stdout.splitlines():
            if not line:
                continue
            if not line.startswith('  '):
                status = line.split(' (')[0]
                continue
            cells = line[2:].split('  ')
            rows.append((status, cells[0], cells[1:]))
        return rows


class TestTheSplit(LineAccountCase):
    """`split --from-file`: one not-yet-started node becomes a whole subgraph, or nothing moves.

    The three gates (delivered / held / walked) refuse before a byte is written; the seam rewires
    in memory and is checked for cycles as a whole; the landing takes the old node's directory
    with it, the way `rm` does.
    """

    def seam(self):
        """upstream → middle → downstream: the smallest graph a split's two ends show on."""
        self.write_graph({
            U: {'title': 'upstream', 'status': 'todo', 'dependencies': []},
            M: {'title': 'the coarse middle', 'status': 'todo', 'dependencies': [U]},
            D: {'title': 'downstream', 'status': 'todo', 'dependencies': [M]},
        })
        self.make_node_dir(M)

    def test_a_split_replaces_the_node_and_wires_the_seam(self):
        self.seam()
        rows = self.batch([{'ref': 'a', 'title': 'left half'},
                           {'ref': 'b', 'title': 'right half', 'depends_on': ['a']}])

        code, out, err = run(self.root, 'split', M, '--from-file', rows)

        self.assertEqual(0, code, err or out)
        lines = out.splitlines()
        self.assertRegex(lines[0], r'^Replaced: ' + M + r'  \(the coarse middle\)  →  2 node\(s\)$')
        created = [line.split(': ', 1)[1].split()[0]
                   for line in lines if line.startswith('Node created:')]
        self.assertEqual(2, len(created))
        self.assertIn('(ref a)', lines[1])
        # The receipt names each node's own directory, and the old node's is spoken of no more.
        self.assertEqual(f'Node dir: {self.node_dir(created[0])}', lines[2])
        self.assertEqual(f'Node dir: {self.node_dir(created[1])}', lines[4])
        self.assertIn('Inherited upstream: 1 node(s) → 1 entry node(s)', lines)
        self.assertIn('Took over downstream: 1 node(s) → 1 exit node(s)', lines)
        # The seam: the entry inherited the upstream, the exit took over the downstream, and the
        # old node left with its directory.
        nodes = self.graph()['nodes']
        self.assertNotIn(M, nodes, 'the replaced node is still on the graph')
        self.assertEqual([U], nodes[created[0]]['dependencies'], 'the entry must inherit upstream')
        self.assertEqual([created[0]], nodes[created[1]]['dependencies'], 'the batch edge')
        self.assertEqual([created[1]], nodes[D]['dependencies'], 'the exit must take over')
        self.assertFalse((self.root / '.superworker' / 'nodes' / M).exists(),
                         'the replaced node keeps its directory')
        self.assertTrue((self.root / '.superworker' / 'nodes' / created[0]).is_dir())
        self.assertEqual(0, run(self.root, 'validate')[0], 'the seam must leave a whole graph')

    def test_a_started_node_refuses_the_split_whole(self):
        """Delivered, held, walked: three readings of "started", one verdict, not one byte moved."""
        rows = self.batch([{'title': 'the replacement'}])
        cases = [
            ('completed', None),
            ('held', {'id': 'web', 'holding': [{'id': M, 'since': None}]}),
            ('walked', {'id': 'web', 'path': [{'node': M, 'result': 'completed'}]}),
        ]
        for why, cycle in cases:
            with self.subTest(why):
                self.setUp()
                self.seam()
                if why == 'completed':
                    doc = self.graph()
                    doc['nodes'][M]['status'] = 'completed'
                    (self.root / '.superworker' / 'ideas.json').write_text(
                        json.dumps(doc, ensure_ascii=False), encoding='utf-8')
                if cycle:
                    self.write_state([cycle])

                code, out, err = run(self.root, 'split', M, '--from-file', rows)

                self.assertEqual(2, code, out or err)
                self.assertIn('has not started yet', err)
                self.assertIn(M, self.graph()['nodes'],
                              f'a refused split ({why}) must not touch the graph')
                self.assertTrue((self.root / '.superworker' / 'nodes' / M).is_dir(),
                                f'a refused split ({why}) must not touch the directory')

    def test_a_cycle_only_the_whole_seam_makes_visible_is_refused(self):
        """The row waits on the old node's downstream: no single edge shows the loop, the whole
        seam does -- and the whole-graph check is the one that catches it."""
        self.seam()
        rows = self.batch([{'title': 'the fresh one', 'depends_on': [D]}])
        before = (self.root / '.superworker' / 'ideas.json').read_text(encoding='utf-8')

        code, out, err = run(self.root, 'split', M, '--from-file', rows)

        self.assertEqual(2, code, out or err)
        self.assertIn('cycle detected', err)
        self.assertEqual(before, (self.root / '.superworker' / 'ideas.json').read_text(
            encoding='utf-8'), 'a refused split left the graph as it was')

    def test_the_line_that_colored_the_old_node_in_colors_the_batch_in_instead(self):
        """The swap is in place (the batch lands where the old id stood), other lines do not move,
        and the rows land with the old node's own status handed down."""
        self.write_graph({
            U: {'title': 'upstream', 'status': 'todo', 'dependencies': []},
            M: {'title': 'the shelved middle', 'status': 'shelved', 'dependencies': [U]},
        })
        self.make_node_dir(M)
        self.write_state([
            {'id': 'web', 'nodes': [M, U], 'holding': [], 'path': []},
            {'id': 'other', 'holding': [], 'path': []},
        ])
        rows = self.batch([{'title': 'shard one'}, {'title': 'shard two'}])

        code, out, err = run(self.root, 'split', M, '--from-file', rows)

        self.assertEqual(0, code, err or out)
        created = [line.split(': ', 1)[1].split()[0]
                   for line in out.splitlines() if line.startswith('Node created:')]
        self.assertIn('Cycle web colors the batch in instead', out)
        web = next(c for c in self.state()['cycles'] if c['id'] == 'web')
        self.assertEqual(created + [U], web['nodes'],
                         'the batch must land where the old id stood, order kept')
        other = next(c for c in self.state()['cycles'] if c['id'] == 'other')
        self.assertNotIn('nodes', other, 'a line that colored nothing stays colored nothing')
        for uid in created:
            self.assertEqual('shelved', self.graph()['nodes'][uid]['status'],
                             'the rows land with the replaced node\'s own status')
        self.assertEqual(0, run(self.root, 'list', '--all')[0],
                         'a shelved batch must not break the listing')


class TestTheBirthColoring(LineAccountCase):
    """`add --cycle`: a node colored into a line's subgraph at birth, or plainly `unassigned`."""

    def test_add_colors_the_fresh_node_into_the_line(self):
        self.write_state([{'id': 'web', 'nodes': [], 'holding': [], 'path': []}])

        code, out, err = run(self.root, 'add', 'the gateway', '--cycle', 'web')

        self.assertEqual(0, code, err or out)
        uid = out.splitlines()[0].split(': ', 1)[1].split()[0]
        self.assertEqual(f'Node created: {uid}  (cycle web)', out.splitlines()[0])
        self.assertEqual([uid], self.state()['cycles'][0]['nodes'],
                         'the fresh node must be in the line\'s subgraph')

    def test_a_refused_coloring_leaves_the_node_unassigned(self):
        code, out, err = run(self.root, 'add', 'the stray', '--cycle', 'nosuch')

        self.assertEqual(2, code, out or err)
        self.assertIn('not found in state.json', err)
        # The receipt never printed: the refusal ends the command. The graph write has landed, so
        # the graph grew by exactly the one node, and it reads unassigned.
        self.assertEqual(1, len(self.graph()['nodes']))
        stray = next(iter(self.graph()['nodes']))
        code, out, _ = run(self.root, 'list')
        row = next(r for r in self.thin(out) if r[1] == stray.split('-')[0])
        self.assertIn('unassigned', row[2], 'the refused node must read unassigned')


class TestTheUnassignedMark(LineAccountCase):
    """`unassigned` is a derived reading over the line account: colored or held = assigned."""

    def test_only_the_unowned_unfinished_nodes_carry_the_mark(self):
        self.write_graph({
            U: {'title': 'unowned', 'status': 'todo', 'dependencies': []},
            M: {'title': 'colored', 'status': 'todo', 'dependencies': []},
            D: {'title': 'held', 'status': 'todo', 'dependencies': []},
            'dddddddd-4444-4444-8444-444444444444': {
                'title': 'delivered', 'status': 'completed', 'dependencies': []},
        })
        self.write_state([
            {'id': 'web', 'nodes': [M], 'holding': [{'id': D, 'since': None}], 'path': []},
        ])

        code, out, err = run(self.root, 'list', '--all')

        self.assertEqual(0, code, err or out)
        marked = {r[1] for r in self.thin(out) if 'unassigned' in r[2]}
        self.assertEqual({U.split('-')[0]}, marked,
                         'colored, held and delivered are all assigned or history')
        info = json.loads(run(self.root, 'info', U)[1])
        self.assertTrue(info.get('unassigned'))
        info = json.loads(run(self.root, 'info', M)[1])
        self.assertNotIn('unassigned', info, 'a colored node is not unassigned')

    def test_a_graph_beside_no_line_account_is_unassigned_all_over(self):
        """No `state.json` is an empty account: every unfinished node waits to be taken in."""
        self.write_graph({U: {'title': 'alone', 'status': 'todo', 'dependencies': []}})

        code, out, err = run(self.root, 'list')

        self.assertEqual(0, code, err or out)
        rows = self.thin(out)
        self.assertEqual(1, len(rows))
        self.assertIn('unassigned', rows[0][2])


class TestTheReceipts(LineAccountCase):
    """A receipt names the node directory now, not a spec.md the node does not have yet."""

    def test_single_and_batch_receipts_name_the_node_directory(self):
        code, out, err = run(self.root, 'add', 'one slot')

        self.assertEqual(0, code, err or out)
        uid = out.splitlines()[0].split(': ', 1)[1].split()[0]
        self.assertEqual(f'Node dir: {self.node_dir(uid)}', out.splitlines()[1])
        self.assertNotIn('Spec path', out)

        rows = self.batch([{'ref': 'a', 'title': 'first row'},
                           {'title': 'second row'}])
        code, out, err = run(self.root, 'add', '--from-file', rows)

        self.assertEqual(0, code, err or out)
        lines = out.splitlines()
        self.assertEqual(4, len(lines))
        first = lines[0].split(': ', 1)[1].split()[0]
        second = lines[2].split(': ', 1)[1].split()[0]
        self.assertEqual(f'Node dir: {self.node_dir(first)}', lines[1])
        self.assertEqual(f'Node dir: {self.node_dir(second)}', lines[3])


class TestTheInsertedByCell(LineAccountCase):
    """`inserted_by` is a plugin's signature alone: it lands when the caller carries one."""

    def test_the_identity_lands_when_given_and_never_when_not(self):
        code, out, err = run(self.root, 'add', 'a plugin asked', '--inserted-by', 'issue')
        self.assertEqual(0, code, err or out)
        uid = out.splitlines()[0].split(': ', 1)[1].split()[0]
        self.assertEqual('issue', self.graph()['nodes'][uid].get('inserted_by'))

        code, out, err = run(self.root, 'add', 'a person asked')
        self.assertEqual(0, code, err or out)
        uid = out.splitlines()[0].split(': ', 1)[1].split()[0]
        self.assertNotIn('inserted_by', self.graph()['nodes'][uid],
                         'a person-added node has no signature')

    def test_the_batch_takes_no_signature(self):
        """A batch carries the rows' own fields; the per-node flags have nothing to shape. `--cycle`
        is not one of them any more: it is the call's line, not a row's cell (see
        `TestTheBatchColoring`)."""
        rows = self.batch([{'title': 'a row'}])

        code, out, err = run(self.root, 'add', '--from-file', rows, '--inserted-by', 'issue')

        self.assertEqual(2, code, out or err)
        self.assertIn('drop --inserted-by', err)
        self.assertEqual({}, self.nodes_or_empty())


class TestTheBatchColoring(LineAccountCase):
    """`add --from-file --cycle`: the whole batch colors into one line's subgraph -- the line is
    the call's, never a row's cell, and the two records land as one transaction."""

    def test_a_batch_colors_into_the_line_in_row_order(self):
        """The receipt names the line first, then the same two lines per node a plain batch
        prints; the line's `nodes` are the batch in row order, and the batch's own edges are
        still the rows' -- coloring changed the line account, not the graph."""
        self.write_state([{'id': 'web', 'holding': [], 'path': []}])
        rows = self.batch([{'ref': 'a', 'title': 'first of the batch'},
                           {'ref': 'b', 'title': 'second of the batch', 'depends_on': ['a']}])

        code, out, err = run(self.root, 'add', '--from-file', rows, '--cycle', 'web')

        self.assertEqual(0, code, err or out)
        lines = out.splitlines()
        self.assertEqual('Colored into cycle: web  (2 node(s))', lines[0])
        created = [line.split(': ', 1)[1].split()[0]
                   for line in lines if line.startswith('Node created:')]
        self.assertEqual(2, len(created))
        self.assertEqual(created, self.state()['cycles'][0]['nodes'],
                         'the batch must color in row order')
        nodes = self.graph()['nodes']
        self.assertEqual([], nodes[created[0]]['dependencies'])
        self.assertEqual([created[0]], nodes[created[1]]['dependencies'],
                         'coloring changed the line account, not the graph')

    def test_an_unknown_line_refuses_the_batch_whole(self):
        """The line is resolved before anything lands: a batch born into a line that is not on
        the account is refused with not one byte written -- the graph and the directories stay
        as they were."""
        self.write_state([{'id': 'web', 'holding': [], 'path': []}])
        existing = 'aaaaaaaa-1111-4111-8111-111111111111'
        self.write_graph({existing: {'title': 'already on the graph', 'status': 'todo',
                                     'dependencies': []}})
        before = (self.root / '.superworker' / 'ideas.json').read_text(encoding='utf-8')
        rows = self.batch([{'ref': 'a', 'title': 'first of the batch'}])

        code, out, err = run(self.root, 'add', '--from-file', rows, '--cycle', 'ghost')

        self.assertEqual(2, code, out or err)
        self.assertIn('cycle "ghost" not found', err)
        self.assertEqual(before, (self.root / '.superworker' / 'ideas.json').read_text(
            encoding='utf-8'), 'a refused batch left the graph as it was')
        # No directory of the batch was set up either: the refusal happened before anything landed.
        nodes_dir = self.root / '.superworker' / 'nodes'
        laid = [p.name for p in nodes_dir.iterdir()] if nodes_dir.is_dir() else []
        self.assertNotIn('a', laid)

    def test_a_row_carrying_a_cycle_cell_is_still_an_unknown_field(self):
        """The row keys are a closed set: a row writing `cycle` is the typo it is -- the line is
        the call's, never a row's cell."""
        self.write_state([{'id': 'web', 'holding': [], 'path': []}])
        rows = self.batch([{'title': 'one row', 'cycle': 'web'}])

        code, out, err = run(self.root, 'add', '--from-file', rows)

        self.assertEqual(2, code, out or err)
        self.assertIn("unknown field 'cycle'", err)
        self.assertFalse((self.root / '.superworker' / 'ideas.json').exists())


class TestRemovingColoredWork(LineAccountCase):
    """`dag rm` lets the line account go with the node: the id out of every subgraph, roster and
    `path` step, both records as one transaction."""

    COLORED = 'aaaaaaaa-1111-4111-8111-111111111111'

    def stage_colored(self):
        """A node colored in and held by one line."""
        self.write_graph({self.COLORED: {'title': 'colored and held', 'status': 'todo',
                                         'dependencies': []}})
        self.make_node_dir(self.COLORED)
        self.write_state([{'id': 'web', 'nodes': [self.COLORED],
                           'holding': [{'id': self.COLORED, 'since': None}], 'path': []}])

    def test_the_removed_id_leaves_subgraphs_rosters_and_path_steps(self):
        """No line colors it, no line holds it, and no step cites it: the history is history, but
        a step naming a node the graph no longer holds is a reference to nothing."""
        self.stage_colored()
        self.write_state([{'id': 'web', 'nodes': [self.COLORED],
                           'holding': [{'id': self.COLORED, 'since': None}],
                           'path': [{'node': self.COLORED, 'result': 'completed'}]}])

        code, out, err = run(self.root, 'rm', self.COLORED)

        self.assertEqual(0, code, err or out)
        line = self.state()['cycles'][0]
        self.assertNotIn('nodes', line, 'a line that colored nothing keeps no `nodes` key')
        self.assertEqual([], line['holding'])
        self.assertEqual([], line['path'], 'the walked history lets go too')
        self.assertNotIn(self.COLORED,
                         (self.root / '.superworker' / 'state.json').read_text(encoding='utf-8'))

    def test_a_failed_line_write_puts_the_graph_back_by_byte(self):
        """The two records land as one transaction: a line write that fails mid-way puts the
        graph back by byte, and the node stays on the graph, colored and held -- its own
        directory was not taken away either (it goes only once both writes are done)."""
        self.stage_colored()
        mod = load_module()
        mod.configure(self.root)
        ideas_before = (self.root / '.superworker' / 'ideas.json').read_text(encoding='utf-8')
        state_before = (self.root / '.superworker' / 'state.json').read_text(encoding='utf-8')

        class Exploding(Exception):
            pass

        writes = {'left': 1}
        real_write_state = mod._write_state

        def exploding_write_state(data):
            if writes['left'] > 0:
                writes['left'] -= 1
                raise Exploding('state write failed on purpose (rollback test double)')
            return real_write_state(data)

        with mock.patch.object(mod, '_write_state', exploding_write_state):
            with self.assertRaises(Exploding):
                mod.cmd_rm(types.SimpleNamespace(uuid=self.COLORED, force=False))

        self.assertEqual(ideas_before,
                         (self.root / '.superworker' / 'ideas.json').read_text(encoding='utf-8'),
                         'the graph went back by byte')
        self.assertEqual(state_before,
                         (self.root / '.superworker' / 'state.json').read_text(encoding='utf-8'))
        self.assertIn(self.COLORED, self.graph()['nodes'])
        self.assertTrue((self.root / '.superworker' / 'nodes' / self.COLORED).is_dir(),
                        'the node\'s own directory goes only once both writes are done')

        # The same call with the write working lands both records and takes the directory with it.
        code, out, err = run(self.root, 'rm', self.COLORED)
        self.assertEqual(0, code, err or out)
        self.assertNotIn(self.COLORED, self.graph()['nodes'])
        self.assertEqual([], self.state()['cycles'][0]['holding'])
        self.assertFalse((self.root / '.superworker' / 'nodes' / self.COLORED).exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
