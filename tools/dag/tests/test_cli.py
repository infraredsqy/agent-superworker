"""`dag-manage.py`'s command surface: how a prefix is decided, where the spec lands, and how it ends
when a note cannot be deleted.

The CLI cases drive a real process (one command at a time, a temp project); the in-process ones
load the module and call `cmd_*` directly, to watch the two things no output shows: importing binds
no project, and the note is best effort.

How to run (either works):

    python -m unittest discover -s dag/tests -t .      (cwd in tools/)
    python dag/tests/test_cli.py
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

DAG = Path(__file__).resolve().parent.parent / 'dag-manage.py'
TOOLS = DAG.parent.parent
#: UTC, microseconds, a literal `Z`. Hard-coded here, not read from `clock.ISO_FMT`: reading it
#: would let the assertion fall back with it once the source drops to seconds -- exactly the drift
#: this case exists to stop.
SHAPE = r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z'


def load_clock():
    """`tools/shared/clock.py`: the one source of the recorded timestamp shape."""
    spec = importlib.util.spec_from_file_location('sw_shared_clock_case',
                                                  TOOLS / 'shared' / 'clock.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


clock = load_clock()

#: Two ids one prefix matches uniquely / fails to match, and one that collides with neither: the
#: verdict is plain from a prefix alone.
A = 'aaaaaaaa-1111-4111-8111-111111111111'
B = 'aaaaaaaa-2222-4222-8222-222222222222'
OTHER = 'bbbbbbbb-3333-4333-8333-333333333333'

#: The moments the approval cases write down, in the shape a node's own timestamps carry
#: (microseconds): one delivery, and one moment after it.
DELIVERED_AT = '2026-03-01T10:00:00.000000Z'
LATER = '2026-03-01T10:00:01.000000Z'


def child_env() -> dict:
    """Every child process leaves as UTF-8; the host's session variable is dropped along the way, so
    whether a note exists is the case's word."""
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    env.pop('DSH_SESSION_ID', None)
    return env


def run(project: Path, *argv):
    proc = subprocess.run([sys.executable, '-X', 'utf8', str(DAG), *[str(a) for a in argv]],
                          cwd=str(project), capture_output=True, text=True,
                          encoding='utf-8', errors='replace', env=child_env())
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def load_module():
    """A fresh copy of `dag-manage.py` loaded by path -- one per case, so bindings do not leak."""
    spec = importlib.util.spec_from_file_location('dag_manage_case', DAG)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ProjectCase(unittest.TestCase):
    """An init-ed empty project: the ledger is laid out, and the graph can be written directly or
    grown by real commands."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='dag-cli-'))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        ledger = self.root / '.superworker'
        ledger.mkdir(parents=True, exist_ok=True)
        (ledger / '.gitignore').write_text('meta/\n', encoding='utf-8')
        (ledger / '.gitattributes').write_text('** -text\n', encoding='utf-8')

    def write_graph(self, nodes: dict):
        (self.root / '.superworker' / 'ideas.json').write_text(
            json.dumps({'nodes': nodes}, ensure_ascii=False), encoding='utf-8')

    def graph(self) -> dict:
        return json.loads((self.root / '.superworker' / 'ideas.json').read_text(encoding='utf-8'))

    def nodes_or_empty(self) -> dict:
        """The node table, or `{}` when no write ever happened.

        A refusal answered by the parser runs before anything touches the ledger, so "nothing was
        written" is exactly the file not being there at all.
        """
        path = self.root / '.superworker' / 'ideas.json'
        return json.loads(path.read_text(encoding='utf-8'))['nodes'] if path.exists() else {}

    def add(self, title: str) -> str:
        code, out, err = run(self.root, 'add', title)
        self.assertEqual(0, code, err or out)
        return out.split(':', 1)[1].split()[0]


class TestTheHelpVerb(ProjectCase):
    """`help` and `--help` are one body: the verb table is the one in this parser."""

    def test_help_prints_the_parser_help(self):
        verb, flag = run(self.root, 'help'), run(self.root, '--help')

        self.assertEqual(0, verb[0], verb[2])
        self.assertEqual(0, flag[0], flag[2])
        self.assertEqual(flag[1], verb[1])
        self.assertIn('validate', verb[1], 'the verb table was not printed')

    def test_the_verb_lists_itself(self):
        self.assertIn('help', run(self.root, 'help')[1])


class TestThePrefixVerdict(ProjectCase):
    """One prefix reaches one verdict on every verb: a unique match acts on that slot, a miss
    stops."""

    def setUp(self):
        super().setUp()
        self.write_graph({
            A: {'title': 'one slot', 'status': 'todo', 'dependencies': []},
            B: {'title': 'another slot', 'status': 'todo', 'dependencies': []},
            OTHER: {'title': 'third slot', 'status': 'todo', 'dependencies': []},
        })

    def test_an_ambiguous_prefix_stops_every_verb(self):
        for argv in (['rm', 'aaaaaaaa'],
                     ['undepend', 'aaaaaaaa', OTHER],
                     ['depend', 'aaaaaaaa', '--on', OTHER],
                     ['depend', OTHER, '--on', 'aaaaaaaa'],
                     ['status', 'aaaaaaaa', 'completed'],
                     ['approve', 'aaaaaaaa'],
                     ['update', 'aaaaaaaa', '--title', 'x'],
                     ['revive', 'aaaaaaaa'],
                     ['info', 'aaaaaaaa'],
                     ['context', 'aaaaaaaa'],
                     ['open', 'aaaaaaaa']):
            with self.subTest(argv=argv):
                code, out, err = run(self.root, *argv)
                self.assertEqual(1, code, out or err)
                self.assertIn('matches multiple nodes', err)

    def test_a_unique_prefix_reaches_the_node_and_moves_it(self):
        code, out, err = run(self.root, 'rm', 'bbbbbbbb')
        self.assertEqual(0, code, err or out)
        self.assertIn(f'Removed {OTHER}', out, 'it must report the id of that slot in the records')
        self.assertNotIn(OTHER, self.graph()['nodes'])

    def test_a_unique_prefix_records_the_full_id_on_the_edge(self):
        code, out, err = run(self.root, 'depend', 'bbbbbbbb', '--on', 'aaaaaaaa-1111')
        self.assertEqual(0, code, err or out)
        self.assertEqual([A], self.graph()['nodes'][OTHER]['dependencies'])

    def test_a_unique_prefix_takes_the_edge_back_out(self):
        code, out, err = run(self.root, 'depend', OTHER, '--on', A)
        self.assertEqual(0, code, err or out)

        code, out, err = run(self.root, 'undepend', 'bbbbbbbb', 'aaaaaaaa-1111')

        self.assertEqual(0, code, err or out)
        self.assertEqual([], self.graph()['nodes'][OTHER]['dependencies'])

    def test_a_dangling_edge_comes_out_by_its_stored_id_or_a_prefix_of_it(self):
        """A node the graph does not have can still be named on an edge: fixing a dangling
        reference is this command's job."""
        self.write_graph({
            OTHER: {'title': 'third slot', 'status': 'todo',
                    'dependencies': ['dddddddd-4444-4444-8444-444444444444']},
        })

        code, out, err = run(self.root, 'undepend', 'bbbbbbbb', 'dddddddd')

        self.assertEqual(0, code, err or out)
        self.assertEqual([], self.graph()['nodes'][OTHER]['dependencies'])

    def test_removing_a_node_takes_its_id_out_of_every_other_node(self):
        code, out, err = run(self.root, 'depend', OTHER, '--on', A)
        self.assertEqual(0, code, err or out)

        code, out, err = run(self.root, 'rm', 'aaaaaaaa-1111', '--force')

        self.assertEqual(0, code, err or out)
        self.assertEqual([], self.graph()['nodes'][OTHER]['dependencies'],
                         'the removed id is still hanging off another node')

    def test_a_prefix_that_matches_nobody_is_not_found(self):
        code, out, err = run(self.root, 'info', 'cccccccc')
        self.assertEqual(1, code)
        self.assertIn('not found', err)


class TestTheDependencyVerdict(ProjectCase):
    """The edge to take out goes through the same three-way verdict: a unique match comes out, an
    ambiguous one lists the candidates, and an unknown one says it does not recognize it."""

    #: Two ids written on an edge but absent from the graph, sharing one prefix -- the edge side's
    #: "ambiguous" can only come from here.
    D1 = 'dddddddd-1111-4111-8111-111111111111'
    D2 = 'dddddddd-2222-4222-8222-222222222222'

    def setUp(self):
        super().setUp()
        self.write_graph({
            A: {'title': 'one slot', 'status': 'todo', 'dependencies': []},
            OTHER: {'title': 'third slot', 'status': 'todo', 'dependencies': [self.D1, self.D2]},
        })

    def deps(self) -> list:
        return self.graph()['nodes'][OTHER]['dependencies']

    def test_an_ambiguous_dependency_prefix_is_refused_and_the_edges_stay(self):
        code, out, err = run(self.root, 'undepend', OTHER, 'dddddddd')

        self.assertEqual(1, code, out or err)
        self.assertIn('matches multiple dependencies', err)
        self.assertIn(self.D1, err, 'the candidates must be listed')
        self.assertEqual([self.D1, self.D2], self.deps(), 'an ambiguous prefix takes out no edge')

    def test_a_dependency_that_names_nobody_is_refused(self):
        code, out, err = run(self.root, 'undepend', OTHER, 'ffffffff')

        self.assertEqual(1, code, out or err)
        self.assertIn('not found', err)
        self.assertEqual([self.D1, self.D2], self.deps())

    def test_a_dependency_that_is_absent_while_the_node_is_here_is_a_no_op(self):
        """The pipeline takes out an edge that is often not there when it inserts a node
        (`insertion.insert`), and that step wants exactly the quiet outcome of "no such edge"."""
        code, out, err = run(self.root, 'undepend', OTHER, A)

        self.assertEqual(0, code, err or out)
        self.assertEqual([self.D1, self.D2], self.deps())


class TestTheApproval(ProjectCase):
    """`approve`: the moment a human passed one delivery, and what that moment is measured against.

    The approval belongs to ONE delivery -- it counts only at or after the node's own completion
    moment -- so the record answers whether it counts, and a delivery that comes again lapses the old
    approval without anything having to be deleted.
    """

    def setUp(self):
        super().setUp()
        self.write_graph({
            A: {'title': 'delivered', 'status': 'completed', 'mode': 'checkpoint',
                'dependencies': [], 'created_at': DELIVERED_AT, 'updated_at': DELIVERED_AT,
                'completed_at': DELIVERED_AT},
            B: {'title': 'still to do', 'status': 'todo', 'mode': 'auto', 'dependencies': []},
        })

    def node(self, uid) -> dict:
        return self.graph()['nodes'][uid]

    def ideas_bytes(self) -> bytes:
        return (self.root / '.superworker' / 'ideas.json').read_bytes()

    def test_the_moment_lands_on_a_delivered_node(self):
        code, out, err = run(self.root, 'approve', A)

        self.assertEqual(0, code, err or out)
        self.assertIn(f'APPROVED: {A}', out)
        node = self.node(A)
        self.assertRegex(node['approved_at'], SHAPE)
        self.assertGreaterEqual(node['approved_at'], node['completed_at'],
                                'an approval has to be at or after the delivery it is about')
        self.assertEqual(node['updated_at'], node['approved_at'],
                         'the record changed, so its own moment has to move with it')

    def test_the_call_may_name_the_moment(self):
        code, out, err = run(self.root, 'approve', A, '--at', LATER)

        self.assertEqual(0, code, err or out)
        self.assertEqual(LATER, self.node(A)['approved_at'])

    def test_repeating_the_call_moves_the_moment(self):
        """Saying yes again is saying yes about the delivery on the disk right now -- allowed, and
        not refused as a second answer to the same question."""
        run(self.root, 'approve', A, '--at', DELIVERED_AT)

        code, out, err = run(self.root, 'approve', A, '--at', LATER)

        self.assertEqual(0, code, err or out)
        self.assertEqual(LATER, self.node(A)['approved_at'])

    def test_a_node_that_has_not_delivered_is_refused(self):
        before = self.ideas_bytes()

        code, out, err = run(self.root, 'approve', B)

        self.assertEqual(1, code, out or err)
        self.assertIn('has not been delivered', err)
        self.assertEqual(before, self.ideas_bytes(),
                         'a refused approval still wrote to the graph')

    def test_a_node_that_names_nobody_is_refused(self):
        code, out, err = run(self.root, 'approve', 'dddddddd')

        self.assertEqual(1, code)
        self.assertIn('not found', err)

    def test_info_reads_the_moment_back(self):
        run(self.root, 'approve', A, '--at', LATER)

        code, out, err = run(self.root, 'info', A)

        self.assertEqual(0, code, err or out)
        self.assertEqual(LATER, json.loads(out)['approved_at'])

    def test_a_second_delivery_lapses_the_old_approval(self):
        """The shape a lapse is read off: delivering again pushes the completion moment past the
        approval, and nothing had to be deleted for it."""
        run(self.root, 'approve', A, '--at', DELIVERED_AT)

        code, out, err = run(self.root, 'status', A, 'completed')

        self.assertEqual(0, code, err or out)
        node = self.node(A)
        self.assertGreater(node['completed_at'], node['approved_at'])
        self.assertFalse(load_module().delivery_approved(node),
                         'the approval of the previous delivery still reads as this one\'s')


class TestTheDeliveryVerdict(ProjectCase):
    """The two moments on a node are the whole judgement, and it is made between moments.

    `approved_at` may be written in either of the tree's two timestamp shapes (a human names one with
    `--at`), while the node's own completion moment is always the microsecond one -- so the pair has
    to be read as moments, not compared as words.
    """

    def setUp(self):
        super().setUp()
        self.mod = load_module()

    def test_an_approval_counts_at_or_after_its_own_delivery(self):
        for approved, expected in ((DELIVERED_AT, True),
                                   (LATER, True),
                                   ('2026-03-01T09:59:59.000000Z', False)):
            with self.subTest(approved=approved):
                self.assertIs(expected, self.mod.delivery_approved(
                    {'completed_at': DELIVERED_AT, 'approved_at': approved}))

    def test_without_a_delivery_moment_there_is_nothing_to_approve(self):
        """A node that never delivered -- or one taken back out of `completed`, which drops its
        completion moment -- answers no whatever it carries."""
        for node in ({'approved_at': LATER},
                     {'approved_at': LATER, 'completed_at': None},
                     {'completed_at': DELIVERED_AT},
                     {}):
            with self.subTest(node=node):
                self.assertFalse(self.mod.delivery_approved(node))

    def test_the_two_recorded_shapes_compare_as_moments_not_as_words(self):
        """The pair this verdict exists to get right: approved at the same second but half of it
        earlier. As words `'...00Z'` sorts AFTER `'...00.500000Z'`, so a string compare would read
        this approval as the delivery's."""
        node = {'completed_at': '2026-03-01T10:00:00.500000Z',
                'approved_at': '2026-03-01T10:00:00Z'}

        self.assertFalse(self.mod.delivery_approved(node))
        self.assertTrue(str(node['approved_at']) > str(node['completed_at']),
                        'this pair is where the bare string compare answers the other way: the '
                        'verdict must not be on that road')


class TestTheSpecLanding(ProjectCase):
    """`add` reports and `open` prints one landing place, and the pipeline gives it."""

    def pipeline_nodes(self, mod):
        """The pipeline module that computes the landing place -- the one the dag side asks (same
        name, loaded by path the same way)."""
        pkg = mod._loader().load_by_path('pf_dag_pipeline',
                                         mod.CONDUCT_IMPL / '__init__.py',
                                         package_dir=mod.CONDUCT_IMPL, register=True, reuse=True)
        return pkg.nodes

    def test_add_reports_the_node_directory_open_prints_the_spec(self):
        code, out, err = run(self.root, 'add', 'one slot')
        self.assertEqual(0, code, err or out)
        uid = out.split(':', 1)[1].split()[0]
        reported = out.splitlines()[1].split(': ', 1)[1]

        code, opened, err = run(self.root, 'open', uid)

        self.assertEqual(0, code, err or opened)
        self.assertTrue(opened.replace('\\', '/').endswith(f'.superworker/nodes/{uid}/spec.md'), opened)
        # The receipt names the node's directory -- where the requirements go; `open` still prints
        # the file itself.
        self.assertEqual(Path(reported), Path(opened).parent,
                         'the receipt must be the spec path\'s own directory')

    def test_both_verbs_take_the_path_from_the_pipeline(self):
        """Swap the pipeline's place for a sentinel: whatever `add` and `open` print must be the
        sentinel.

        If the dag side pieced together `nodes/<uid>/spec.md` itself (wherever that lands), the
        sentinel could not be printed -- this case is the red line against that fallback: it catches
        where the landing place comes from, not what the path looks like.
        """
        nodes = self.pipeline_nodes(load_module())
        original = nodes.node_spec_path
        self.addCleanup(setattr, nodes, 'node_spec_path', original)
        sentinel = 'SENTINEL/where-the-pipeline-says/spec.md'
        nodes.node_spec_path = lambda project, uid: sentinel

        mod = load_module()
        mod.configure(self.root)
        out = io.StringIO()
        with mock.patch.dict(os.environ, {'DSH_SESSION_ID': ''}):
            with contextlib.redirect_stdout(out):
                mod.cmd_add(mod.argparse.Namespace(
                    title='one slot', from_file=None, depends_on=None,
                    mode=None, weight=None, cycle=None, inserted_by=None))
        printed = out.getvalue()
        # The receipt names the landing place's directory: the sentinel's parent is the pipeline's
        # answer passing through, so a receipt pieced together by hand cannot pass.
        self.assertIn(Path(sentinel).parent.as_posix(), printed,
                      f'`add` never asked the pipeline for the landing place: {printed!r}')
        uid = printed.split(':', 1)[1].split()[0]

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            mod.cmd_open(mod.argparse.Namespace(uuid=uid))

        self.assertEqual(sentinel, out.getvalue().strip(),
                         '`open` never asked the pipeline for the landing place')


class TestTheNodeTimestamp(ProjectCase):
    """The moment a new node is written down: UTC, microseconds, a literal `Z` -- the one source is
    `tools/shared/clock.py`."""

    def test_a_new_node_carries_the_tree_timestamp_shape(self):
        uid = self.add('one slot')

        code, out, err = run(self.root, 'info', uid, '--verbose')

        self.assertEqual(0, code, err or out)
        row = json.loads(out)
        for key in ('created_at', 'updated_at'):
            with self.subTest(key=key):
                value = row[key]
                self.assertRegex(value, SHAPE, f"{key}'s timestamp shape is wrong: {value!r}")
                self.assertIsNotNone(datetime.strptime(value, clock.ISO_FMT),
                                     f'source {clock.ISO_FMT!r} does not recognize {value!r}')


class TestTheDefaultListing(ProjectCase):
    """`list` opens on the unfinished graph, as thin lines under a status heading: `completed`
    nodes are history, the count the default keeps back rides on stderr, and `--all` or an
    explicit `--status` puts the history back.

    A thin row is the short id and the title, then only what changes what a reader would do with
    it (`unassigned`, `in flight`, `light`, a non-auto mode). `--verbose` is the other answer,
    the one-line JSON array the computing callers parse.
    """

    OPEN = '11111111-1111-4111-8111-111111111111'
    OPEN_TAGGED = '22222222-2222-4222-8222-222222222222'
    HELD = '33333333-3333-4333-8333-333333333333'
    LIGHT = '44444444-4444-4444-8444-444444444444'
    MANUAL = '55555555-5555-4555-8555-555555555555'
    DELIVERED = 'dddddddd-4444-4444-8444-444444444444'
    DELIVERED_OTHER = 'eeeeeeee-5555-4555-8555-555555555555'

    def setUp(self):
        super().setUp()
        self.write_graph({
            self.OPEN: {'title': 'an open node', 'status': 'todo', 'dependencies': []},
            self.OPEN_TAGGED: {'title': 'an open node with a past', 'status': 'todo',
                               'dependencies': [], 'tags': ['coding']},
            OTHER: {'title': 'a parked node', 'status': 'shelved', 'dependencies': []},
            self.DELIVERED: {'title': 'a delivered node', 'status': 'completed',
                             'dependencies': []},
            self.DELIVERED_OTHER: {'title': 'another delivered node', 'status': 'completed',
                                   'dependencies': []},
        })

    def write_state(self, cycles: list):
        (self.root / '.superworker' / 'state.json').write_text(
            json.dumps({'cycles': cycles}, ensure_ascii=False), encoding='utf-8')

    def thin(self, stdout: str) -> list:
        """The thin listing read back off stdout: one `(status, id, cells)` per row.

        A heading is a bare status word with its count; a row is indented two spaces and its
        cells stand two spaces apart. Reading it back this way keeps the assertions about the
        answer, not about a parser this file would otherwise be writing.
        """
        rows = []
        status = ''
        for line in stdout.splitlines():
            if not line:
                continue
            heading = re.fullmatch(r'([a-z]+) \(\d+\)', line)
            if heading:
                status = heading.group(1)
                continue
            self.assertTrue(line.startswith('  '), f'a row sits under its heading: {line!r}')
            cells = line[2:].split('  ')
            rows.append((status, cells[0], cells[1:]))
        return rows

    def listed(self, *argv):
        """The rows one `list` line answers (ids as the fixture spells them), and its stderr."""
        code, out, err = run(self.root, 'list', *argv)
        self.assertEqual(0, code, err or out)
        rows = self.thin(out)
        return rows, err

    def test_the_default_lists_the_unfinished_graph_and_names_the_count_on_stderr(self):
        rows, err = self.listed()

        self.assertEqual({self.OPEN[:8], self.OPEN_TAGGED[:8], OTHER[:8]},
                         {r[1] for r in rows})
        self.assertNotIn('completed', {r[0] for r in rows})
        self.assertIn('2 completed node(s) hidden', err)
        self.assertNotIn('hidden', run(self.root, 'list')[1], 'the note belongs on the other stream')

    def test_the_rows_are_grouped_under_their_status(self):
        """One heading per status present, in the order a reader acts on them (`todo` before
        `shelved` before `completed`); the status is said once per group, never on a row."""
        rows, err = self.listed('--all')

        self.assertEqual('', err)
        headings = [line for line in run(self.root, 'list', '--all')[1].splitlines()
                    if re.fullmatch(r'[a-z]+ \(\d+\)', line)]
        self.assertEqual(['todo (2)', 'shelved (1)', 'completed (2)'], headings)
        for status, _uid, _cells in rows:
            self.assertIn(status, ('todo', 'shelved', 'completed'))
        for status, _uid, cells in rows:
            self.assertNotIn(status, cells, 'the status lives in the heading, not on the row')

    def test_an_empty_answer_says_which_view_came_back_empty(self):
        """A caller that asked what is on the graph must not be left with an empty answer it
        cannot tell from a command that said nothing at all: the default view on a graph whose
        work is all delivered, and `--all` on a graph with nothing on it, are two facts."""
        self.write_graph({
            self.DELIVERED: {'title': 'a delivered node', 'status': 'completed',
                             'dependencies': []},
            self.DELIVERED_OTHER: {'title': 'another delivered node', 'status': 'completed',
                                   'dependencies': []},
        })
        code, out, err = run(self.root, 'list')
        self.assertEqual(0, code, err or out)
        self.assertEqual('No unfinished nodes.', out)

        empty = Path(tempfile.mkdtemp(prefix='dag-cli-bare-'))
        self.addCleanup(shutil.rmtree, empty, ignore_errors=True)
        (empty / '.superworker').mkdir(parents=True)
        (empty / '.superworker' / '.gitignore').write_text('meta/\n', encoding='utf-8')
        (empty / '.superworker' / '.gitattributes').write_text('** -text\n', encoding='utf-8')
        code, out, err = run(empty, 'list', '--all')
        self.assertEqual(0, code, err or out)
        self.assertEqual('No nodes.', out)

    def test_all_and_a_put_the_history_back_without_a_note(self):
        for flag in ('--all', '-a'):
            with self.subTest(flag=flag):
                rows, err = self.listed(flag)
                self.assertEqual({self.OPEN[:8], self.OPEN_TAGGED[:8], OTHER[:8],
                                  self.DELIVERED[:8], self.DELIVERED_OTHER[:8]},
                                 {r[1] for r in rows})
                self.assertEqual('', err)

    def test_an_explicit_status_names_its_own_answer_and_outranks_both(self):
        rows, err = self.listed('--status', 'completed')
        self.assertEqual({self.DELIVERED[:8], self.DELIVERED_OTHER[:8]}, {r[1] for r in rows})
        self.assertEqual('', err)

        rows, err = self.listed('--status', 'todo', 'shelved', 'completed')
        self.assertEqual({self.OPEN[:8], self.OPEN_TAGGED[:8], OTHER[:8],
                          self.DELIVERED[:8], self.DELIVERED_OTHER[:8]}, {r[1] for r in rows})
        self.assertEqual('', err)

        # Standing --all aside too: the named statuses are what is listed.
        rows, _ = self.listed('--all', '--status', 'shelved')
        self.assertEqual({OTHER[:8]}, {r[1] for r in rows})

    def test_a_limit_counts_the_rows_this_line_shows_not_the_history_behind_them(self):
        """The stored rows are three unfinished and two delivered: a limit of four fits the whole
        unfinished set, so a delivered row never takes a slot."""
        rows, err = self.listed('--limit', '4')

        self.assertEqual({self.OPEN[:8], self.OPEN_TAGGED[:8], OTHER[:8]}, {r[1] for r in rows})
        self.assertIn('2 completed node(s) hidden', err)

    def test_a_ready_scan_carries_no_note(self):
        """Nothing ready can be completed, so a `--ready` line has nothing to keep back."""
        rows, err = self.listed('--ready')

        self.assertEqual({self.OPEN[:8], self.OPEN_TAGGED[:8]}, {r[1] for r in rows})
        self.assertEqual('', err)

    def test_a_row_carries_its_marks_in_one_fixed_order(self):
        """`unassigned` (no line owns this work), `in flight` (a line holds it -- a claim is not a
        status: the node is still `todo` on the graph), `light`, a non-auto mode -- each its own
        cell, in that order; the common row is the id and the title alone."""
        self.write_graph({
            self.OPEN: {'title': 'an open node', 'status': 'todo', 'dependencies': []},
            self.HELD: {'title': 'a held node', 'status': 'todo', 'dependencies': []},
            self.LIGHT: {'title': 'a light node', 'status': 'todo', 'dependencies': [],
                         'weight': 'light'},
            self.MANUAL: {'title': 'a discussion node', 'status': 'todo', 'dependencies': [],
                          'mode': 'manual'},
        })
        self.write_state([{'id': 'web', 'nodes': [],
                           'holding': [{'id': self.HELD, 'since': None}], 'path': []}])

        code, out, err = run(self.root, 'list')

        self.assertEqual(0, code, err or out)
        rows = {r[1]: r for r in self.thin(out)}
        self.assertEqual(['an open node', 'unassigned'], rows[self.OPEN[:8]][2])
        self.assertEqual(['a held node', 'in flight'], rows[self.HELD[:8]][2])
        self.assertEqual(['a light node', 'unassigned', 'light'], rows[self.LIGHT[:8]][2])
        self.assertEqual(['a discussion node', 'unassigned', 'manual'], rows[self.MANUAL[:8]][2])

    def test_verbose_rows_grow_their_edges_and_hide_the_same_way(self):
        code, out, err = run(self.root, 'list', '--verbose')
        self.assertEqual(0, code, err or out)
        rows = json.loads(out)

        self.assertEqual({self.OPEN, self.OPEN_TAGGED, OTHER}, {r['id'] for r in rows})
        for row in rows:
            self.assertIn('deps', row)
            self.assertIn('dependents', row)
        self.assertIn('2 completed node(s) hidden', err)

    def test_node_tags_are_retired_and_an_old_cell_is_skipped_never_migrated(self):
        """The tags axis is gone: `list --tags` is not a line this word takes, a row of `--from-file`
        carrying `tags` is refused as the unknown field it is, and a `tags` key an older tool left on
        a record is skipped on read -- echoed by nothing, migrated by no write.

        Ownership is the line's explicit subgraph; the graph record carries no filter vocabulary.
        """
        code, _out, err = run(self.root, 'list', '--tags', 'coding')
        self.assertNotEqual(0, code, '`list` took --tags after the retirement')
        self.assertIn('unrecognized arguments', err)

        # the old cell: visible to no reader, preserved by a rewrite
        code, out, err = run(self.root, 'list', '--all', '--verbose')
        self.assertEqual(0, code, err or out)
        row_b = [r for r in json.loads(out) if r['id'] == self.OPEN_TAGGED][0]
        self.assertNotIn('tags', row_b, 'the retired cell is echoed by nothing')

        code, out, err = run(self.root, 'update', self.OPEN_TAGGED, '--title', 'renamed')
        self.assertEqual(0, code, err or out)
        self.assertEqual(['coding'], self.graph()['nodes'][self.OPEN_TAGGED]['tags'],
                         'an update must not strip the unknown cell it does not know')

    def test_the_page_reads_the_default_out(self):
        code, out, err = run(self.root, 'list', '--help')

        self.assertEqual(0, code, err or out)
        self.assertIn('--all', out)
        self.assertIn('unfinished graph', out)


class TestTheModuleBindsNothingAtImport(ProjectCase):
    """The path is the caller's word: importing this file binds no project."""

    def test_a_fresh_module_points_at_no_project(self):
        mod = load_module()

        self.assertIsNone(mod.LEDGER_DIR)
        self.assertIsNone(mod.IDEAS_JSON)
        self.assertIsNone(mod.STATE_JSON)

    def test_a_command_without_a_project_says_so(self):
        mod = load_module()
        err = io.StringIO()

        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as caught:
            mod.cmd_list(mod.argparse.Namespace(status=None, ready=False, all=False,
                                                verbose=False, limit=0))

        self.assertEqual(1, caught.exception.code)
        self.assertIn('configure', err.getvalue())

    def test_configure_reads_the_project_the_caller_named(self):
        """cwd is elsewhere: whoever is named is the one read -- this case's process has cwd in
        tools/, and neither temp project is there."""
        other = Path(tempfile.mkdtemp(prefix='dag-cli-other-'))
        self.addCleanup(shutil.rmtree, other, ignore_errors=True)
        (other / '.superworker').mkdir(parents=True, exist_ok=True)
        (other / '.superworker' / 'ideas.json').write_text(
            json.dumps({'nodes': {A: {'title': 'elsewhere', 'status': 'todo',
                                      'dependencies': []}}}), encoding='utf-8')
        self.write_graph({B: {'title': 'here', 'status': 'todo', 'dependencies': []}})
        mod = load_module()

        mod.configure(other)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            mod.cmd_list(mod.argparse.Namespace(status=None, ready=False, all=False,
                                                verbose=True, limit=0))

        listed = json.loads(out.getvalue())
        self.assertEqual([A], [e['id'] for e in listed])


class TestTheSessionNoteIsBestEffort(ProjectCase):
    """The note is plumbing: whether it cannot be written or cannot be deleted, it warns one line
    and the graph edit lands anyway."""

    def boom(self):
        """A session-note that blows up on load: both actions in the module go through this."""
        class Broken:
            def drop(self, project, node_id):
                raise OSError('the note cannot be loaded')

            def append(self, project, node_id, role, session):
                raise OSError('the note cannot be loaded')

        return Broken()

    def test_a_note_that_cannot_be_removed_does_not_fail_rm(self):
        self.write_graph({A: {'title': 'one slot', 'status': 'todo', 'dependencies': []}})
        mod = load_module()
        mod.configure(self.root)
        mod._session_note = self.boom
        err = io.StringIO()

        with contextlib.redirect_stderr(err):
            mod.cmd_rm(mod.argparse.Namespace(uuid=A[:8], force=False))

        self.assertNotIn(A, self.graph()['nodes'], 'the node must be gone from the graph')
        self.assertIn('Warning', err.getvalue())

    def test_a_note_that_cannot_be_written_does_not_fail_add(self):
        mod = load_module()
        mod.configure(self.root)
        mod._session_note = self.boom
        args = mod.argparse.Namespace(title='one slot', from_file=None, depends_on=None,
                                      mode=None, weight=None, cycle=None,
                                      inserted_by=None)
        err = io.StringIO()

        with mock.patch.dict(os.environ, {'DSH_SESSION_ID': 'session-x'}):
            with contextlib.redirect_stderr(err):
                mod.cmd_add(args)

        self.assertEqual(1, len(self.graph()['nodes']), 'the node must have landed in the graph')
        self.assertIn('Warning', err.getvalue())


class TestTheBatch(ProjectCase):
    """`add --from-file`: several nodes as one graph write, with `ref`s to point rows at each other.

    The property under test is the one the shape exists for -- a batch that cannot stand leaves no
    partial graph behind -- so the refusals below all check the record as well as the message.
    """

    def rows(self, payload) -> Path:
        path = self.root / 'rows.json'
        path.write_text(json.dumps(payload), encoding='utf-8')
        return path

    def added(self, out: str) -> list:
        return [line.split(': ', 1)[1].split()[0]
                for line in out.splitlines() if line.startswith('Node created:')]

    def test_a_batch_lands_every_row_and_wires_the_edges_between_them(self):
        batch = self.rows([
            {'ref': 'gateway', 'title': 'the gateway seam'},
            {'ref': 'pager', 'title': 'the pager', 'depends_on': ['gateway']},
        ])

        code, out, err = run(self.root, 'add', '--from-file', batch)

        self.assertEqual(0, code, err or out)
        first, second = self.added(out)
        nodes = self.graph()['nodes']
        self.assertEqual([first], nodes[second]['dependencies'])
        self.assertNotIn('ref', nodes[first], 'a ref is for the batch, never the record')

    def test_an_edge_named_twice_in_one_row_lands_once(self):
        """The same no-op the single `depend` makes: a batch cannot write a record `validate` would
        then call a duplicate edge."""
        batch = self.rows([
            {'ref': 'gateway', 'title': 'the gateway seam'},
            {'ref': 'pager', 'title': 'the pager', 'depends_on': ['gateway', 'gateway']},
        ])

        code, out, err = run(self.root, 'add', '--from-file', batch)

        self.assertEqual(0, code, err or out)
        first, second = self.added(out)
        self.assertEqual([first], self.graph()['nodes'][second]['dependencies'])
        self.assertEqual(0, run(self.root, 'validate')[0])

    def test_a_row_may_depend_on_a_node_already_on_the_graph(self):
        self.write_graph({A: {'title': 'one slot', 'status': 'todo', 'dependencies': []}})
        batch = self.rows([{'title': 'the newcomer', 'depends_on': [A]}])

        code, out, err = run(self.root, 'add', '--from-file', batch)

        self.assertEqual(0, code, err or out)
        self.assertEqual([A], self.graph()['nodes'][self.added(out)[0]]['dependencies'])

    def test_a_bad_row_refuses_the_whole_batch_and_writes_nothing(self):
        """The point of one write: the first row is good and must still not land."""
        batch = self.rows([{'title': 'a good row'}, {'title': 'x', 'bogus': 1}])

        code, out, err = run(self.root, 'add', '--from-file', batch)

        self.assertEqual(2, code, out or err)
        self.assertIn('unknown field', err)
        self.assertEqual({}, self.nodes_or_empty(), 'a refused batch left a partial graph')

    def test_a_cycle_inside_the_batch_is_refused_before_anything_lands(self):
        batch = self.rows([{'ref': 'a', 'title': 'first', 'depends_on': ['b']},
                           {'ref': 'b', 'title': 'second', 'depends_on': ['a']}])

        code, out, err = run(self.root, 'add', '--from-file', batch)

        self.assertEqual(2, code, out or err)
        self.assertIn('cycle detected', err)
        self.assertEqual({}, self.nodes_or_empty())

    def test_two_rows_may_not_carry_the_same_ref(self):
        batch = self.rows([{'ref': 'a', 'title': 'first'}, {'ref': 'a', 'title': 'second'}])

        code, out, err = run(self.root, 'add', '--from-file', batch)

        self.assertEqual(2, code, out or err)
        self.assertIn('carried by an earlier row', err)
        self.assertEqual({}, self.nodes_or_empty())

    def test_an_empty_array_is_not_a_batch(self):
        code, out, err = run(self.root, 'add', '--from-file', self.rows([]))

        self.assertEqual(2, code, out or err)
        self.assertIn('non-empty array', err)

    def test_a_file_that_is_not_json_is_refused_by_name(self):
        path = self.root / 'rows.json'
        path.write_text('not json at all', encoding='utf-8')

        code, out, err = run(self.root, 'add', '--from-file', path)

        self.assertEqual(2, code, out or err)
        self.assertIn('is not valid JSON', err)

    def test_a_row_carrying_a_retired_field_refuses_the_batch(self):
        """Node-level tags are retired: a row carrying `tags` is one typo of that kind, and the
        whole batch is refused before anything lands."""
        batch = self.rows([{'ref': 'gateway', 'title': 'the gateway seam', 'tags': ['coding']}])

        code, out, err = run(self.root, 'add', '--from-file', batch)

        self.assertEqual(2, code, out or err)
        self.assertIn("unknown field 'tags'", err)
        self.assertEqual({}, self.nodes_or_empty())

    def test_the_batch_and_the_per_node_options_are_told_apart(self):
        batch = self.rows([{'title': 'a row'}])

        code, out, err = run(self.root, 'add', '--from-file', batch, '--mode', 'auto')

        self.assertEqual(2, code, out or err)
        self.assertIn("drop --mode", err)
        self.assertEqual({}, self.nodes_or_empty())

    def test_a_title_and_a_file_together_are_refused(self):
        code, out, err = run(self.root, 'add', 'one title', '--from-file', self.rows([{'title': 'x'}]))

        self.assertEqual(2, code, out or err)
        self.assertIn('give either a title or --from-file', err)


class TestTheNodeRecordCarriesNoDescription(ProjectCase):
    """A node's record holds its title and its cells; what it is FOR lives in `spec.md`.

    The field is gone, so a second positional word is a mistyped call the parser answers -- and the
    title a node lands with is the whole title, never the first word of one.
    """

    def test_a_multi_word_title_is_refused_rather_than_split(self):
        code, out, err = run(self.root, 'add', 'my', 'multi', 'word', 'title')

        self.assertEqual(2, code, out or err)
        self.assertIn('unrecognized arguments', err)
        self.assertEqual({}, self.nodes_or_empty())

    def test_the_record_has_no_description_cell_and_info_prints_none(self):
        uid = self.add('one slot')

        self.assertNotIn('description', self.graph()['nodes'][uid])
        code, out, err = run(self.root, 'info', uid)
        self.assertEqual(0, code, err or out)
        self.assertNotIn('description', json.loads(out))

    def test_update_no_longer_offers_the_description_flag(self):
        uid = self.add('one slot')

        code, out, err = run(self.root, 'update', uid, '--desc', 'a new description')

        self.assertEqual(2, code, out or err)
        self.assertIn('unrecognized arguments', err)

    def test_a_call_that_names_no_change_is_a_refusal(self):
        """It used to answer on stderr with a success code, so a caller could not tell."""
        uid = self.add('one slot')

        code, out, err = run(self.root, 'update', uid)

        self.assertEqual(2, code, out or err)
        self.assertIn('No changes', err)

    def test_a_change_that_lands_says_so(self):
        uid = self.add('one slot')

        code, out, err = run(self.root, 'update', uid, '--title', 'another name')

        self.assertEqual(0, code, err or out)
        self.assertIn('Updated', out)
        self.assertEqual('another name', self.graph()['nodes'][uid]['title'])

    def test_a_status_write_says_what_it_reads(self):
        uid = self.add('one slot')

        code, out, err = run(self.root, 'status', uid, 'completed')

        self.assertEqual(0, code, err or out)
        self.assertIn('STATUS:', out)
        self.assertIn('completed', out)


class TestTheTokenReading(ProjectCase):
    """The one reading of one token of a call line: `--` ends the flags (every word after it is a
    value), a negative number is a value and not a flag, and a flag-shaped token never becomes an
    option's value -- the boundary where a title that starts with a dash stays reachable, and
    where a collection stops so the next flag keeps its own word."""

    def test_a_flag_shaped_title_registers_after_the_terminator(self):
        code, out, err = run(self.root, 'add', '--', '--weird-title')

        self.assertEqual(0, code, err or out)
        uid = out.split(':', 1)[1].split()[0]
        self.assertEqual('--weird-title', self.graph()['nodes'][uid]['title'])

    def test_a_negative_number_is_a_value_and_not_a_flag(self):
        code, out, err = run(self.root, 'add', '-5')

        self.assertEqual(0, code, err or out)
        uid = out.split(':', 1)[1].split()[0]
        self.assertEqual('-5', self.graph()['nodes'][uid]['title'])

    def test_a_flag_shaped_token_never_becomes_an_options_value(self):
        code, out, err = run(self.root, 'add', 't1', '--mode', '--cycle', 'c1')

        self.assertEqual(2, code, out)
        self.assertIn('expected one argument', err)
        self.assertEqual({}, self.nodes_or_empty(), 'the refused call wrote nothing')

    def test_a_collection_stops_at_the_next_flag_keeping_its_value(self):
        """The title positional stops collecting at `--cycle`, so the flag keeps its own word: the
        call is refused for the unknown line it names (`demo`), never a scrambled value -- and a
        refused coloring leaves the node on the graph, reading `unassigned`."""
        code, out, err = run(self.root, 'add', 't1', '--cycle', 'demo')

        self.assertEqual(2, code, out)
        self.assertIn('cycle "demo" not found', err, 'the refusal names the value --cycle kept')
        landed = list(self.graph()['nodes'].values())
        self.assertEqual(['t1'], [node['title'] for node in landed])


class TestTheSearchTiers(ProjectCase):
    """The default tier matches titles in memory; `--verbose` also reads each node's `spec.md`."""

    def setUp(self):
        super().setUp()
        self.uid = self.add('the plain holder')

    def write_spec(self, body: str) -> Path:
        path = Path(run(self.root, 'open', self.uid)[1])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding='utf-8')
        return path

    def test_the_default_tier_reads_no_file_and_misses_a_body_only_match(self):
        self.write_spec('a retry storm at the gateway seam must not double-charge')

        code, out, err = run(self.root, 'search', 'retry')

        self.assertEqual(0, code, err or out)
        self.assertEqual([], json.loads(out), 'the default tier must not read spec.md')

    def test_the_deep_tier_finds_the_body_and_says_where_it_matched(self):
        self.write_spec('a retry storm at the gateway seam must not double-charge')

        code, out, err = run(self.root, 'search', 'retry', '--verbose')

        self.assertEqual(0, code, err or out)
        hit = json.loads(out)[0]
        self.assertEqual('spec', hit['match'])
        self.assertIn('retry', hit['snippet'])
        self.assertEqual(self.uid, hit['id'])

    def test_a_body_hit_hands_back_a_window_not_the_whole_spec(self):
        self.write_spec('x' * 200 + ' the needle ' + 'y' * 200)

        code, out, err = run(self.root, 'search', 'the needle', '--verbose')

        self.assertEqual(0, code, err or out)
        snippet = json.loads(out)[0]['snippet']
        self.assertIn('the needle', snippet)
        self.assertTrue(snippet.startswith('...') and snippet.endswith('...'))
        self.assertLess(len(snippet), 400, 'the snippet is a window, not the file')

    def test_a_title_hit_says_so_under_the_deep_tier_too(self):
        code, out, err = run(self.root, 'search', 'holder', '--verbose')

        self.assertEqual(0, code, err or out)
        self.assertEqual('title', json.loads(out)[0]['match'])

    def test_a_node_whose_spec_is_not_written_yet_is_skipped_not_an_error(self):
        code, out, err = run(self.root, 'search', 'anything', '--verbose')

        self.assertEqual(0, code, err or out)
        self.assertEqual([], json.loads(out))


class TestTheValidateChecks(ProjectCase):
    """`validate` names every record defect it can see, and judges only the three that break the
    graph: a cycle, a dangling reference, an edge written twice.

    An isolated node is a reading, not a failure: a graph of one is one, and a node the user has
    built ahead of its neighbours is legal.
    """

    NODE = 'aaaaaaaa-1111-4111-8111-111111111111'
    OTHER = 'bbbbbbbb-2222-4222-8222-222222222222'

    def node(self, deps=None):
        return {'title': 'a slot', 'status': 'todo', 'mode': 'auto', 'dependencies': deps or []}

    def test_a_clean_graph_passes_every_check(self):
        self.write_graph({self.NODE: self.node(), self.OTHER: self.node([self.NODE])})

        code, out, err = run(self.root, 'validate')

        self.assertEqual(0, code, err or out)
        self.assertIn('PASS  check=no_cycles', out)
        self.assertIn('PASS  check=no_dangling', out)
        self.assertIn('PASS  check=no_duplicate_edges', out)

    def test_an_edge_written_twice_fails(self):
        self.write_graph({self.NODE: self.node(),
                          self.OTHER: self.node([self.NODE, self.NODE])})

        code, out, err = run(self.root, 'validate')

        self.assertEqual(1, code, out or err)
        self.assertIn('FAIL  check=no_duplicate_edges', out)
        self.assertIn(self.OTHER, out)

    def test_a_dangling_reference_fails(self):
        self.write_graph({self.NODE: self.node(['dddddddd-4444-4444-8444-444444444444'])})

        code, out, err = run(self.root, 'validate')

        self.assertEqual(1, code, err or out)
        self.assertIn('FAIL  check=no_dangling', out)

    def test_an_isolated_node_is_named_and_still_passes(self):
        self.write_graph({self.NODE: self.node(), self.OTHER: self.node()})

        code, out, err = run(self.root, 'validate')

        self.assertEqual(0, code, err or out)
        self.assertIn('Isolated nodes (2)', out)
        self.assertIn(self.NODE, out)

    def test_the_only_node_in_a_graph_is_not_called_isolated(self):
        """One node with nothing around it has nothing to be isolated from."""
        self.write_graph({self.NODE: self.node()})

        code, out, err = run(self.root, 'validate')

        self.assertEqual(0, code, err or out)
        self.assertNotIn('Isolated nodes', out)


if __name__ == '__main__':
    unittest.main(verbosity=2)
