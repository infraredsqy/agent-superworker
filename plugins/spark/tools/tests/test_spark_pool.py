"""The spark pool: the word face, the promoted target stored verbatim, and the by-entry merge.

The verbs run through this folder's own entry (`impl.py`) in a temp project — a real process per
line, the way `sw` runs the word — and the merge runs through the real driver
(`tools/conduct/ledger-merge.py`) on hand-built sides. No session is ever opened, and nothing here
touches a graph.

How to run (either works):

    python -m unittest discover -s plugins/spark/tools/tests -t plugins/spark/tools
    python plugins/spark/tools/tests/test_spark_pool.py
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPARK_PY = HERE.parents[1] / 'impl.py'
MERGE_PY = HERE.parents[3] / 'tools' / 'conduct' / 'ledger-merge.py'

USAGE_HEAD = 'usage: spark <verb> [options]'


class PoolCase(unittest.TestCase):
    """A temp fake project: the ledger looks init-ed, and each line runs a real process."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='spark-pool-'))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        ledger = self.root / '.superworker'
        ledger.mkdir(parents=True, exist_ok=True)
        (ledger / '.gitignore').write_text('meta/\nworktrees/\ntemp/\n', encoding='utf-8')
        (ledger / '.gitattributes').write_text('** -text\n', encoding='utf-8')

    def spark(self, *argv: str):
        proc = subprocess.run([sys.executable, '-X', 'utf8', str(SPARK_PY), *argv],
                              cwd=str(self.root), capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=60)
        return proc.returncode, proc.stdout, proc.stderr

    def add(self, title: str, *extra: str) -> str:
        code, out, err = self.spark('add', title, *extra)
        self.assertEqual(0, code, err or out)
        return out.strip().removeprefix('Spark created: ').strip()

    def pool(self) -> dict:
        path = self.root / '.superworker' / 'sparks.json'
        return json.loads(path.read_text(encoding='utf-8'))['sparks']

    def merge(self, base, ours, theirs) -> int:
        """One driver run over three hand-built sides, named by the record's own path. Returns the
        driver's exit code."""
        sides = {}
        for name, data in (('base', base), ('ours', ours), ('theirs', theirs)):
            path = self.root / f'{name}-sparks.json'
            if data is None:
                path.write_bytes(b'')
            else:
                path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
            sides[name] = path
        proc = subprocess.run(
            [sys.executable, '-X', 'utf8', str(MERGE_PY),
             str(sides['base']), str(sides['ours']), str(sides['theirs']),
             '.superworker/sparks.json'],
            cwd=str(self.root), capture_output=True, text=True, encoding='utf-8',
            errors='replace', timeout=60)
        return proc.returncode


class TestTheWordFace(PoolCase):

    def test_the_pool_verbs_and_the_lines_they_refuse(self):
        """add parks, promote records the caller's target verbatim, drop sets aside; the listing
        reads open sparks first. A line the surface cannot read is exit 2 with the usage head; a
        state the pool refuses is exit 1."""
        first = self.add('an idea worth keeping', '--note', 'from the shower')
        second = self.add('second thought')

        # a spark is not graph work: the pool's record carries it, the graph's record does not
        self.assertEqual({first, second}, set(self.pool()))
        self.assertFalse((self.root / '.superworker' / 'ideas.json').exists(),
                         'a spark entered the graph')

        # promote records what it became -- the target stored verbatim, nothing created behind it
        code, out, err = self.spark('promote', second, '--node', '0180-face-node')
        self.assertEqual(0, code, err or out)
        self.assertEqual(f'Spark promoted: {second} -> 0180-face-node', out.strip())
        self.assertEqual('0180-face-node', self.pool()[second]['promoted_to'])
        self.assertEqual('promoted', self.pool()[second]['status'])
        self.assertFalse((self.root / '.superworker' / 'ideas.json').exists())

        # drop sets one aside; the listing reads open first, then promoted, then dropped
        code, out, _err = self.spark('drop', first)
        self.assertEqual(0, code)
        self.assertEqual(f'Spark dropped: {first}', out.strip())
        code, out, _err = self.spark('list')
        self.assertEqual(0, code)
        self.assertEqual([second, first], [row.split('  ')[0] for row in out.strip().splitlines()])
        self.assertIn(f'{second}  promoted  second thought  -> 0180-face-node', out)
        # --json hands the rows as records, so a caller that follows up does not parse prose
        code, out, _err = self.spark('list', '--json')
        self.assertEqual(0, code)
        rows = json.loads(out)
        self.assertEqual([second, first], [row['id'] for row in rows])

        # the refusals: a state the record is already in is exit 1, and says which state
        self.assertEqual(1, self.spark('promote', second, '--cycle', 'again')[0])
        self.assertIn('already promoted', self.spark('promote', second, '--cycle', 'again')[2])
        self.assertEqual(1, self.spark('promote', 'never-filed', '--node', 'x')[0])
        self.assertIn('not found', self.spark('promote', 'never-filed', '--node', 'x')[2])
        self.assertEqual(1, self.spark('drop', second)[0])
        self.assertIn('already promoted', self.spark('drop', second)[2])

        # a line the surface cannot read is exit 2, answered with the usage head
        for argv in (('bogus',),
                     ('add',),
                     ('add', 'a', 'b'),
                     ('promote', second),
                     ('promote', second, '--node', 'a', '--cycle', 'b'),
                     ('list', '--status', 'someday'),
                     ('drop',),
                     ('list', '--nope')):
            with self.subTest(line=' '.join(argv)):
                code, out, err = self.spark(*argv)
                self.assertEqual(2, code, f'exit was {code}: {out} {err}')
                self.assertTrue(err.startswith(USAGE_HEAD),
                                f'the refusal does not carry the usage head: {err}')
                self.assertNotIn(USAGE_HEAD, out)

        # a well-formed line that only asks for the page is a success
        self.assertEqual(0, self.spark('help')[0])
        self.assertEqual(0, self.spark()[0])
        self.assertEqual(0, self.spark('add', 'ok', '--help')[0])


class TestARecordThatDoesNotRead(PoolCase):
    """The one refusal that ends the word with code 2 and one `Nothing was run` sentence: the line
    was well formed, the record under it does not read, and not one byte moved. A state the pool
    refuses stays exit 1 -- there the record read fine."""

    def test_a_corrupt_pool_is_refused_code_2_and_touched_not(self):
        """Bad bytes under `sparks.json` turn every verb away with exit 2, the sentence names the
        word and the record and points at `doctor`, and the pool's bytes are exactly what they
        were."""
        path = self.root / '.superworker' / 'sparks.json'
        corrupt = b'{ half a pool'
        path.write_bytes(corrupt)

        for argv in (('list',), ('add', 'a fresh idea'),
                     ('promote', 'whatever', '--node', 'x'), ('drop', 'whatever')):
            with self.subTest(line=' '.join(argv)):
                code, out, err = self.spark(*argv)
                self.assertEqual(2, code, f'exit was {code}: {out} {err}')
                self.assertIn('Nothing was run', err, err)
                self.assertIn('spark', err, err)
                self.assertIn('doctor', err, err)
                self.assertEqual(corrupt, path.read_bytes(), 'a refused word moved a byte')

        # a state the record refuses is the other ending: the record read fine, the pool says no
        path.unlink()
        first = self.add('an idea')
        path.write_text(json.dumps({'version': 1, 'sparks': {first: {
            'id': first, 'title': 'x', 'status': 'promoted', 'promoted_to': 'n',
            'created_at': '2026-01-01T00:00:00Z'}}}, ensure_ascii=False), encoding='utf-8')
        code, out, err = self.spark('promote', first, '--node', 'again')
        self.assertEqual(1, code, err or out)
        self.assertIn('already promoted', err)


class TestTheByEntryMerge(PoolCase):

    def test_two_machines_sparks_come_back_together_one_entry_at_a_time(self):
        """An entry one side has is kept whole; an entry both sides have is field by field; one
        field changed to two values is a conflict and not a byte is written; the merged bytes are
        the owner's own."""
        kept = {'id': 'kept-on-theirs', 'title': 'parked over there', 'status': 'open',
                'promoted_to': None, 'created_at': '2026-01-01T00:00:00Z'}
        shared = {'id': 'on-both', 'title': 'the shared one', 'status': 'open',
                  'promoted_to': None, 'created_at': '2026-01-02T00:00:00Z'}
        base = {'version': 1, 'sparks': {shared['id']: dict(shared)}}
        ours = {'version': 1, 'sparks': {shared['id']: dict(shared)}}
        theirs = {'version': 1, 'sparks': {shared['id']: dict(shared), kept['id']: kept}}
        ours_path = self.root / 'ours-sparks.json'

        code = self.merge(base, ours, theirs)
        self.assertEqual(0, code, 'a union of sparks merged as a conflict')
        merged = json.loads(ours_path.read_text(encoding='utf-8'))
        self.assertEqual({shared['id'], kept['id']}, set(merged['sparks']))
        self.assertEqual('parked over there', merged['sparks'][kept['id']]['title'])

        # one side promoted the shared spark, the other left it: that side's act stands
        ours['sparks'][shared['id']] = {**shared, 'status': 'promoted',
                                        'promoted_to': '0180-node-from-ours'}
        code = self.merge(base, ours, theirs)
        self.assertEqual(0, code)
        merged = json.loads(ours_path.read_text(encoding='utf-8'))
        self.assertEqual('0180-node-from-ours', merged['sparks'][shared['id']]['promoted_to'])

        # both sides promoted it, to different places: a real disagreement, a human settles it
        theirs['sparks'][shared['id']] = {**shared, 'status': 'promoted',
                                          'promoted_to': '0180-node-from-theirs'}
        expected = json.dumps(ours, ensure_ascii=False).encode('utf-8')  # what the sides hand over
        code = self.merge(base, ours, theirs)
        self.assertEqual(1, code, 'two promoted_to values merged without a human')
        self.assertEqual(expected, ours_path.read_bytes(),
                         'a conflicted merge wrote a byte')


if __name__ == '__main__':
    unittest.main(verbosity=2)
