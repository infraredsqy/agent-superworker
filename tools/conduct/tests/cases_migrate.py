"""`migrate`: the one move out of the old record directory, and the states that refuse it.

What is worth a case here, and why each fails silently otherwise:

  * a workspace whose records moved keeps everything that was in them -- the records on LF, the
    merge attribute on the new name, the driver registered, and a `plan_path` that followed the
    directory through its owner's own writer (a value left naming the old one makes its owner
    recreate that directory)
  * the clone's own ignore line switches in the same step, and another project's line in the same
    file is left exactly as it was
  * the machine layer is **copied**, never over a file that is already at the new home
  * the lock file a 0.1.x run left behind is taken away -- the protocol now reads an empty
    `ledger.lock` as "someone is writing", so leaving it would make every later write wait out the
    timeout
  * the five refusals each stop before a byte moves, and each names the fact and an agent; a plain
    file at the record root is occupied too -- a move that would overwrite it is not a move
  * the pool's `plan_path` step belongs to the plugin that owns the pool: with a door installed the
    values follow the move, without one the step is named undone and the record is never read
    behind its owner's back; a door that answers no counts is one WARNING and zero counts, a door
    that explodes is one warning naming the failure -- neither stops the move
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from harness import CONDUCT_DIR, GIT, STATE_MANAGE, git, run_argv, shared_loader  # noqa: E402

__all__ = ['TestMigrate']

#: The record directory's `.gitattributes` as 0.1.x wrote it: the attribute names the old driver.
OLD_ATTRIBUTES = """\
# Records do not go through EOL conversion: the tool writes CRLF on Windows, and no machine's
# core.autocrlf should rewrite that.
** -text

ideas.json merge=pf
state.json merge=pf
signals/** merge=pf
"""

#: The marker 0.1.x planted above its `info/exclude` line.
OLD_MARK = '# pf working system: this ledger stays on this machine, never in the team repo'

#: One record as 0.1.x wrote it: the platform separator, byte for byte.
OLD_RECORD = '{\r\n  "cycles": [\r\n    {\r\n      "id": "cyc",\r\n      "title": "t",\r\n      "status": "inactive",\r\n      "holding": [],\r\n      "path": []\r\n    }\r\n  ]\r\n}'

#: One pool that carries a `plan_path` naming the old directory (the shape its owner keeps), one
#: deeper down, and one that only begins with the old name's letters -- somebody else's directory.
OLD_POOL = ('{\r\n  "issues": {\r\n    "i-1": {"plan_path": ".pf/plans/i-1.md"},\r\n'
            '    "i-2": {"plan_path": "docs/.pf/plans/i-2.md"},\r\n'
            '    "i-3": {"plan_path": ".pfnotes/keep.md"}\r\n  }\r\n}')

#: A throwaway pool owner: the door the migration asks, carrying the pool's values across the move
#: under the project's lock. This folder's implementation stands in for the shipped plugin's, so
#: what is measured is the door's wiring -- never which plugins this checkout happens to ship.
POOL_OWNER_IMPL = '''\
import json
import re
from pathlib import Path

def plan_paths_moved(change, ctx):
    pool = Path(ctx.project) / ".superworker" / "issues" / "issues.json"
    if not pool.is_file():
        return {"pending": 0, "rewritten": 0}
    data = json.loads(pool.read_text(encoding="utf-8"))
    prefix = re.compile(r"(^|/)" + re.escape(str(change["from"])) + r"/")
    pending = rewritten = 0
    for issue in (data.get("issues") or {}).values():
        if not isinstance(issue, dict):
            continue
        plan_path = issue.get("plan_path")
        if not isinstance(plan_path, str):
            continue
        replaced = prefix.sub(lambda m: f"{m.group(1)}{change['to']}/", plan_path)
        if replaced == plan_path:
            continue
        pending += 1
        issue["plan_path"] = replaced
        rewritten += 1
    if rewritten:
        pool.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\\n", encoding="utf-8")
    return {"pending": pending, "rewritten": rewritten}
'''

#: A door that answers no counts at all: a line of prose where the two numbers belong.
NO_COUNTS_IMPL = '''\
def plan_paths_moved(change, ctx):
    return "not counts"
'''

#: A door that answers, with counts that are not counts: a word and an absence where two
#: non-negative integers belong.
BAD_COUNTS_IMPL = '''\
def plan_paths_moved(change, ctx):
    return {"pending": "three", "rewritten": None}
'''

#: A door that falls over mid-handover: the migration names the failure and still finishes.
RAISING_IMPL = '''\
def plan_paths_moved(change, ctx):
    raise RuntimeError("the door fell over")
'''

#: Somebody else's project in the same repository, whose ignore line may not be touched.
OTHER_LINE = '/elsewhere/.pf/'


def migrate(root: Path, *args, home: Path | None = None, plugins: Path | None = None):
    argv = [STATE_MANAGE, 'migrate', *args, '--project', str(root)]
    if home is not None:
        argv += ['--home', str(home)]
    env = {k: v for k, v in os.environ.items()
           if k not in ('SUPERWORKER_HOME_DIR', 'SUPERWORKER_PLUGINS_DIR')}
    if plugins is not None:
        env['SUPERWORKER_PLUGINS_DIR'] = str(plugins)
    return run_argv(argv, env=env, check=False)


@unittest.skipUnless(GIT, 'git is not on PATH')
class TestMigrate(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='sw-migrate-case-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'proj'
        self.root.mkdir(parents=True)
        self.home = Path(tmp.name) / 'home'
        self.home.mkdir()
        self.plugins = Path(tmp.name) / 'plugins'
        self.plugins.mkdir()
        git(self.root, 'init', '-b', 'main')

    # ── fixtures ─────────────────────────────────────────────────────────────
    def seed(self, *, marks: bool = True):
        """A record directory as 0.1.x laid it down: the layout files, two CRLF records, a stale lock
        and the usage note of that generation."""
        legacy = self.root / '.pf'
        legacy.mkdir()
        if marks:
            (legacy / '.gitignore').write_text('meta/\nworktrees/\ntemp/\n', encoding='utf-8')
            (legacy / '.gitattributes').write_text(OLD_ATTRIBUTES, encoding='utf-8')
        (legacy / 'state.json').write_bytes(OLD_RECORD.encode('utf-8'))
        (legacy / 'issues').mkdir()
        (legacy / 'issues' / 'issues.json').write_bytes(OLD_POOL.encode('utf-8'))
        (legacy / 'meta').mkdir()
        (legacy / 'meta' / 'ledger.lock').write_bytes(b'')
        contract = self.contract()
        (legacy / 'AGENTS.md').write_text(contract.LEGACY_AGENTS_BODY, encoding='utf-8')
        return legacy

    def contract(self):
        """`state/migrate.py` by path: the generation label and the note the move compares against."""
        return shared_loader().load_by_path(
            'sw_state_migrate_case', CONDUCT_DIR / 'state' / '__init__.py',
            package_dir=CONDUCT_DIR / 'state', register=True, reuse=True).migrate

    def install_pool_owner(self, impl: str = POOL_OWNER_IMPL, name: str = 'pool-owner') -> Path:
        """One throwaway folder that owns a pool and carries the migration's door: what the plan-path
        cases measure is the door's wiring, never which plugins this checkout happens to ship."""
        folder = self.plugins / name
        folder.mkdir(parents=True, exist_ok=True)
        declaration = {'name': name, 'summary': 'owns a pool whose plan paths follow a move',
                       'timing': 'close', 'action': 'insert'}
        (folder / 'plugin.json').write_text(json.dumps(declaration), encoding='utf-8')
        (folder / 'impl.py').write_text(impl, encoding='utf-8')
        return folder

    def exclude_path(self) -> Path:
        common = git(self.root, 'rev-parse', '--git-common-dir').stdout.strip()
        return (self.root / common).resolve() / 'info' / 'exclude'

    def plant_old_exclude(self):
        path = self.exclude_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'{OTHER_LINE}\n{OLD_MARK}\n/.pf/\n', encoding='utf-8')
        return path

    # ── the move ─────────────────────────────────────────────────────────────
    def test_the_records_move_and_every_attachment_follows(self):
        self.install_pool_owner()
        legacy = self.seed()
        exclude = self.plant_old_exclude()

        proc = migrate(self.root, '0.1.0', home=self.home, plugins=self.plugins)

        self.assertEqual(0, proc.returncode, proc.stderr)
        record = self.root / '.superworker'
        self.assertFalse(legacy.exists(), 'the old directory is still there')
        self.assertTrue((record / 'state.json').is_file())

        state = (record / 'state.json').read_bytes()
        self.assertNotIn(b'\r', state, 'a record still carries the 0.1.x separator')
        attributes = (record / '.gitattributes').read_text(encoding='utf-8')
        self.assertIn('*.json merge=superworker', attributes)
        self.assertNotIn('merge=pf', attributes)
        self.assertIn('superworker ledger three-way merge',
                      attributes + git(self.root, 'config', '--get', 'merge.superworker.name').stdout)

        lines = exclude.read_text(encoding='utf-8').splitlines()
        self.assertIn('/.superworker/', lines, 'the new line was not written')
        self.assertNotIn('/.pf/', lines, "the old line is still there")
        self.assertNotIn(OLD_MARK, lines, 'the old marker line is still there')
        self.assertIn(OTHER_LINE, lines, "another project's line was rewritten")

        pool = json.loads((record / 'issues' / 'issues.json').read_text(encoding='utf-8'))
        self.assertEqual('.superworker/plans/i-1.md', pool['issues']['i-1']['plan_path'],
                         'a plan path still names the old directory')
        self.assertEqual('docs/.superworker/plans/i-2.md', pool['issues']['i-2']['plan_path'],
                         'a plan path behind a separator still names the old directory')
        self.assertEqual('.pfnotes/keep.md', pool['issues']['i-3']['plan_path'],
                         "a directory that merely begins with the old name was rewritten")
        self.assertIn('Plan paths: 2 value(s) named the old record directory', proc.stdout)
        self.assertIn("their owner repointed 2 of them under the record's own lock", proc.stdout)

        self.assertFalse((record / 'meta' / 'ledger.lock').exists(),
                         'the dead lock was carried into the migrated tree')
        self.assertNotIn('# .pf usage note', (record / 'AGENTS.md').read_text(encoding='utf-8'))

    def test_a_note_somebody_edited_is_left_alone(self):
        legacy = self.seed()
        mine = '# my own note\n\nask me before changing this\n'
        (legacy / 'AGENTS.md').write_text(mine, encoding='utf-8')

        proc = migrate(self.root, '0.1.0', home=self.home)

        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(mine, (self.root / '.superworker' / 'AGENTS.md').read_text(encoding='utf-8'))

    def test_the_machine_layer_is_copied_and_never_overwritten(self):
        self.seed()
        (self.home / '.pf').mkdir()
        (self.home / '.pf' / 'config.json').write_text('{"test_tier": "full"}', encoding='utf-8')

        proc = migrate(self.root, '0.1.0', home=self.home)

        self.assertEqual(0, proc.returncode, proc.stderr)
        target = self.home / '.superworker' / 'config.json'
        self.assertEqual('{"test_tier": "full"}', target.read_text(encoding='utf-8'))
        self.assertTrue((self.home / '.pf' / 'config.json').is_file(),
                        'the old machine layer was moved instead of copied')

        # A second workspace on the same machine: the new home is already there, so it is not rewritten.
        (target).write_text('{"test_tier": "lean"}', encoding='utf-8')
        other = Path(tempfile.mkdtemp(prefix='sw-migrate-other-')) / 'proj'
        other.mkdir(parents=True)
        git(other, 'init', '-b', 'main')
        (other / '.pf').mkdir()
        (other / '.pf' / '.gitignore').write_text('meta/\n', encoding='utf-8')
        (other / '.pf' / '.gitattributes').write_text('** -text\n', encoding='utf-8')
        proc = migrate(other, '0.1.0', home=self.home)
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual('{"test_tier": "lean"}', target.read_text(encoding='utf-8'),
                         "the settings already at the new home were overwritten")

    # ── the quiet answer, and the refusals ───────────────────────────────────
    def test_naming_no_generation_lists_them_and_moves_nothing(self):
        legacy = self.seed()

        proc = migrate(self.root)

        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn('0.1.0', proc.stdout)
        self.assertTrue(legacy.is_dir(), 'the list of generations moved something')
        self.assertFalse((self.root / '.superworker').exists())

    def test_an_unknown_generation_refuses_before_anything_moves(self):
        legacy = self.seed()

        proc = migrate(self.root, '9.9.9')

        self.assertNotEqual(0, proc.returncode)
        self.assertIn('unknown generation', proc.stderr)
        self.assertTrue(legacy.is_dir())
        self.assertFalse((self.root / '.superworker').exists())

    def test_a_migrated_workspace_reads_as_empty_work(self):
        self.seed()
        self.assertEqual(0, migrate(self.root, '0.1.0', home=self.home).returncode)

        proc = migrate(self.root, '0.1.0', home=self.home)

        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn('nothing to move', proc.stdout)

    def test_both_directories_refuse(self):
        self.seed()
        (self.root / '.superworker').mkdir()
        (self.root / '.superworker' / '.gitignore').write_text('meta/\n', encoding='utf-8')
        (self.root / '.superworker' / '.gitattributes').write_text('** -text\n', encoding='utf-8')

        proc = migrate(self.root, '0.1.0', home=self.home)

        self.assertNotEqual(0, proc.returncode)
        self.assertIn('both', proc.stderr)
        self.assertIn('consult an agent', proc.stderr)
        self.assertTrue((self.root / '.pf' / 'state.json').is_file(), 'a refusal moved a byte')

    def test_a_plain_file_at_the_record_root_refuses(self):
        """The new record directory has to be free to land, and a plain file there is not free
        either: the move refuses instead of renaming the directory onto it."""
        self.seed()
        (self.root / '.superworker').write_text('not a directory', encoding='utf-8')

        proc = migrate(self.root, '0.1.0', home=self.home)

        self.assertNotEqual(0, proc.returncode)
        self.assertIn('both', proc.stderr)
        self.assertEqual('not a directory', (self.root / '.superworker').read_text(encoding='utf-8'),
                         'a refusal overwrote the file')
        self.assertTrue((self.root / '.pf' / 'state.json').is_file(), 'a refusal moved a byte')

    def test_an_old_directory_nobody_initialized_refuses(self):
        self.seed(marks=False)

        proc = migrate(self.root, '0.1.0', home=self.home)

        self.assertNotEqual(0, proc.returncode)
        self.assertIn('does not carry the marks', proc.stderr)
        self.assertTrue((self.root / '.pf').is_dir())

    def test_a_parallel_mode_worktree_refuses(self):
        legacy = self.seed()
        (legacy / 'worktrees' / 'abcd1234').mkdir(parents=True)

        proc = migrate(self.root, '0.1.0', home=self.home)

        self.assertNotEqual(0, proc.returncode)
        self.assertIn('parallel-mode worktree', proc.stderr)
        self.assertTrue((legacy / 'state.json').is_file())

    def test_a_live_old_generation_lock_refuses(self):
        """The file's presence alone is not the reading: 0.1.x left one behind after every run, and
        what it promised was the byte range it held on it."""
        legacy = self.seed()
        try:
            import msvcrt
        except ImportError:
            self.skipTest('the 0.1.x lock was a byte-range lock, which this platform asks another way')
        handle = open(legacy / 'meta' / 'ledger.lock', 'a+')
        self.addCleanup(handle.close)
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            proc = migrate(self.root, '0.1.0', home=self.home)
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

        self.assertNotEqual(0, proc.returncode)
        self.assertIn('holds the record lock', proc.stderr)
        self.assertTrue(legacy.is_dir(), 'a held lock did not stop the move')

    # ── the pool's own step ──────────────────────────────────────────────────
    def test_no_pool_owner_names_the_step_undone_and_reads_nothing(self):
        """The pool belongs to its own plugin: with no door installed, the step is one warning and
        the record is never read behind its owner's back -- the values stand exactly as they were."""
        self.seed()

        proc = migrate(self.root, '0.1.0', home=self.home, plugins=self.plugins)

        self.assertEqual(0, proc.returncode, proc.stderr)
        pool = (self.root / '.superworker' / 'issues' / 'issues.json').read_text(encoding='utf-8')
        self.assertIn('.pf/plans/i-1.md', pool, 'a step nobody owned rewrote the record anyway')
        self.assertIn('not asked about its plan paths', proc.stderr)
        self.assertIn('consult an agent', proc.stderr)
        self.assertNotIn('Issue pool:', proc.stdout,
                         'a step that did not happen carried no counts to report')

    def test_a_door_that_answers_no_counts_warns_and_counts_zero(self):
        """An answer that is not a dict, and counts that are not counts, are read as zero: the one
        WARNING names the door that answered nothing, the move still lands, and a report with no
        counts is no report at all."""
        self.install_pool_owner(NO_COUNTS_IMPL)
        self.install_pool_owner(BAD_COUNTS_IMPL, name='pool-owner-b')
        legacy = self.seed()

        proc = migrate(self.root, '0.1.0', home=self.home, plugins=self.plugins)

        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertTrue((self.root / '.superworker' / 'state.json').is_file(),
                        'a door that answered no counts stopped the move')
        self.assertFalse(legacy.exists())
        self.assertIn('WARNING: plugin pool-owner answered the plan-path door with no counts',
                      proc.stderr)
        pool = (self.root / '.superworker' / 'issues' / 'issues.json').read_text(encoding='utf-8')
        self.assertIn('.pf/plans/i-1.md', pool, 'an answer that was not a count rewrote the pool')
        self.assertNotIn('Plan paths:', proc.stdout,
                         'zero counts are no counts to report')
        self.assertNotIn('partly repointed', proc.stderr)

    def test_a_door_that_raises_names_the_failure_and_the_move_still_lands(self):
        """A door that explodes mid-handover is the migration's warning to carry, not its stop
        sign: the failure is named with what the workspace is like without the step, the move
        completes, and the record is never touched behind its owner's back."""
        self.install_pool_owner(RAISING_IMPL)
        legacy = self.seed()

        proc = migrate(self.root, '0.1.0', home=self.home, plugins=self.plugins)

        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertTrue((self.root / '.superworker' / 'state.json').is_file(),
                        'a failing door stopped the move')
        self.assertFalse(legacy.exists())
        self.assertIn('The plan paths were not repointed', proc.stderr)
        self.assertIn("writer failed", proc.stderr)
        self.assertIn('the door fell over', proc.stderr)
        self.assertIn('consult an agent', proc.stderr)
        self.assertNotIn('Plan paths:', proc.stdout,
                         'a step that did not happen carried no counts to report')
        pool = (self.root / '.superworker' / 'issues' / 'issues.json').read_text(encoding='utf-8')
        self.assertIn('.pf/plans/i-1.md', pool, 'a failing door rewrote the record anyway')


if __name__ == '__main__':
    unittest.main()