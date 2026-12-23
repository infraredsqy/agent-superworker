"""The file-split plugin's patrol: the veto memory, the two regrow doors, and the git facts.

Every case runs in a temp **git repository** (real `git`, real files, no sessions): the changed-file
facts this plugin reads live in the working tree, so the scene is a repo with uncommitted,
untracked and committed work in it, driven through the same `capture` contract the pipeline hands a
plugin (`stdout back, a loud failure on a non-zero exit`).

How to run (either works):

    python -m unittest discover -s plugins/file-split/tools/tests -t plugins/file-split/tools
    python plugins/file-split/tools/tests/test_veto_memory.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMPL = HERE.parents[1] / 'impl.py'

_SPEC = importlib.util.spec_from_file_location('pf_file_split_impl_under_test', IMPL)
file_split = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(file_split)

#: The dedupe identity this plugin hangs on a node, and the line-count line the cases use.
IDENTITY = 'sw-split'
THRESHOLD = 30          # small enough to build by hand; the number itself is not what is under test
TARGET = 'src/big.py'


class Ctx:
    """A close context, hand-built, over a real temp repo: the knob values passed in, `capture`
    running real child processes with the pipeline's own contract, and the record-tree doors
    reading the layouts the engine owns (the settings file tolerantly, the record directory, and
    the node's own worktree named by the engine's short id)."""

    def __init__(self, root: Path, cycle: dict | None = None, node_id: str | None = None,
                 sig: dict | None = None, nodes: dict | None = None, knobs: dict | None = None,
                 preview: bool = False):
        self.project = root
        self.cycle = cycle or {}
        self.node_id = node_id
        self.sig = sig or {}
        self.dag = {'nodes': nodes or {}}
        self.target = None
        self.preview = preview
        self._knobs = dict(knobs or {})

    def knob(self, name):
        return self._knobs.get(name)

    def project_settings(self):
        path = self.project / '.superworker' / 'config.json'
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def record_dir(self) -> Path:
        return self.project / '.superworker'

    def worktree_dir(self, node_id):
        if isinstance(node_id, str) and len(node_id) >= 8:
            return str(self.project / '.superworker' / 'worktrees' / node_id[:8])
        return None

    def nodes_inserted_by(self, identity: str) -> list:
        return sorted(uid for uid, node in self.dag['nodes'].items()
                      if node.get('inserted_by') == identity and node.get('status') == 'todo')

    def capture(self, argv) -> str:
        proc = subprocess.run([str(arg) for arg in argv], cwd=str(self.project),
                              capture_output=True, text=True, encoding='utf-8',
                              errors='replace', timeout=30)
        if proc.returncode != 0:
            raise RuntimeError(f'command failed: {" ".join(str(a) for a in argv)}\n{proc.stderr}')
        return proc.stdout

    def spec_path(self, node_id: str) -> str:
        return str(self.project / '.superworker' / 'nodes' / node_id / 'spec.md')


class RepoCase(unittest.TestCase):
    """A temp git repository with a base commit, and the helpers the scenes share."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='file-split-case-'))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.git('init', '-q')
        self.git('config', 'user.email', 'case@example.com')
        self.git('config', 'user.name', 'case')
        self.git('config', 'commit.gpgsign', 'false')
        (self.root / 'src').mkdir(parents=True, exist_ok=True)
        self.write(TARGET, 'base = 1\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'base')

    def git(self, *args: str) -> str:
        proc = subprocess.run(['git', '-c', 'core.quotepath=false', *args], cwd=str(self.root),
                              capture_output=True, text=True, encoding='utf-8', errors='replace')
        if proc.returncode != 0:
            raise AssertionError(f'git {" ".join(args)} failed: {proc.stderr}')
        return proc.stdout

    def write(self, rel: str, text: str) -> Path:
        path = self.root.joinpath(*rel.split('/'))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8', newline='')
        return path

    def lines(self, rel: str, count: int, lead: str = 'x = {}\n') -> Path:
        return self.write(rel, ''.join(lead.format(i) for i in range(count)))

    def veto(self) -> dict:
        path = self.root / '.superworker' / 'file-split' / 'veto.json'
        if not path.is_file():
            return {}
        return json.loads(path.read_text(encoding='utf-8'))

    def patrol(self, *, node_id='work', preview=False, knobs=None) -> Ctx:
        """The ordinary close: ordinary work just closed on a code line. The regrow doors (and the
        other fine values) are deliberately knobs of no chain: they are set in this project's
        `.superworker/config.json`, so the cases write that file. `knobs` replaces the knob values
        handed in -- an unreadable line is how a chain without a readable threshold is played."""
        nodes = {node_id: {'status': 'completed', 'title': 'the work'}}
        return Ctx(self.root, cycle={'id': 'c1', 'kind': 'code', 'nodes': [node_id]},
                   node_id=node_id, nodes=nodes,
                   knobs={'split_line_threshold': THRESHOLD, **(knobs or {})}, preview=preview)

    def fine(self, **values) -> None:
        """State the fine-grained values the way the only reader takes them: the project's config."""
        current = {}
        path = self.root / '.superworker' / 'config.json'
        if path.is_file():
            current = json.loads(path.read_text(encoding='utf-8'))
        current.update(values)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(current, ensure_ascii=False), encoding='utf-8')

    def own_close(self, *, verdict: str | None = 'completed', spec_text: str | None = None,
                  knobs=None, preview=False) -> Ctx:
        """The close of one of this plugin's own split nodes: the spec names the target, the ticket
        carries the verdict."""
        self.write_spec(spec_text if spec_text is not None else f'# Split\n\n- target: {TARGET}\n')
        sig = {} if verdict is None else {'status': verdict}
        return Ctx(self.root, node_id='split-1',
                   nodes={'split-1': {'status': 'completed', 'inserted_by': IDENTITY}},
                   sig=sig, knobs={'split_line_threshold': THRESHOLD, **(knobs or {})},
                   preview=preview)

    def write_spec(self, text: str) -> None:
        path = self.root / '.superworker' / 'nodes' / 'split-1' / 'spec.md'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')


class TestTheVetoMemory(RepoCase):

    def test_the_veto_exit_quiets_a_file_until_a_regrow_door_opens(self):
        """A cohesive verdict closes delivered, the close writes the snapshot, the file stops
        crossing -- and either regrow door (enough new lines, enough of a rise) opens it again. The
        doors read the SNAPSHOT: growth short of a door leaves the file quiet and the snapshot
        untouched."""
        self.lines(TARGET, THRESHOLD + 5)
        made = file_split.offer(self.patrol())
        self.assertTrue(made, 'a changed file at the line got no split node')
        self.assertEqual(f'Split: {TARGET} ({THRESHOLD + 5} lines)', made['title'])
        self.assertEqual(IDENTITY, made['identity'])

        # the veto exit: the node closes delivered, the file stayed whole
        self.assertIsNone(file_split.offer(self.own_close()))
        memory = self.veto()['vetoed']
        self.assertEqual({TARGET}, set(memory), f'the snapshot did not land: {memory}')
        self.assertEqual(THRESHOLD + 5, memory[TARGET]['lines'])
        self.assertEqual('split-1', memory[TARGET]['node'])

        # quiet: the same crossing again names nothing, and a quiet crossing rewrites nothing
        self.assertIsNone(file_split.offer(self.patrol()), 'a vetoed file crossed again')
        self.lines(TARGET, THRESHOLD + 6)
        self.assertIsNone(file_split.offer(self.patrol()),
                          'one line of growth reopened a vetoed file')
        self.assertEqual(THRESHOLD + 5, self.veto()['vetoed'][TARGET]['lines'],
                         'a quiet crossing rewrote the snapshot')
        self.lines(TARGET, THRESHOLD + 5)

        # door one: enough NEW LINES over the snapshot (the factory door is 300; the config opens a
        # narrow one). The offer itself touches no memory, so the snapshot is still the vetoed count.
        self.fine(split_regrow_lines=2)
        self.lines(TARGET, THRESHOLD + 8)
        self.assertTrue(file_split.offer(self.patrol()), 'the new-lines door did not reopen the file')

        # door two: enough of a RISE against the same snapshot (grown 2 is under the lines door, the
        # factory rise 30% would hold the file, a narrow one lets it through)
        self.assertIsNone(file_split.offer(self.own_close()), 'the second veto did not land')
        self.assertEqual(THRESHOLD + 8, self.veto()['vetoed'][TARGET]['lines'])
        self.lines(TARGET, THRESHOLD + 10)
        self.fine(split_regrow_lines=300, split_regrow_ratio=0.05)
        self.assertTrue(file_split.offer(self.patrol()), 'the rise door did not reopen the file')


class TestTheTwoExits(RepoCase):

    def test_what_each_exit_and_each_ticket_does_to_the_memory(self):
        """The split exit consumes its entry; a failed attempt writes the snapshot; `stopped`, a
        ticket with no verdict, and a rehearsal touch nothing."""
        self.lines(TARGET, THRESHOLD + 5)
        self.assertIsNone(file_split.offer(self.own_close()))
        self.assertEqual({TARGET}, set(self.veto()['vetoed']))

        # the split exit: the target came back under the line, the entry is used up
        self.lines(TARGET, 3)
        self.assertIsNone(file_split.offer(self.own_close()))
        self.assertEqual({}, self.veto()['vetoed'], 'the used-up entry stayed in the memory')

        # a failed attempt: the file stayed whole, and its close still quiets it
        self.lines(TARGET, THRESHOLD + 5)
        self.assertIsNone(file_split.offer(self.own_close(verdict='failed')))
        self.assertEqual({TARGET}, set(self.veto()['vetoed']),
                         'a failed attempt did not quiet its file')

        # an interrupted evaluation and a verdict-less ticket leave the memory alone
        (self.root / '.superworker' / 'file-split' / 'veto.json').unlink()
        self.assertIsNone(file_split.offer(self.own_close(verdict='stopped')))
        self.assertIsNone(file_split.offer(self.own_close(verdict=None)))
        self.assertEqual({}, self.veto(), 'a ticket with no verdict wrote a snapshot')

        # the memory's bytes belong to the real timing: a rehearsal tends nothing
        self.assertIsNone(file_split.offer(self.own_close(preview=True)))
        self.assertEqual({}, self.veto(), 'a rehearsal wrote the veto memory')


class TestThePatrolFacts(RepoCase):

    def test_an_unreadable_line_stays_silent(self):
        """The knob chain stating no readable line (a word where a count belongs) is the no-line
        answer: the patrol inserts nothing and the veto exit tends no memory -- the declaration's
        own `default` is the chain's last layer, and this folder spells no line of its own."""
        self.lines(TARGET, THRESHOLD + 5)
        quiet = self.patrol(knobs={'split_line_threshold': 'plenty'})
        self.assertIsNone(file_split.offer(quiet), 'a word on the chain judged as a line')

        # the veto exit under the same silence: neither a snapshot nor a consume lands
        self.assertIsNone(file_split.offer(self.own_close(
            knobs={'split_line_threshold': 'plenty'})))
        self.assertEqual({}, self.veto(), 'a close without a readable line tended the memory')

    def test_the_patrol_measures_the_nodes_own_tree(self):
        """The changed-file facts come from the node's own worktree when one stands: its tree's
        files cross, the root's do not -- a repository's main tree carries whichever node landed
        there, so this close reads the one tree that is its own. The worktree is a stand-in of the
        right shape (`.superworker/worktrees/<short id>` with a checkout of its own); no worktree
        session is ever opened."""
        node_id = 'worknode01'
        fake = self.root / '.superworker' / 'worktrees' / node_id[:8]
        fake.mkdir(parents=True)
        self.git('-C', str(fake), 'init', '-q')
        self.git('-C', str(fake), 'config', 'user.email', 'case@example.com')
        self.git('-C', str(fake), 'config', 'user.name', 'case')

        # the root carries a heavy untracked file too: the worktree case never asks the root
        self.lines('src/root-only.py', THRESHOLD + 90)
        (fake / 'src').mkdir(parents=True, exist_ok=True)
        (fake / 'src' / 'own.py').write_text(
            ''.join('y = {}\n'.format(i) for i in range(THRESHOLD + 9)), encoding='utf-8',
            newline='')

        ctx = Ctx(self.root, cycle={'id': 'c1', 'kind': 'code', 'nodes': [node_id]},
                  node_id=node_id, nodes={node_id: {'status': 'completed', 'title': 'the work'}},
                  knobs={'split_line_threshold': THRESHOLD})
        made = file_split.offer(ctx)
        self.assertTrue(made, 'the node\'s own tree carried a crossing')
        self.assertIn('src/own.py', made['title'], 'the patrol read a tree other than the node\'s')
        self.assertNotIn('root-only', made['title'], 'the root\'s file crossed in the node\'s name')

    def test_what_the_patrol_reads_and_what_it_skips(self):
        """The facts, end to end: outside a repository nothing is inserted; in one, binary files,
        build directories and pure-data suffixes are out, the survivors at the line cross heaviest
        first (one close names one file), the exclusion lists come from this project's config with
        typos reading as their defaults, and a worker that committed before the close still counts."""
        # no repository, no facts, no insertion -- the close is the close it always was
        shutil.rmtree(self.root / '.git', ignore_errors=True)
        self.lines(TARGET, THRESHOLD + 5)
        self.assertIsNone(file_split.offer(self.patrol()))

        self.git('init', '-q')
        self.git('config', 'user.email', 'case@example.com')
        self.git('config', 'user.name', 'case')
        self.git('config', 'commit.gpgsign', 'false')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'base')

        self.lines('src/light.py', THRESHOLD + 1)
        self.lines('src/heavy.py', THRESHOLD + 40)
        self.lines('build/generated.py', THRESHOLD + 90)          # an excluded directory
        self.write('src/data.json', '{"k": "%s"}' % ('v' * 500))  # a pure-data suffix
        self.write('src/blob.bin', b'\x00binary\n'.decode('latin-1'))  # a NUL in the head

        made = file_split.offer(self.patrol())
        self.assertTrue(made)
        self.assertIn('src/heavy.py', made['title'], 'the heaviest candidate did not win')
        self.assertIn('(line', made['why'])

        # the exclusion lists come from this project's config file, typos read as their defaults
        self.fine(split_exclude_ext='.py')
        self.assertIsNone(file_split.offer(self.patrol()), 'the configured exclusion did not hold')

        # a config whose only extra keys are a typo and the retired per-close cap: the typo is not
        # read, the retired cap is not a key any more, and the close goes on
        self.write('.superworker/config.json',
                   json.dumps({'split_regrow_lines_typo': 5, 'split_max_per_close': 3},
                              ensure_ascii=False))
        made = file_split.offer(self.patrol())
        self.assertTrue(made, 'a typo in the config stopped the close')
        settings = json.loads((self.root / '.superworker' / 'config.json').read_text(
            encoding='utf-8'))
        fine = file_split.fine_values(settings)
        self.assertEqual(300, fine['regrow_lines'], 'a typo key was read as a value')
        self.assertNotIn('max_per_close', fine, 'the retired per-close cap came back')

    def test_the_pick_returns_the_whole_table_and_no_cap_knob_widens_or_tightens_it(self):
        """The candidates one close offers are the whole crossing table, heaviest first: the offer
        is its head, and no per-close cell in the config widens or tightens the pick -- the retired
        cap reads as any unknown key, nothing of it."""
        fine = file_split.fine_values({'split_max_per_close': 9})
        self.assertNotIn('max_per_close', fine)
        rows = file_split.pick_candidates(
            ['a/big.py', 'b/bigger.py', 'docs/never.md', 'b/unreadable.py'],
            {'threshold': 10, 'fine': fine, 'memory': {},
             'count_of': lambda file: {'a/big.py': 50, 'b/bigger.py': 90,
                                       'docs/never.md': 500, 'b/unreadable.py': None}[file]})
        self.assertEqual(['b/bigger.py', 'a/big.py'], [row['file'] for row in rows],
                         'the pick is not the whole crossing table, heaviest first')

    def test_committed_work_is_invisible_to_no_one(self):
        """A worker that committed before the close still counts: in the root, the commits since the
        claim moment are this node's work. The claim predates the commit by a real gap -- a real
        claim is minutes old by the time the close runs, and the commit date is pushed past it
        here so the answer cannot rest on two commits sharing one wall-clock second."""
        claim = self.git('log', '-1', '--format=%cI', 'HEAD').strip()
        later = (datetime.fromisoformat(claim) + timedelta(seconds=60)).isoformat()
        self.lines(TARGET, THRESHOLD + 5)
        self.git('add', '-A')
        env = dict(os.environ, GIT_COMMITTER_DATE=later, GIT_AUTHOR_DATE=later)
        subprocess.run(['git', 'commit', '-q', '-m', 'the work'], cwd=str(self.root), env=env,
                       capture_output=True, text=True, encoding='utf-8', check=True)
        ctx = self.patrol()
        ctx.cycle['path'] = [{'node': ctx.node_id, 'started_at': claim,
                              'ended_at': claim, 'result': 'completed'}]
        made = file_split.offer(ctx)
        self.assertTrue(made, 'committed work hid from the patrol')


if __name__ == '__main__':
    unittest.main(verbosity=2)
