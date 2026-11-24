"""`list` and `by_module`: the pool's two debt readings.

`list` opens on the entries the pool still owes (`OWED`): `resolving` counts, someone is on it,
but it is not closed. `--all` is the whole account, settled rows included; `--status` names one
status and needs no `--all`. `by_module` answers one map -- `{module: {count, weight}}` over the
same owed reading, the weight `weight`'s own rule (`decision: external` stays out) -- heaviest
module first, so "which module is the work in" is the first line a reader sees.

How to run (either works):

    python -m unittest discover -s plugins/issue/tools/tests -t plugins/issue/tools
    python plugins/issue/tools/tests/test_list_by_module.py
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / 'issue_manager.py'


def run(project: Path, *argv: str):
    """One real command: argv in, exit code and both output streams out."""
    proc = subprocess.run([sys.executable, str(TOOL), *argv], cwd=str(project),
                          capture_output=True, text=True, encoding='utf-8', errors='replace')
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


class PoolCase(unittest.TestCase):
    """An empty project: the ledger is laid out init-ed first, and entries go in through the cmd
    pool door."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='issue-list-'))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        ledger = self.root / '.superworker'
        ledger.mkdir(parents=True, exist_ok=True)
        (ledger / '.gitignore').write_text('meta/\nworktrees/\ntemp/\n', encoding='utf-8')
        (ledger / '.gitattributes').write_text('** -text\n', encoding='utf-8')

    def add(self, *items):
        batch = self.root / 'batch.json'
        batch.write_text(json.dumps(list(items), ensure_ascii=False), encoding='utf-8')
        code, out, err = run(self.root, 'add', '--from-file', str(batch))
        self.assertEqual(code, 0, err or out)

    def issue(self, uid, severity='P3', decision='autofix', module='demo'):
        return {'id': uid, 'title': uid, 'severity': severity, 'decision': decision,
                'module': module}


class TestList(PoolCase):

    def test_the_default_view_is_the_debt_the_pool_owes(self):
        self.add(self.issue('open-a'), self.issue('gone', 'P0'))
        code, out, err = run(self.root, 'resolve', 'gone')
        self.assertEqual(code, 0, err or out)
        code, out, err = run(self.root, 'list', '--brief')
        self.assertEqual(code, 0, err or out)
        rows = json.loads(out)
        self.assertEqual([r['id'] for r in rows], ['open-a'])

    def test_a_resolving_entry_still_counts_as_owed(self):
        self.add(self.issue('wip'))
        code, out, err = run(self.root, 'update', 'wip', '--status', 'resolving')
        self.assertEqual(code, 0, err or out)
        code, out, err = run(self.root, 'list', '--brief')
        self.assertEqual(code, 0, err or out)
        self.assertEqual([r['id'] for r in json.loads(out)], ['wip'])

    def test_all_is_the_whole_account(self):
        self.add(self.issue('open-a'), self.issue('gone', 'P0'), self.issue('nope', 'P1'))
        for uid in ('gone', 'nope'):
            run(self.root, 'resolve', uid)
        code, out, err = run(self.root, 'list', '--all', '--brief')
        self.assertEqual(code, 0, err or out)
        self.assertEqual(len(json.loads(out)), 3)

    def test_a_named_status_is_its_own_view(self):
        self.add(self.issue('open-a'), self.issue('gone', 'P0'))
        run(self.root, 'resolve', 'gone')
        code, out, err = run(self.root, 'list', '--status', 'resolved', '--brief')
        self.assertEqual(code, 0, err or out)
        self.assertEqual([r['id'] for r in json.loads(out)], ['gone'])


class TestByModule(PoolCase):

    def by_module(self):
        code, out, err = run(self.root, 'by_module')
        self.assertEqual(code, 0, err or out)
        return json.loads(out)

    def test_the_answer_is_counts_and_weights_heaviest_first(self):
        self.add(self.issue('a', 'P1', module='ui'),
                 self.issue('b', 'P3', module='ui'),
                 self.issue('c', 'P0', module='core'))
        report = self.by_module()
        self.assertEqual(report, {'ui': {'count': 2, 'weight': 5},
                                  'core': {'count': 1, 'weight': 8}})

    def test_weight_ignores_the_entries_on_the_users_desk(self):
        self.add(self.issue('mine', 'P2', module='ui'),
                 self.issue('theirs', 'P0', decision='external', module='core'))
        report = self.by_module()
        self.assertEqual(report, {'ui': {'count': 1, 'weight': 2},
                                  'core': {'count': 1, 'weight': 0}})

    def test_only_owed_entries_are_counted(self):
        self.add(self.issue('open-a', 'P1', module='ui'), self.issue('gone', 'P1', module='ui'))
        code, out, err = run(self.root, 'resolve', 'gone')
        self.assertEqual(code, 0, err or out)
        self.assertEqual(self.by_module(), {'ui': {'count': 1, 'weight': 4}})

    def test_an_empty_pool_answers_an_empty_map(self):
        self.assertEqual(self.by_module(), {})


if __name__ == '__main__':
    unittest.main(verbosity=2)
