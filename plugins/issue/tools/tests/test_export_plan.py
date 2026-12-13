"""`export_plan` reads one line's ids the way every other multi-id verb does: a repeat names one
record once, so `export_plan a a` lays the plan out once.

How to run:

    python -m unittest discover -s plugins/issue/tools/tests -t plugins/issue/tools
    python plugins/issue/tools/tests/test_export_plan.py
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


class TestExportPlanReadsARepeatedIdOnce(unittest.TestCase):
    """A temp fake project: the ledger looks init-ed, and the plan answers over a real pool."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='issue-export-plan-'))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        ledger = self.root / '.superworker'
        ledger.mkdir(parents=True, exist_ok=True)
        (ledger / '.gitignore').write_text('meta/\nworktrees/\ntemp/\n', encoding='utf-8')
        (ledger / '.gitattributes').write_text('** -text\n', encoding='utf-8')
        for uid in ('demo-a', 'demo-b'):
            code, out, err = self.cli('add', '--id', uid, '--title', uid, '--module', 'demo')
            self.assertEqual(0, code, err or out)

    def cli(self, *argv: str):
        proc = subprocess.run([sys.executable, '-X', 'utf8', str(TOOL), *argv], cwd=str(self.root),
                              capture_output=True, text=True, encoding='utf-8', errors='replace')
        return proc.returncode, proc.stdout, proc.stderr

    def test_a_repeated_id_lays_one_row_out(self):
        code, out, err = self.cli('export_plan', 'demo-a', 'demo-a', 'demo-b')
        self.assertEqual(0, code, err or out)
        self.assertEqual({'demo-a', 'demo-b'},
                         {line.split()[1] for line in out.splitlines()
                          if line.startswith('## ')}
                         , 'a repeat names one record, and the plan carries one row for it')
        self.assertIn('Total: 2 issue(s)', out)


if __name__ == '__main__':
    unittest.main(verbosity=2)
