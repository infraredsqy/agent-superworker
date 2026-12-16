"""Automatic ids and the id assignment of one batch pool entry: a duplicate yields, inside the
batch and against the pool alike.

An automatic id is "module + the first 40 characters of the title's slug", so in one scan several
rows with the same title prefix compute one id -- each of them is a real entry. The slug keeps
every Unicode letter or digit (a CJK title reads as words, not as `untitled`), and a title that
washes clean away (punctuation only) stamps its severity and day in instead. This case watches the
yielding: a duplicate inside the batch yields (`-2`, `-3`, and the row is named in the output), and
so does a duplicate of an id the pool already holds -- the pool's own ids sit in the same table the
batch's do, so a generated id stays free across the whole pool and a re-run of one scan never comes
back as a silent "already exists" skip.

How to run (either works):

    python -m unittest discover -s plugins/issue/tools/tests -t plugins/issue/tools
    python plugins/issue/tools/tests/test_auto_id.py
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone

TOOL = Path(__file__).resolve().parent.parent / 'issue_manager.py'
STORAGE_PY = TOOL.parent / 'storage.py'
#: 50 x's: once the slug is cut to 40 characters, every one of these titles shares one prefix.
X = 'x' * 50
SLUG = 'x' * 40


def _today() -> str:
    """The day the tool would stamp: the record shape's UTC spelling, its first ten characters."""
    return datetime.now(timezone.utc).strftime('%Y%m%d')


def load_storage():
    """A copy of `storage.py` by path -- `_auto_id` is a pure function that touches no project."""
    spec = importlib.util.spec_from_file_location('issue_auto_id_case', STORAGE_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestAutoIdFromATitle(unittest.TestCase):
    """A title in, an id out."""

    def setUp(self):
        self.auto_id = load_storage()._auto_id

    def test_a_missing_or_empty_title_becomes_untitled(self):
        self.assertEqual('demo-untitled', self.auto_id({'module': 'demo'}))
        self.assertEqual('demo-untitled', self.auto_id({'module': 'demo', 'title': ''}))

    def test_a_title_with_no_ascii_word_characters_becomes_untitled(self):
        # A title of pure punctuation washes clean away even now, so the id stamps the severity
        # and the batch's day in -- two such findings stay distinguishable instead of sharing one
        # `untitled` name.
        self.assertEqual('demo-untitled-P3-20261211',
                         self.auto_id({'module': 'demo', 'title': '!!!'},
                                      '2026-12-11T10:00:00.000000Z'))
        self.assertEqual('unknown-untitled-P1-20261211',
                         self.auto_id({'title': '!!!', 'severity': 'P1'}, '2026-12-11T10:00:00Z'))

    def test_a_cjk_title_reads_as_words_not_untitled(self):
        # The slug keeps every Unicode letter or digit: a CJK title is words, and two different
        # CJK titles compute two different ids.
        self.assertEqual('demo-高亮遮挡箭头', self.auto_id({'module': 'demo', 'title': '高亮遮挡箭头'}))
        self.assertNotEqual(self.auto_id({'module': 'demo', 'title': '高亮遮挡箭头'}),
                            self.auto_id({'module': 'demo', 'title': '展开箭头被遮挡'}))

    def test_a_long_title_stops_at_forty_characters(self):
        """Where duplicates come from: titles whose first 40 characters are equal compute one id."""
        self.assertEqual(f'demo-{SLUG}', self.auto_id({'module': 'demo', 'title': f'{X} alpha'}))
        self.assertEqual(self.auto_id({'module': 'demo', 'title': f'{X} alpha'}),
                         self.auto_id({'module': 'demo', 'title': f'{X} beta'}))


class BatchCase(unittest.TestCase):
    """A temp fake project: the ledger looks init-ed, and batch pool entry runs a real process."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='issue-auto-id-'))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        # The two marker files are the proof that "this ledger has been init-ed": a write command
        # stops without them.
        ledger = self.root / '.superworker'
        ledger.mkdir(parents=True, exist_ok=True)
        (ledger / '.gitignore').write_text('meta/\nworktrees/\ntemp/\n', encoding='utf-8')
        (ledger / '.gitattributes').write_text('** -text\n', encoding='utf-8')

    def cli(self, *argv: str):
        proc = subprocess.run([sys.executable, '-X', 'utf8', str(TOOL), *argv], cwd=str(self.root),
                              capture_output=True, text=True, encoding='utf-8', errors='replace')
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()

    def add_batch(self, items):
        batch = self.root / 'batch.json'
        batch.write_text(json.dumps(items, ensure_ascii=False), encoding='utf-8')
        return self.cli('add', '--from-file', str(batch), '--auto-id')

    def ids(self):
        code, out, err = self.cli('list', '--verbose')
        self.assertEqual(code, 0, err or out)
        return sorted(i['id'] for i in json.loads(out))


class TestOneBatchOfAutoIds(BatchCase):

    def test_two_titles_sharing_a_prefix_both_land(self):
        code, out, err = self.add_batch([{'module': 'demo', 'title': f'{X} alpha'},
                                         {'module': 'demo', 'title': f'{X} beta'}])

        self.assertEqual(code, 0, err or out)
        self.assertEqual([f'demo-{SLUG}', f'demo-{SLUG}-2'], self.ids())
        self.assertIn('Batch import: 2 created, 0 skipped', out)

    def test_every_disambiguated_id_is_named_with_its_row(self):
        code, out, err = self.add_batch([{'module': 'demo', 'title': f'{X} alpha'},
                                         {'module': 'demo', 'title': f'{X} beta'},
                                         {'module': 'demo', 'title': f'{X} gamma'}])

        self.assertEqual(code, 0, err or out)
        self.assertIn(f'Auto-id disambiguated: row 2 "demo-{SLUG}" -> "demo-{SLUG}-2"', out)
        self.assertIn(f'Auto-id disambiguated: row 3 "demo-{SLUG}" -> "demo-{SLUG}-3"', out)
        self.assertEqual(3, len(self.ids()))

    def test_an_explicit_id_in_the_batch_holds_its_name_too(self):
        """An id written out explicitly inside the batch holds its name too: a later automatic
        one yields."""
        code, out, err = self.add_batch([{'id': 'demo-untitled', 'module': 'demo'},
                                         {'module': 'demo', 'title': '!!!'}])

        self.assertEqual(code, 0, err or out)
        self.assertEqual(['demo-untitled', f'demo-untitled-P3-{_today()}'], self.ids())

    def test_an_id_already_in_the_pool_yields_like_any_duplicate(self):
        """The pool's own ids sit in the same table the batch's do: an automatic id that computes
        to one the pool holds yields a suffix, and the row is named -- a generated duplicate never
        comes back as a silent skip."""
        code, out, err = self.cli('add', '--id', 'demo-old', '--title', 'old', '--module', 'demo')
        self.assertEqual(code, 0, err or out)

        code, out, err = self.add_batch([{'module': 'demo', 'title': 'old'}])

        self.assertEqual(code, 0, err or out)
        self.assertIn('Auto-id disambiguated: row 1 "demo-old" -> "demo-old-2"', out)
        self.assertEqual(['demo-old', 'demo-old-2'], self.ids())
        self.assertIn('Batch import: 1 created, 0 skipped', out)

    def test_a_skipped_explicit_id_still_holds_its_name_for_the_next_row(self):
        """Row 1's explicit id collides with the pool's entry → that row skips; row 2 computes the
        same id automatically and still yields."""
        code, out, err = self.cli('add', '--id', 'demo-old', '--title', 'old', '--module', 'demo')
        self.assertEqual(code, 0, err or out)

        code, out, err = self.add_batch([{'id': 'demo-old', 'module': 'demo', 'title': 'again'},
                                         {'module': 'demo', 'title': 'old'}])

        self.assertEqual(code, 0, err or out)
        self.assertIn('Batch import: 1 created, 1 skipped', out)
        self.assertIn('Auto-id disambiguated: row 2 "demo-old" -> "demo-old-2"', out)
        self.assertIn('issue "demo-old" already exists, skipping', err)
        self.assertEqual(['demo-old', 'demo-old-2'], self.ids())

    def test_the_same_file_a_second_time_yields_new_ids(self):
        """A re-run of one scan is a new pass, and its ids stay free against the pool: every
        generated duplicate yields a suffix rather than silently skipping."""
        items = [{'module': 'demo', 'title': f'{X} alpha'},
                 {'module': 'demo', 'title': f'{X} beta'}]
        code, out, err = self.add_batch(items)
        self.assertEqual(code, 0, err or out)

        code, out, err = self.add_batch(items)

        self.assertEqual(code, 0, err or out)
        self.assertIn('Batch import: 2 created, 0 skipped', out)
        self.assertIn('-> "demo-x', out, 'the yielded ids are named with their rows')
        self.assertEqual(4, len(self.ids()))


if __name__ == '__main__':
    unittest.main(verbosity=2)
