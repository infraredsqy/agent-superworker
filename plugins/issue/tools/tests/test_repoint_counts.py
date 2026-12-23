"""The two counts the plan-path hand-over answers: `pending` is how many values still named the
old directory when the pool's own writer was asked (counted off the values before any replacement
ran), `rewritten` is how many of those actually moved. The two stay apart so a value that was seen
but not repointed is exactly the case the migration's warning names.

How to run (either works):

    python -m unittest discover -s plugins/issue/tools/tests -t plugins/issue/tools
    python plugins/issue/tools/tests/test_repoint_counts.py
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

STORAGE_PY = Path(__file__).resolve().parent.parent / 'storage.py'


def load_storage():
    """A fresh copy of `storage.py` loaded by path -- one per case, so bindings do not leak."""
    spec = importlib.util.spec_from_file_location('issue_repoint_case', STORAGE_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class RepointCase(unittest.TestCase):
    """A temp project whose pool carries plan paths around one record directory."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='issue-repoint-'))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        ledger = self.root / '.superworker'
        ledger.mkdir(parents=True)
        (ledger / '.gitignore').write_text('meta/\nworktrees/\ntemp/\n', encoding='utf-8')
        (ledger / '.gitattributes').write_text('** -text\n', encoding='utf-8')
        (ledger / 'issues').mkdir()
        self.pool_path = ledger / 'issues' / 'issues.json'
        self.storage = load_storage()

    def seed(self, issues: dict) -> None:
        self.pool_path.write_text(json.dumps({'version': 1, 'issues': issues}, ensure_ascii=False),
                                  encoding='utf-8')

    def repoint(self, from_dir: str, to_dir: str) -> dict:
        return self.storage.repoint_plan_paths(self.root, {'from': from_dir, 'to': to_dir})

    def read_pool(self) -> dict:
        return json.loads(self.pool_path.read_text(encoding='utf-8'))['issues']


class TestTheTwoReadingsStayApart(RepointCase):

    def test_a_rename_counts_and_moves_exactly_the_matching_values(self):
        """`pending` and `rewritten` agree on an ordinary move: the values naming the old directory
        at its start or behind a separator are repointed; a directory that merely begins with the
        old name's letters is somebody else's and stays as it is."""
        self.seed({
            'at-root': {'id': 'at-root', 'plan_path': '.old/plans/a.md'},
            'nested': {'id': 'nested', 'plan_path': 'docs/.old/plans/b.md'},
            'prefix-only': {'id': 'prefix-only', 'plan_path': '.oldnotes/keep.md'},
            'free-text': {'id': 'free-text', 'title': 'the old directory .old/ is named in prose'},
        })

        counts = self.repoint('.old', '.new')

        self.assertEqual({'pending': 2, 'rewritten': 2}, counts)
        pool = self.read_pool()
        self.assertEqual('.new/plans/a.md', pool['at-root']['plan_path'])
        self.assertEqual('docs/.new/plans/b.md', pool['nested']['plan_path'])
        self.assertEqual('.oldnotes/keep.md', pool['prefix-only']['plan_path'],
                         'somebody else\'s directory was rewritten')
        self.assertNotIn('.new', pool['free-text'].get('title', ''),
                         'free text was rewritten')

    def test_a_move_that_repoints_nothing_still_counts_what_it_saw(self):
        """A hand-over whose new name is the old one moves no value -- yet the matching values were
        seen, and `pending` says so while `rewritten` stays at zero: the gap is the case the
        migration's warning names, and the pool's bytes do not move."""
        self.seed({
            'at-root': {'id': 'at-root', 'plan_path': '.old/plans/a.md'},
            'nested': {'id': 'nested', 'plan_path': 'docs/.old/plans/b.md'},
        })
        before = self.pool_path.read_bytes()

        counts = self.repoint('.old', '.old')

        self.assertEqual({'pending': 2, 'rewritten': 0}, counts,
                         'seen-but-not-repointed values were not counted')
        self.assertEqual(before, self.pool_path.read_bytes(), 'a no-op hand-over moved a byte')

    def test_an_absent_pool_answers_zero_of_both(self):
        self.assertEqual({'pending': 0, 'rewritten': 0}, self.repoint('.old', '.new'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
