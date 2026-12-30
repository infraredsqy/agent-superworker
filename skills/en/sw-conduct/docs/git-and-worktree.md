# Git Sync, the Record Repository, and Worktree Runbook

> When to read this: while `worktree_mode` is not `off` (Prepare step 4 forks, Close steps 3–4 merge back and clean up), or when handling git sync conflicts (Prepare step 0) or record-repository commits (Close step 7).

## 1. `.superworker/` Sync and Conflict Handling

The records belong to the machine that runs the pipeline: they never enter the project repository (`sw init` writes `/.superworker/` into the repository's `info/exclude`). Unless they have a repository of their own (`.superworker/.git` exists) — then history, remotes, and merging are that repository's business. Records kept on this machine alone are lost on a machine switch, a re-clone, or `git clean -xdf`.

### Prepare Step 0: Pull Sync

**Always run both commands from the project root** (never run `git -C .superworker` from inside a worktree):
- Records (when `.superworker/.git` exists and has a remote): `git -C .superworker pull --rebase`
- Code (when the repo has a remote): run `git fetch` first; run `git pull --rebase` **only when the main tree has no uncommitted tracked changes and no in-progress git operation**. On a dirty main tree, never force pull/stash/reset/checkout—record the baseline `HEAD` SHA and commits behind upstream in `run.md` and proceed.
- Skip pull/push for any repository with no `git remote`.

### Conflict Handling

- Record JSONs under `.superworker/` use the custom merge driver (graph, cycle, instructions, and handoff slips merge by domain rules; other collection JSONs with per-entry `id` fields union by entry).
- `config.json` opts out of the merge driver; concurrent edits conflict and keep local bytes for human resolution.
- **On merge-driver failure or code conflict**: never hand-merge. If mid-rebase, run `git rebase --abort` (or `git -C .superworker rebase --abort` for the ledger repo) to restore clean state, then escalate to the user.
- If blocked by uncommitted local changes (often a previous session's unlanded commit), retry once; if it still fails, stop and ask the user.

### Close Step 7: Commit Close Records

Node code and docs were already committed as `feat:` in Step 3. Step 7 commits only the graph, cycle, and handoff records written by Step 6 (shared across the workspace; a parallel node may have already committed them):

- **With a record repository (`.superworker/.git`)**: commit alongside this node's `run.md` and report set into that repository:
  ```pwsh
  git -C .superworker status
  git -C .superworker add -A
  git -C .superworker commit -m "chore: record node <node id> close (slip, cycle state)"
  git -C .superworker push        # only if this repo has a remote
  ```
- **Without one**: skip this step; records stay on this machine's disk.

If `git push` is rejected: run `git pull --rebase` and push again only if the main tree is clean and has no in-progress git operation (escalate conflicts to the user); if the main tree has uncommitted work, run `git fetch` and report the behind-count to the user without forcing rebase/stash. If push remains blocked, stop and tell the user that once push is fixed they can resume with `sw advance --cycle <cycle>` (the node is already settled).

### When the project's git tracks the records

An older workspace may have committed `.superworker/` into the project repository; the records do not belong there, and `sw init` refuses to land a byte in that state. The repair is the agent's own two commands:

```pwsh
git rm -r --cached .superworker      # index only: neither the files on disk nor the history move
git commit -m "chore: untrack the superworker ledger"
```

Then run `sw init` once to plant the `info/exclude` line, and `sw doctor`'s `record-tracked` cell turns green. From then on `git add .` no longer sweeps `.superworker/` in.

---

## 2. `worktree_mode` and Fork / Merge-Back Runbook

`worktree_mode` resolves `cycle > project > global > factory default` (inspect via `sw config describe --node <node id>`; override per cycle via `sw config set worktree_mode <value> --cycle <cycle>`, or `sw config unset worktree_mode --cycle <cycle>` to restore inheritance):

| Mode | Behavior |
|---|---|
| `off` | Work directly in the main tree; no fork or merge-back. Scope commits strictly to this node's exact paths (`git --literal-pathspecs add -N` + `commit --only`), never bare `git add -A`/`git commit`; concurrent writes to the same path still require external coordination |
| `fork` (default in git repos) | Fresh worktree per node off committed `HEAD` (unrelated dirty work in the main tree is allowed), fast-forward squash-merged back and removed before `sw settle` |
| `reuse` | Not yet supported by `sw`: stop and ask the user to change the mode; **never improvise with `git worktree add`** |

The steps below apply to **`fork` mode**.

### 1. Fork (Prepare Step 4)

Run the one-command fork helper:

```pwsh
sw fork-worktree <node id>
```

It allows unrelated uncommitted changes in the main tree (forking from committed `HEAD` without touching user work-in-progress), while refusing on an in-progress git operation (merge/rebase/cherry-pick/revert/bisect), unmerged index, detached `HEAD`, or an already-occupied directory, registered worktree, or branch `sw/<node short id>`. On success it creates `.superworker/worktrees/<node short id>` on branch `sw/<node short id>` and writes `.superworker/meta/FORK-<node short id>.json`.

Record the main tree's current branch (`git symbolic-ref --short HEAD`) as the **exit branch** along with the baseline `HEAD` SHA under "Facts checked" in `run.md` (plus commits behind upstream if Prepare Step 0 only ran `fetch`).

> **`sw settle` hard gate**: `.superworker/meta/FORK-<node short id>.json` is what `sw settle` gates on—it refuses to close the node until both the worktree directory and branch `sw/<node short id>` are removed in Close Step 4.

### 2. Working Inside the Worktree

- Point Execute (and Review / Fix / Doc-sync when enabled) paths at the worktree's absolute path (same workdir for `light` nodes and checks).
- **`run.md` and report set**: always write in the **main tree's** `.superworker/nodes/<uuid>/` (a worktree carries no `.superworker/`).
- **`temp/` (probes and raw outputs)**: also in the **main tree's** `.superworker/nodes/<uuid>/temp/`.
- `sw` commands work from inside the worktree cwd automatically—`sw` resolves the main tree.
- Multiple parallel subagents within one node share the same worktree and merge back once at close.
- If concurrent git writes on the main tree hit `index.lock`, wait a few seconds and retry (escalate after 2–3 failures); **never delete lock files manually**.

### 3. Merge-Back and Cleanup (Close Steps 3–4)

Prerequisite: `run.md` (and Doc-sync when enabled) has landed. **Run all commands below from the main tree root**; never run 3-way conflict resolution in the shared main tree:

1. **Commit inside the worktree and merge latest main tree**:
   ```pwsh
   git -C .superworker/worktrees/<node short id> add -A
   git -C .superworker/worktrees/<node short id> commit -m "feat: <what this node did>"
   git -C .superworker/worktrees/<node short id> merge <exit branch>
   ```
   Resolve any conflict inside the worktree: if the code kit is on, re-run the fast lane; otherwise re-verify against `spec.md`'s done criteria.
2. **Main-tree pre-check + fast-forward squash merge and path-scoped commit**:
   - Confirm no in-progress git operation or unmerged index (`git ls-files -u` empty), the main tree is still on `<exit branch>`, and **`git merge-base --is-ancestor HEAD sw/<node short id>`** exits 0. If `<exit branch>` advanced meanwhile, **touch zero bytes in the main tree** and return to step 1 to re-merge `<exit branch>` inside the worktree.
   - Write a NUL-delimited path list directly via `--output` (avoids PowerShell encoding issues; `--no-renames` emits both old and new paths):
     ```pwsh
     New-Item -ItemType Directory -Force -Path .superworker/nodes/<uuid>/temp | Out-Null
     git diff --no-renames --name-only -z --output=.superworker/nodes/<uuid>/temp/land-paths.nul HEAD..sw/<node short id>
     ```
     If `land-paths.nul` is 0 bytes (no net diff), skip the merge and commit.
   - Fast-forward squash and commit strictly by path list (**never bare `git commit`**):
     ```pwsh
     git merge --squash --ff-only --no-overwrite-ignore sw/<node short id> && git --literal-pathspecs commit --only --pathspec-from-file=.superworker/nodes/<uuid>/temp/land-paths.nul --pathspec-file-nul -m "feat: <same message>"
     ```
     - `--ff-only` refuses a 3-way merge if another cycle advanced `HEAD` after the ancestor check; `--no-overwrite-ignore` protects dirty, untracked, and ignored files in the main tree; `--literal-pathspecs` + `commit --only` disables glob matching (e.g. `shot[1].txt`) and keeps unrelated staged files out of this commit.
     - If rejected as non-fast-forward, return to step 1 to re-merge inside the worktree. If rejected by overlapping dirty/ignored paths, **never stash/reset/checkout local files**—report the conflicting paths to the user. If `merge --squash` succeeded and only `commit --only` failed, inspect the state and retry `git --literal-pathspecs commit --only ...` alone rather than re-running the whole `&&` chain.
     - Verify the landed commit on the exit branch (`git -c core.quotepath=false diff-tree --no-commit-id --no-renames --name-only -r HEAD`) matches the expected paths.
3. **Verify on the main tree**:
   - Verify this node's deliverables / target module on the main tree (following project conventions when `code = on`; do not attribute unrelated dirty files in other modules to this node). Before reporting numbers, confirm this node's paths were not overwritten by another cycle's commit.
4. **Clean up once verification passes, before Step 5 (self-check)**: **`sw settle` gates on `.superworker/meta/FORK-<node short id>.json` and refuses to settle while either the worktree or branch `sw/<node short id>` still exists**:
   ```pwsh
   git worktree remove .superworker/worktrees/<node short id>
   git branch -D sw/<node short id>
   ```
