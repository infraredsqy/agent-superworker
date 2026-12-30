"""fork-worktree and the backstop gate at its close-out: the two ends of a parallel fork, each
carrying a real-git proof.

  * fork allows a dirty main tree (forking off committed `HEAD` without touching user WIP), while
    refusing an in-progress git operation, an unmerged index, detached `HEAD`, or a taken short id
    (worktree directory, registered worktree, or `sw/<short id>` branch still around); a successful
    fork lands node / branch / head / at in `.superworker/meta/FORK-<short id>.json`.
  * the close-out opens: for a node with a FORK record on disk, an unclean worktree or branch is
    refused loudly and nothing is written; only once both are clean does it pass, and the same
    beat drops the record. A node with no record is not even asked about git -- a non-parallel
    close-out touches not one byte more, and that is the regression floor.

Why a file of its own: every case is one `git init` in setUp plus several real CLI runs (fork and
close are each a whole python plus its git subprocess), and pushing them into cases_parallel.py
would take that file over its 5 s per-file budget. The collection point star-imports this one, so
the suite's parallel run is unchanged (see the header of test_conduct_pipeline.py).

    python conduct/tests/cases_fork.py          # this file alone
    python conduct/tests/test_conduct_pipeline.py   # with the rest of the suite
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cases_base import NODE  # noqa: E402
from harness import GIT, STATE_MANAGE, git, init_markers, run_argv  # noqa: E402

__all__ = ['TestForkWorktree']


@unittest.skipUnless(GIT, 'git is not on PATH')
class TestForkWorktree(unittest.TestCase):
    """fork-worktree, and the FORK backstop gate of `settle`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='conduct-fork-')
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / 'main'
        self.repo.mkdir(parents=True)
        self.short = NODE[:8]
        self.record = self.repo / '.superworker' / 'meta' / f'FORK-{self.short}.json'
        self.wt = self.repo / '.superworker' / 'worktrees' / self.short
        git(self.repo, 'init', '-b', 'main')
        git(self.repo, 'config', 'commit.gpgsign', 'false')
        # init's two marker files: without them, every command that writes refuses.
        sw = init_markers(self.repo)
        (sw / 'signals' / 'cyc').mkdir(parents=True)
        (sw / 'state.json').write_text(json.dumps(
            {'cycles': [{'id': 'cyc', 'title': 't', 'tags': ['coding'],
                         'holding': [{'id': NODE, 'since': '2026-10-01T00:00:00Z'}],
                         'path': []}]}, indent=2), encoding='utf-8')
        (sw / 'ideas.json').write_text(json.dumps(
            {'nodes': {NODE: {'title': 'node', 'status': 'shelved', 'mode': 'auto',
                              'dependencies': []}}}, indent=2), encoding='utf-8')
        (sw / 'signals' / 'cyc' / f'{NODE}.json').write_text(json.dumps(
            {'cycle': 'cyc', 'node': NODE, 'status': 'completed', 'summary': 'done',
             'outputs': {}, 'timestamp': '2026-10-01T00:00:00Z'}, indent=2), encoding='utf-8')
        # This repository is the "committed kind": `.superworker/` goes into it too, and only
        # `.superworker/.gitignore` keeps meta/ out.
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-m', 'seed', '--no-gpg-sign')
        self.head = git(self.repo, 'rev-parse', 'HEAD').stdout.strip()

    def _state_manage(self, *args):
        return run_argv([STATE_MANAGE, *args], cwd=self.repo, check=False)

    def _cycle(self):
        return json.loads((self.repo / '.superworker' / 'state.json').read_text(encoding='utf-8'))['cycles'][0]

    def test_a_dirty_main_tree_forks_without_touching_wip(self):
        """Unrelated tracked, staged, and untracked WIP in the main tree must not block forking
        from committed `HEAD`, and must stay completely untouched afterwards."""
        tracked = self.repo / 'art-wip.txt'
        staged = self.repo / 'staged-wip.txt'
        untracked = self.repo / 'local-notes.txt'
        tracked.write_text('v1\n', encoding='utf-8')
        staged.write_text('s1\n', encoding='utf-8')
        git(self.repo, 'add', 'art-wip.txt', 'staged-wip.txt')
        git(self.repo, 'commit', '-m', 'add wip files', '--no-gpg-sign')
        head = git(self.repo, 'rev-parse', 'HEAD').stdout.strip()

        tracked.write_text('artist unsaved edits\n', encoding='utf-8')
        staged.write_text('staged by another session\n', encoding='utf-8')
        git(self.repo, 'add', 'staged-wip.txt')
        untracked.write_text('untracked draft\n', encoding='utf-8')

        proc = self._state_manage('fork-worktree', NODE)

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.wt.is_dir())
        rec = json.loads(self.record.read_text(encoding='utf-8'))
        self.assertEqual(head, rec['head'])
        self.assertEqual('main', rec['branch'])
        # Main tree WIP stays intact; worktree starts clean at committed HEAD.
        self.assertEqual('artist unsaved edits\n', tracked.read_text(encoding='utf-8'))
        self.assertEqual('staged by another session\n', staged.read_text(encoding='utf-8'))
        self.assertEqual('staged-wip.txt', git(self.repo, 'diff', '--cached', '--name-only').stdout.strip())
        self.assertEqual('untracked draft\n', untracked.read_text(encoding='utf-8'))
        self.assertEqual('v1\n', (self.wt / 'art-wip.txt').read_text(encoding='utf-8'))

    def test_in_progress_git_op_unmerged_index_and_detached_head_refuse_fork(self):
        """An in-progress git operation, unmerged index, or detached HEAD must refuse forking
        loudly and leave no worktree or FORK record behind."""
        gitdir = Path(git(self.repo, 'rev-parse', '--git-dir').stdout.strip())
        if not gitdir.is_absolute():
            gitdir = self.repo / gitdir

        # 1. In-progress git operation marker (e.g. REBASE_HEAD).
        marker = gitdir / 'REBASE_HEAD'
        marker.write_text(self.head + '\n', encoding='utf-8')
        proc = self._state_manage('fork-worktree', NODE)
        marker.unlink()
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('REBASE_HEAD', proc.stderr)
        self.assertFalse(self.wt.exists())
        self.assertFalse(self.record.exists())

        # 2. Detached HEAD (no named exit branch).
        git(self.repo, 'checkout', '--detach', 'HEAD')
        proc = self._state_manage('fork-worktree', NODE)
        git(self.repo, 'checkout', 'main')
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('detached HEAD', proc.stderr)
        self.assertFalse(self.wt.exists())
        self.assertFalse(self.record.exists())

        # 3. Unmerged index entry (real merge conflict, with MERGE_HEAD removed to isolate ls-files -u).
        conflict_file = self.repo / 'shared.txt'
        conflict_file.write_text('base\n', encoding='utf-8')
        git(self.repo, 'add', 'shared.txt')
        git(self.repo, 'commit', '-m', 'base', '--no-gpg-sign')
        git(self.repo, 'checkout', '-b', 'side')
        conflict_file.write_text('side\n', encoding='utf-8')
        git(self.repo, 'commit', '-am', 'side', '--no-gpg-sign')
        git(self.repo, 'checkout', 'main')
        conflict_file.write_text('main\n', encoding='utf-8')
        git(self.repo, 'commit', '-am', 'main', '--no-gpg-sign')
        git(self.repo, 'merge', 'side', check=False)
        (gitdir / 'MERGE_HEAD').unlink(missing_ok=True)
        proc = self._state_manage('fork-worktree', NODE)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('unmerged index', proc.stderr)
        self.assertFalse(self.wt.exists())
        self.assertFalse(self.record.exists())

    def test_a_clean_main_tree_forks_and_the_uncleaned_close_refuses(self):
        proc = self._state_manage('fork-worktree', NODE)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.wt.is_dir())
        self.assertIn(f'sw/{self.short}', git(self.repo, 'branch', '--list', f'sw/{self.short}').stdout)
        rec = json.loads(self.record.read_text(encoding='utf-8'))
        self.assertEqual(NODE, rec['node'])
        self.assertEqual('main', rec['branch'], 'the record must carry the branch forked from')
        self.assertEqual(self.head, rec['head'])
        self.assertIn('at', rec)

        proc = self._state_manage('settle', NODE)

        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('the merge-back is unfinished', proc.stderr,
                      'the refusal must name the unfinished merge-back')
        self.assertIn(f'sw/{self.short}', proc.stderr, 'the refusal must name what is still there')
        self.assertEqual([NODE], [h['id'] for h in self._cycle()['holding']],
                         'the refusal must not have settled anything')
        self.assertTrue(self.record.exists(), 'the gate refused: the record must stay')

    def test_a_taken_short_id_refuses_the_second_fork(self):
        self.assertEqual(0, self._state_manage('fork-worktree', NODE).returncode)
        proc = self._state_manage('fork-worktree', NODE)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('already exists', proc.stderr)

        # Only the worktree is dropped, the branch stays: the second occupying face must name it too.
        git(self.repo, 'worktree', 'remove', f'.superworker/worktrees/{self.short}')
        proc = self._state_manage('fork-worktree', NODE)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn(f'sw/{self.short}', proc.stderr)

    def test_a_close_after_the_cleanup_passes_and_drops_the_record(self):
        self.assertEqual(0, self._state_manage('fork-worktree', NODE).returncode)
        git(self.repo, 'worktree', 'remove', f'.superworker/worktrees/{self.short}')
        git(self.repo, 'branch', '-D', f'sw/{self.short}')

        proc = self._state_manage('settle', NODE)

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(self.record.exists(), 'the gate passed: the FORK record must be dropped')
        cycle = self._cycle()
        self.assertEqual(cycle['holding'], [])
        self.assertEqual([NODE], [s['node'] for s in cycle['path']], 'the node must be settled')

    def test_a_close_without_a_fork_record_is_untouched_by_the_gate(self):
        proc = self._state_manage('settle', NODE)

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual([NODE], [s['node'] for s in self._cycle()['path']])
        self.assertFalse(self.record.exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
