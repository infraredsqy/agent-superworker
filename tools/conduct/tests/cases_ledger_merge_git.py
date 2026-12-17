"""`ledger-merge.py` against a REAL `git`: `git merge`, `git merge` that conflicts, and `git rebase`.

Split out of `cases_ledger_merge.py` because these cases start a git process per step and that made
ONE file cost more than the repo's per-file budget (7.0 s); here they are ~3 s, and the collection
point star-imports both modules, so the suite's parallel run is unchanged (the two files run side by
side with everything else).

    python conduct/tests/cases_ledger_merge_git.py      # this file alone
    python conduct/tests/test_conduct_pipeline.py           # with the rest of the suite

git's own contract is the subject: exit 0 means merged, non-zero means `<ours>` is left exactly as it
was and the path is marked unmerged. The driver command is spelled the way it goes into
`.git/config` -- `python` plus the tool's absolute path, forward slashes, double quotes, and `%P` --
so this also proves that spelling runs on Windows (git hands the command to its own shell).

Every case builds its own throwaway repository: a rebase and a merge leave the repository in states
that would leak into the next case, and a shared fixture would have to reset them by hand.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cases_ledger_merge import (EDGE_X, EDGE_Y, MERGE_PY, NODE1, NODE2, NODE3, cycle,  # noqa: E402
                                ideas, instruction, node, step, tool_bytes)
from harness import GIT, _decode, git, init_markers  # noqa: E402

__all__ = ['TestGitEndToEnd']

#: What the driver is wired to in `.gitattributes` -- the block the report hands over verbatim. One
#: `*.json` pattern for every record, the same line `init` writes: a plugin's record needs no edit
#: here.
GITATTRIBUTES = (
    '.superworker/**           -text\n'
    '.superworker/*.json        merge=superworker\n'
    '.superworker/signals/**    merge=superworker\n'
)


@unittest.skipUnless(GIT, 'git is not on PATH')
class TestGitEndToEnd(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='ledger-merge-git-')
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name)
        git(self.repo, 'init', '-b', 'main')
        # A bare merge makes a merge commit, which takes no `--no-gpg-sign`: the pin is what keeps
        # a machine that signs commits from stalling the merges below.
        git(self.repo, 'config', 'commit.gpgsign', 'false')
        git(self.repo, 'config', 'merge.superworker.driver',
            f'python "{MERGE_PY.as_posix()}" %O %A %B %P')
        (self.repo / '.gitattributes').write_text(GITATTRIBUTES, encoding='utf-8')
        # init's two marker files, plus `.superworker/.gitignore`: the write-back takes the project's lock,
        # the lock lives in `.superworker/meta/`, and that is exactly what this ignore keeps out -- so the
        # "the merge left no trace" assertions below still hold.
        init_markers(self.repo)

    def write(self, ledger: str, data, sort_keys=False):
        path = self.repo / ledger
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(tool_bytes(data, sort_keys=sort_keys))

    def commit(self, message, first=False):
        """One commit. Later ones are edits of tracked files, so `-a` saves an `add` start."""
        if first:
            git(self.repo, 'add', '-A')
            git(self.repo, 'commit', '-m', message, '--no-gpg-sign')
        else:
            git(self.repo, 'commit', '-a', '-m', message, '--no-gpg-sign')

    def test_the_attributes_point_every_ledger_at_this_driver(self):
        ledgers = ('.superworker/ideas.json', '.superworker/state.json', '.superworker/instructions.json',
                   '.superworker/signals/cyc/aaaa1111.json', '.superworker/sparks.json')
        out = git(self.repo, 'check-attr', 'merge', *ledgers).stdout
        for ledger in ledgers:
            with self.subTest(ledger=ledger):
                self.assertIn(f'{ledger}: merge: superworker', out)

    def test_a_real_merge_uses_the_driver_and_lands_clean(self):
        shared = step(NODE1, '2026-10-01T00:00:00Z', '2026-10-01T01:00:00Z')
        self.write('.superworker/ideas.json', ideas(aaaa=node('one')), sort_keys=True)
        self.write('.superworker/state.json', cycle([shared]))
        self.write('.superworker/instructions.json', instruction())
        self.commit('ledger base', first=True)

        git(self.repo, 'checkout', '-b', 'plugin')
        self.write('.superworker/ideas.json', ideas(aaaa=node('one'), bbbb=node('two')), sort_keys=True)
        self.write('.superworker/state.json',
                   cycle([shared, step(NODE2, '2026-10-01T01:00:00Z', '2026-10-01T02:00:00Z')]))
        self.write('.superworker/instructions.json', instruction(text='theirs text'))
        self.commit('plugin: a node and a step')

        git(self.repo, 'checkout', 'main')
        self.write('.superworker/ideas.json', ideas(aaaa=node('one'), cccc=node('three')), sort_keys=True)
        self.write('.superworker/state.json',
                   cycle([shared, step(NODE3, '2026-10-01T03:00:00Z', '2026-10-01T04:00:00Z')]))
        self.write('.superworker/instructions.json', instruction(note='ours note'))
        self.commit('main: another node and step')

        proc = git(self.repo, 'merge', 'plugin', '--no-edit', check=False)

        self.assertEqual(0, proc.returncode, f'{proc.stdout}\n{proc.stderr}')
        self.assertNotIn('CONFLICT', proc.stdout + proc.stderr)
        self.assertEqual('', git(self.repo, 'status', '--porcelain').stdout.strip())

        merged_ideas = _decode(self.repo / '.superworker/ideas.json')
        self.assertEqual({NODE1, NODE2, NODE3}, set(merged_ideas['nodes']))
        merged_state = _decode(self.repo / '.superworker/state.json')
        self.assertEqual([NODE1, NODE2, NODE3],
                         [s['node'] for s in merged_state['cycles'][0]['path']])
        merged_ins = _decode(self.repo / '.superworker/instructions.json')['instructions'][0]
        self.assertEqual('theirs text', merged_ins['text'])
        self.assertEqual('ours note', merged_ins['note'])
        # and the driver's own bytes survived git: CRLF, and no trailing newline
        self.assertFalse((self.repo / '.superworker/ideas.json').read_bytes().endswith(b'\n'))

    def test_a_real_conflict_keeps_ours_and_stops(self):
        self.write('.superworker/ideas.json', ideas(aaaa=node('one', deps=[EDGE_X])), sort_keys=True)
        self.write('.superworker/state.json', cycle([]))
        self.commit('ledger base', first=True)

        git(self.repo, 'checkout', '-b', 'plugin')
        self.write('.superworker/ideas.json', ideas(aaaa=node('one', deps=[EDGE_X, EDGE_Y])), sort_keys=True)
        self.commit('plugin: adds an edge')

        git(self.repo, 'checkout', 'main')
        self.write('.superworker/ideas.json', ideas(aaaa=node('one', deps=[])), sort_keys=True)
        self.commit('main: drops the edge')
        ours_bytes = (self.repo / '.superworker/ideas.json').read_bytes()

        proc = git(self.repo, 'merge', 'plugin', '--no-edit', check=False)

        self.assertNotEqual(0, proc.returncode, 'a real conflict must stop the merge')
        self.assertIn('dependencies', proc.stdout + proc.stderr)
        status = git(self.repo, 'status', '--porcelain').stdout
        self.assertTrue(status.startswith('UU .superworker/ideas.json'), status)
        self.assertEqual(ours_bytes, (self.repo / '.superworker/ideas.json').read_bytes(),
                         'git must leave <ours> exactly as it was')

    def test_a_rebase_runs_the_driver_too(self):
        """`git pull --rebase` is how sw-conduct prepares and closes a node, so the driver has to
        fire on a rebase as well. A rebase replays each commit with a three-way merge against the new
        base, which is the same call the merge case makes -- this pins that it really is."""
        self.write('.superworker/ideas.json', ideas(aaaa=node('one')), sort_keys=True)
        self.write('.superworker/state.json', cycle([]))
        self.commit('ledger base', first=True)

        git(self.repo, 'checkout', '-b', 'plugin')
        self.write('.superworker/ideas.json', ideas(aaaa=node('one'), cccc=node('three')), sort_keys=True)
        self.commit('plugin: adds a node')

        git(self.repo, 'checkout', 'main')
        self.write('.superworker/ideas.json', ideas(aaaa=node('one', status='completed')), sort_keys=True)
        self.commit('main: marks the first node completed')

        proc = git(self.repo, 'rebase', 'plugin', check=False)

        self.assertEqual(0, proc.returncode, f'{proc.stdout}\n{proc.stderr}')
        self.assertNotIn('CONFLICT', proc.stdout + proc.stderr)
        self.assertEqual('', git(self.repo, 'status', '--porcelain').stdout.strip())
        self.assertFalse((self.repo / '.git' / 'rebase-merge').exists(), 'the rebase is still open')
        merged = _decode(self.repo / '.superworker/ideas.json')
        self.assertEqual({NODE1, NODE3}, set(merged['nodes']))           # plugin's node survived
        self.assertEqual('completed', merged['nodes'][NODE1]['status'])   # main's edit survived

    def test_a_plugin_record_merges_by_entry_through_real_git(self):
        """A record a plugin owns -- which the driver names by its shape, never by a name it carries
        -- merges through a real `git merge`: an entry one branch parked comes back, an entry both
        branches touched field by field, and the merged bytes land through the shared writer."""
        shared = {'id': 'on-both', 'title': 'the shared one', 'status': 'open',
                  'promoted_to': None, 'created_at': '2026-01-02T00:00:00Z'}
        self.write('.superworker/sparks.json', {'version': 1, 'sparks': {shared['id']: dict(shared)}},
                   sort_keys=True)
        self.commit('ledger base', first=True)

        git(self.repo, 'checkout', '-b', 'plugin')
        parked = {'id': 'kept-on-theirs', 'title': 'parked over there', 'status': 'open',
                  'promoted_to': None, 'created_at': '2026-01-03T00:00:00Z'}
        promoted = {**shared, 'status': 'promoted', 'promoted_to': '0180-node-on-plugin'}
        self.write('.superworker/sparks.json',
                   {'version': 1, 'sparks': {shared['id']: promoted, parked['id']: parked}},
                   sort_keys=True)
        self.commit('plugin: parks a spark, promotes another')

        proc = git(self.repo, 'merge', 'plugin', '--no-edit', check=False)

        self.assertEqual(0, proc.returncode, f'{proc.stdout}\n{proc.stderr}')
        self.assertNotIn('CONFLICT', proc.stdout + proc.stderr)
        merged = _decode(self.repo / '.superworker/sparks.json')['sparks']
        self.assertEqual({shared['id'], parked['id']}, set(merged))
        self.assertEqual('0180-node-on-plugin', merged[shared['id']]['promoted_to'])
        self.assertFalse((self.repo / '.superworker/sparks.json').read_bytes().endswith(b'\n'))

    def test_a_rebase_conflict_tells_the_user_how_to_get_out(self):
        """The escape hatch, pinned as documentation: `--continue` after fixing, `--abort` to back out.
        The driver's own line is in the same output -- git prints a merge driver's stderr."""
        self.write('.superworker/ideas.json', ideas(aaaa=node('one', deps=[EDGE_X])), sort_keys=True)
        self.commit('ledger base', first=True)

        git(self.repo, 'checkout', '-b', 'plugin')
        self.write('.superworker/ideas.json', ideas(aaaa=node('one', deps=[EDGE_X, EDGE_Y])), sort_keys=True)
        self.commit('plugin: adds an edge')

        git(self.repo, 'checkout', 'main')
        self.write('.superworker/ideas.json', ideas(aaaa=node('one', deps=[])), sort_keys=True)
        self.commit('main: drops the edge')

        proc = git(self.repo, 'rebase', 'plugin', check=False)

        self.assertNotEqual(0, proc.returncode)
        for hint in ('git rebase --continue', 'git rebase --abort', 'sw conflict'):
            self.assertIn(hint, proc.stdout + proc.stderr, proc.stdout + proc.stderr)
        self.assertTrue((self.repo / '.git' / 'rebase-merge').exists()
                        or (self.repo / '.git' / 'rebase-apply').exists(),
                        'git should be mid-rebase, waiting for the user')


if __name__ == '__main__':
    unittest.main(verbosity=2)
