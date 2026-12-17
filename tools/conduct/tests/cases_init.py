"""`init`: the one setup act, and the door it closes.

What is worth a case here, and why each of them fails silently otherwise:

  * the ignore line really takes the directory out of the project's repository -- through the
    CLONE's own `info/exclude`, so no teammate sees a line about a directory they do not have
  * re-running never stacks a second block
  * `--own-repo` really gives `.superworker/` a repository of its own
  * a `.superworker/` the project's git tracks is refused outright, BEFORE anything is written --
    taking records back out of history is a person's decision, and no flag makes it for them
  * `init` writes the ledger's usage note, and re-running it is idempotent
  * a `.superworker/` without the two marker files is refused by every mutating command, and refused
    BEFORE anything is created -- the lock's own `mkdir` is what would otherwise leave an unignored
    ledger in the tree for the next `git add -A` to sweep up
  * the markers `init` writes on disk are the ones the gate reads off the contract -- the two sides
    agreeing today is a coincidence until one of them moves
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from harness import GIT, STATE_MANAGE, git, run_argv, shared_loader  # noqa: E402

__all__ = ['TestInit']

#: The one line `--local` plants in the clone's own ignore file: the record directory, anchored at
#: the repository root, and nothing else -- no comment of this tool's, and no other project's line
#: touched.
LINE = '/.superworker/'


def run_init(root: Path, *args):
    return run_argv([STATE_MANAGE, 'init', '--project', str(root), *args], check=False)


def ledger_contract():
    """`tools/shared/ledger.py` is the one source: the gate's markers and its verdict are both read
    from it, not one literal copied."""
    return shared_loader().load_shared('ledger')


def run_state(root: Path, *args):
    return run_argv([STATE_MANAGE, *args], cwd=root, check=False)


@unittest.skipUnless(GIT, 'git is not on PATH')
class TestInit(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='conduct-init-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'proj'
        self.root.mkdir(parents=True)
        git(self.root, 'init', '-b', 'main')
        git(self.root, 'config', 'commit.gpgsign', 'false')

    def excluded(self) -> bool:
        return git(self.root, 'check-ignore', '-q', '.superworker', check=False).returncode == 0

    def exclude_path(self) -> Path:
        common = git(self.root, 'rev-parse', '--git-common-dir').stdout.strip()
        return (self.root / common).resolve() / 'info' / 'exclude'

    def test_local_is_the_default_and_keeps_the_directory_out_of_the_repo(self):
        proc = run_init(self.root)
        self.assertEqual(0, proc.returncode, proc.stderr)

        ledger = self.root / '.superworker'
        self.assertTrue((ledger / '.gitignore').is_file())
        self.assertTrue((ledger / '.gitattributes').is_file())
        self.assertTrue((ledger / '.git').is_dir(), 'local mode gives the ledger its own history')
        self.assertTrue(self.excluded(), 'the clone must ignore it')
        self.assertIn(LINE, self.exclude_path().read_text(encoding='utf-8'))
        self.assertEqual('', git(self.root, 'status', '--porcelain').stdout,
                         'an ignored `.superworker/` must leave the project repository status clean')

    def test_a_tracked_record_directory_is_refused_before_a_byte_lands(self):
        """The one refusal `init` has: a `.superworker/` the project's git tracks is a state no
        flag undoes -- taking records back out of history is a person's decision. The refusal says
        whose the repair is, and nothing on disk or in the index moves."""
        ledger = self.root / '.superworker'
        ledger.mkdir()
        (ledger / 'ideas.json').write_text('{}', encoding='utf-8')
        git(self.root, 'add', '-A')
        git(self.root, 'commit', '-m', 'seed', '--no-gpg-sign')
        self.assertTrue(git(self.root, 'ls-files', '--', '.superworker').stdout.strip(),
                        'the fixture must start out tracked')

        proc = run_init(self.root)

        self.assertNotEqual(0, proc.returncode, 'a tracked record directory must refuse')
        self.assertIn("tracked by this project's git", proc.stderr)
        self.assertIn('consult an agent', proc.stderr, 'the refusal says whose the repair is')
        self.assertIn('Nothing was written', proc.stderr)
        self.assertTrue(git(self.root, 'ls-files', '--', '.superworker').stdout.strip(),
                        'a refusal took the directory out of the index')
        self.assertTrue((ledger / 'ideas.json').is_file(), 'a refusal moved a file on disk')
        self.assertFalse((ledger / '.gitignore').exists(),
                         'a refusal laid a layout file down anyway')
        self.assertFalse(self.excluded(), 'a refusal wrote an ignore line anyway')

    def test_re_running_never_stacks_a_second_ignore_block(self):
        run_init(self.root)
        run_init(self.root)
        body = self.exclude_path().read_text(encoding='utf-8')
        self.assertEqual(1, body.count(LINE), 'the line is written once, not once per run')

    def test_no_own_repo_leaves_plain_ignored_files(self):
        proc = run_init(self.root, '--no-own-repo')
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertFalse((self.root / '.superworker' / '.git').exists())
        self.assertTrue(self.excluded(), 'still local, just without a history of its own')

    def test_a_pf_nobody_initialized_is_refused_before_anything_is_written(self):
        ledger = self.root / '.superworker'
        (ledger / 'nodes').mkdir(parents=True)          # the shape, none of the markers
        # The usage note is not an init marker: with only it and neither of the two marker files,
        # the directory still counts as never init-ed
        (ledger / 'AGENTS.md').write_text('# a hand-written note\n', encoding='utf-8')

        proc = run_state(self.root, 'cycle', 'start', 'cyc', '--title', 't',
                         '--nodes', 'aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa')

        self.assertNotEqual(0, proc.returncode)
        self.assertIn('init', proc.stderr, 'the refusal must hand over the command that fixes it')
        self.assertFalse((ledger / 'meta').exists(),
                         'the refusal must come before the lock creates anything')
        self.assertFalse((ledger / 'state.json').exists())

    def test_init_writes_the_ledger_usage_note(self):
        """The usage note belongs to the tool: every project init-ed on any harness must get the same
        one, and re-running is idempotent."""
        run_init(self.root)
        note = self.root / '.superworker' / 'AGENTS.md'
        self.assertTrue(note.is_file(), 'init writes the usage note into the ledger')
        body = note.read_text(encoding='utf-8')
        self.assertIn('To change it, ask the user first', body)
        run_init(self.root)
        self.assertEqual(body, note.read_text(encoding='utf-8'),
                         're-running init rewrites the same note, it never stacks or drifts')

    def test_the_ledger_directory_carries_its_own_ignores(self):
        run_init(self.root, '--no-own-repo')
        body = (self.root / '.superworker' / '.gitignore').read_text(encoding='utf-8')
        for name in ('meta/', 'worktrees/', 'temp/'):
            self.assertIn(name, body,
                          'the tool machinery must stay out of the project history too')

    def test_the_markers_init_writes_are_the_ones_the_gate_reads(self):
        """The markers `init` lands on disk are the same ones the gate's `INIT_MARKERS` /
        `is_initialized` look for.

        Both directions are guarded. The one source gains a marker and `init` does not write it:
        `is_initialized` says False for a directory just init-ed. `init` renames one or drops one:
        the disk has one fewer, and the same verdict is False too. While the two agree, each is
        quiet; once they part, the symptom leaves `init` and moves deep into the tool -- every
        mutating command refuses a project that is plainly init-ed (or the other way round, a
        directory that was never init-ed is let through), and the error it reports sits several
        calls away from the one place that really needs changing. This case runs `init` through
        the real CLI and reads the markers from the one source by path, not one literal copied.
        """
        proc = run_init(self.root)
        self.assertEqual(0, proc.returncode, proc.stderr)

        contract = ledger_contract()
        ledger = self.root / '.superworker'

        self.assertTrue(contract.is_initialized(ledger),
                        'the gate says this directory was never init-ed: the markers `init` '
                        'writes and the ones the one source reads have parted ways')
        for marker in contract.INIT_MARKERS:
            self.assertTrue((ledger / marker).is_file(),
                            f'the gate looks for {marker}, and `init` never wrote it to disk')


if __name__ == '__main__':
    unittest.main()
