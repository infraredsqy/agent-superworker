"""The parallel-mode fork: one worktree per node, and the record that proves it was closed out.

Parallel mode puts a node's code work into the main tree's
`.superworker/worktrees/<node short id>` checkout, on branch `sw/<node short id>` (a git ref name may not start
with a dot, so the branch drops that dot from the directory name); `.superworker/` itself always lands in the
main tree. Both ends are tool gates:

    fork-worktree <node_id>   at the end of prep: check git state is safe (not detached HEAD, no
                              in-progress git operation or unmerged index) and the short id is free,
                              then `git worktree add` off committed `HEAD` (unrelated dirty work in
                              the main tree is allowed and never touched), and write
                              `.superworker/meta/FORK-<short id>.json` (node / branch / head / at)
    settle <node_id>          at the start of the close: a node with a FORK record on disk may only
                              be settled once worktree and branch are both deleted (the merge-back is
                              cleaned up); once the gate passes, the record is taken off

Why the record lives in `.superworker/meta/`: it is this run's process material, not something to keep, and
`.superworker/.gitignore` keeps `meta/` out of the repository in both modes. With no record the close does not
touch one byte more -- that is the regression floor; with a record, an unfinished merge-back is refused
loudly, so two lines do not step on each other in the main tree.

Short id rule: the first `SHORT_ID_LEN` characters of the node's full id (the uuid's first segment).
`cmd_cycle_current`'s node column and the merge driver's conflict line both cut it that way, and the
SKILL's `<node short id>` is the same.
"""

import subprocess
import sys
from pathlib import Path

from .store import _atomic_write, _ledger, _loader, _now, _resolve_project_root

#: The short id's length: the 8 characters of the uuid's first segment.
SHORT_ID_LEN = 8

#: Per-worktree git state markers that indicate an unfinished merge/rebase/cherry-pick/revert/bisect.
_IN_PROGRESS_GIT_MARKERS = (
    'MERGE_HEAD',
    'REBASE_HEAD',
    'rebase-merge',
    'rebase-apply',
    'CHERRY_PICK_HEAD',
    'REVERT_HEAD',
    'BISECT_LOG',
)


def node_short_id(node_id: str) -> str:
    """The short form of a node's full id: the parallel mode's worktree directory and branch name are both named from it."""
    return node_id[:SHORT_ID_LEN]


def worktree_path(project: Path, node_id: str) -> Path:
    """One node's parallel worktree checkout: `<project>/.superworker/worktrees/<short id>`."""
    return _ledger().ledger_dir_for(project) / 'worktrees' / node_short_id(node_id)


def worktree_branch(node_id: str) -> str:
    """One node's parallel exit branch: `sw/<short id>`.

    The branch name comes from the ledger directory's name: a git ref name may not start with a dot,
    so the branch prefix for the directory `.superworker/` is `sw/`.
    """
    return f'sw/{node_short_id(node_id)}'


def fork_record_path(project: Path, node_id: str) -> Path:
    """A fork's one-off record: `<project>/.superworker/meta/FORK-<short id>.json`."""
    return _ledger().meta_dir_for(project) / f'FORK-{node_short_id(node_id)}.json'


def _git(project: Path, *args) -> subprocess.CompletedProcess:
    """One answer from git; the way to ask is in `tools/shared/gitcmd.py`. cwd must be the resolved main
    tree root: a parallel-mode fork may be started from a worktree's cwd, while whether the main tree is
    clean, whether the branch is taken and where the worktree is added are all main-tree questions."""
    return _loader().load_shared('gitcmd').git(project, *args)


def _branch_exists(project: Path, branch: str) -> bool:
    return _git(project, 'rev-parse', '--verify', '--quiet', f'refs/heads/{branch}').returncode == 0


def _in_progress_git_ops(project: Path) -> list[str]:
    """Any unfinished git operation markers present in the main tree's gitdir."""
    probe = _git(project, 'rev-parse', '--git-dir')
    if probe.returncode != 0 or not probe.stdout.strip():
        return []
    raw = Path(probe.stdout.strip())
    gitdir = raw if raw.is_absolute() else (project / raw)
    return [name for name in _IN_PROGRESS_GIT_MARKERS if (gitdir / name).exists()]


def _registered_worktrees(project: Path) -> set[Path]:
    """Every checkout path currently registered in `git worktree list --porcelain`."""
    res = _git(project, 'worktree', 'list', '--porcelain')
    if res.returncode != 0:
        return set()
    out = set()
    for line in res.stdout.splitlines():
        if line.startswith('worktree '):
            out.add(Path(line[len('worktree '):].strip()).resolve())
    return out


def cmd_fork_worktree(node_id: str) -> None:
    """The last beat of prep: fork a worktree for this node and write the fork record.

    Allows forking off committed `HEAD` even when the main tree carries unrelated uncommitted work,
    and never touches those files. Still refuses when git itself is unusable, when an in-progress
    git operation or unmerged index is active, when HEAD is detached (no named exit branch), or
    when the checkout directory, registered worktree, or exit branch is already taken.
    """
    project = _resolve_project_root(Path.cwd())
    short = node_short_id(node_id)
    wt_abs = worktree_path(project, node_id)
    # git wants that path relative to the main tree: one landing, computed once by `worktree_path`;
    # here it is only taken in its relative form.
    wt_rel = wt_abs.relative_to(project)
    branch = worktree_branch(node_id)

    probe = _git(project, 'rev-parse', '--show-toplevel')
    if probe.returncode != 0:
        print(f'Error: {project} is not inside a git repository ({probe.stderr.strip()}); '
              f'a parallel fork has nothing to fork from.', file=sys.stderr)
        sys.exit(1)

    active_ops = _in_progress_git_ops(project)
    if active_ops:
        print(f'Error: the main tree has an in-progress git operation ({", ".join(active_ops)}) '
              f'-- finish or abort it before forking. Nothing was forked.', file=sys.stderr)
        sys.exit(1)

    unmerged = _git(project, 'ls-files', '-u')
    if unmerged.returncode != 0:
        print(f'Error: could not read the main tree\'s git index: {unmerged.stderr.strip()}',
              file=sys.stderr)
        sys.exit(1)
    if unmerged.stdout.strip():
        print('Error: the main tree has unmerged index entries (unresolved conflicts) -- '
              'resolve them before forking. Nothing was forked.', file=sys.stderr)
        sys.exit(1)

    sym = _git(project, 'symbolic-ref', '--quiet', '--short', 'HEAD')
    if sym.returncode != 0 or not sym.stdout.strip():
        print('Error: the main tree is on a detached HEAD -- checkout a named branch before '
              'forking so merge-back has an exit branch. Nothing was forked.', file=sys.stderr)
        sys.exit(1)
    forked_from = sym.stdout.strip()

    if wt_abs.exists() or wt_abs.resolve() in _registered_worktrees(project):
        print(f'Error: {wt_rel.as_posix()} already exists -- the short id {short!r} is taken '
              f'(by node {node_id} itself, or the last fork was never cleaned up). Nothing was '
              f'forked.', file=sys.stderr)
        sys.exit(1)
    if _branch_exists(project, branch):
        print(f'Error: branch {branch} already exists -- the short id {short!r} is taken. '
              f'Nothing was forked.', file=sys.stderr)
        sys.exit(1)

    added = _git(project, 'worktree', 'add', wt_rel.as_posix(), '-b', branch)
    if added.returncode != 0:
        print(f'Error: git worktree add failed: {added.stderr.strip()}', file=sys.stderr)
        sys.exit(1)

    head = _git(project, 'rev-parse', 'HEAD').stdout.strip()
    _atomic_write(fork_record_path(project, node_id), {
        'node': node_id,
        'branch': forked_from,
        'head': head,
        'at': _now(),
    })
    print(f'FORKED: {node_id} → {project / wt_rel} (branch {branch}, off {forked_from}@{head})')


def gate_close_on_fork(project: Path, node_id: str) -> None:
    """The close's backstop: while a FORK record is still there the merge-back must be finished, or the
    node may not be settled.

    The merge-back is three steps: merge the exit branch inside the
    worktree, squash it into the main tree, then `git worktree remove` + `git branch -D`. The third step
    not done means this close took the parallel path but did not finish it -- carry on to handoff and
    dispatch, and the next slot opens on a tree still carrying an old branch. So: if the worktree
    directory or the exit branch is still there, refuse loudly before writing anything; only when both
    are gone is the record taken off and the close let through. A node with no record on disk passes
    through here unchanged (git is not even asked): a non-parallel close touches not one byte more.
    """
    record = fork_record_path(project, node_id)
    if not record.exists():
        return
    wt_rel = worktree_path(project, node_id).relative_to(project)
    branch = worktree_branch(node_id)
    remaining = []
    if worktree_path(project, node_id).exists():
        remaining.append(f'worktree {worktree_path(project, node_id)} is still there')
    if _branch_exists(project, branch):
        remaining.append(f'branch {branch} is still there')
    if remaining:
        print(f'Error: Node {node_id}: the merge-back is unfinished ({"; ".join(remaining)}). Clean the '
              f'merge-back up first, as the SKILL says ("parallel: worktree"): `git worktree remove '
              f'{wt_rel.as_posix()}` and `git branch -D {branch}` -- then close this node; if you know it '
              f'never went through a fork, delete {record} and come back. The close changed nothing.',
              file=sys.stderr)
        sys.exit(2)
    record.unlink(missing_ok=True)