# Git Sync, the Record Repository, and Worktree Runbook

> When to read this: while `worktree_mode` is not `off` (Prepare step 4 forks, Close steps 3–4 merge back and clean up), or when handling git sync conflicts (Prepare step 0) or record-repository commits (Close step 7).

## 1. `.superworker/` Sync and Conflict Handling

The records belong to the machine that runs the pipeline: they never enter the project repository (`sw init` writes `/.superworker/` into the repository's `info/exclude`). Unless they have a repository of their own (`.superworker/.git` exists) — then history, remotes, and merging are that repository's business. Records kept on this machine alone are lost on a machine switch, a re-clone, or `git clean -xdf`.

### Prepare Step 0: Pull Sync

**Always run both commands from the project root** (never run `git -C .superworker` from inside a worktree):
- Code: `git pull --rebase`
- Records (when `.superworker/.git` exists and has a remote): `git -C .superworker pull --rebase`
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

If `git push` is rejected, run `git pull --rebase` and push again; escalate conflicts to the user. If push remains blocked, stop and tell the user that once push is fixed they can resume with `sw advance --cycle <cycle>` (the node is already settled).

### When the project's git tracks the records

An older workspace may have committed `.superworker/` into the project repository; the records do not belong there, and `sw init` refuses to land a byte in that state. The repair is the agent's own two commands:

```pwsh
git rm -r --cached .superworker      # index only: neither the files on disk nor the history move
git commit -m "chore: untrack the superworker ledger"
```

Then run `sw init` once to plant the `info/exclude` line, and `sw doctor`'s `record-tracked` cell turns green. From then on `git add .` no longer sweeps `.superworker/` in.

---

## 2. `worktree_mode` and Fork / Merge-Back Runbook

`worktree_mode` options (inspect via `sw config describe` or `sw config get worktree_mode`; update via `sw config set worktree_mode <value>`):

| Mode | Behavior |
|---|---|
| `off` | Work directly in the main tree; no fork or merge-back. No isolation—avoid with multiple cycles or `parallel > 1` |
| `fork` (default) | Fresh worktree per node, squash-merged back and removed at close |
| `reuse` | Not yet supported by `sw`: stop and ask the user to change the mode; **never improvise with `git worktree add`** |

The steps below apply to **`fork` mode**.

### 1. Fork (Prepare Step 4)

Use the one-command fork helper (which runs all three pre-fork checks, executes `git worktree add`, and writes `.superworker/meta/FORK-<node short id>.json`):

```pwsh
sw fork-worktree <node id>
```

If running the checks manually instead, **never skip any of the three checks** and always write `.superworker/meta/FORK-<node short id>.json` after creating the worktree:

```pwsh
# 1. Check main tree for uncommitted tracked changes (untracked files ignored)
git status --porcelain --untracked-files=no
# 2. Check checkout directory is free
Test-Path .superworker/worktrees/<node short id>
# 3. Check branch name is free
git rev-parse --verify --quiet refs/heads/sw/<node short id>
# 4. Create worktree and branch only if all three pass (plus write .superworker/meta/FORK-<node short id>.json)
git worktree add .superworker/worktrees/<node short id> -b sw/<node short id>
```

- **Check 1 non-empty (dirty main tree)**: stop and output verbatim, then wait a few minutes and re-check `git status` before forking:
  > the main tree has uncommitted tracked changes -- another line may be mid-merge-back (the docs sync and the ledger commit leave a dirty window of minutes). Wait a few minutes and re-check `git status` before forking:
- **Check 2 or 3 taken**: create nothing, stop, escalate to the user, and output the matching message verbatim:
  > .superworker/worktrees/<node short id> already exists -- the short id '<node short id>' is taken (by node <node id> itself, or the last fork was never cleaned up). Nothing was forked.
  >
  > branch sw/<node short id> already exists -- the short id '<node short id>' is taken. Nothing was forked.

Record the main tree's current branch (`git rev-parse --abbrev-ref HEAD`) as the **exit branch** under "Facts checked" in `run.md`.

### 2. Working Inside the Worktree

- Point Execute (and Review / Fix / Doc-sync when enabled) paths at the worktree's absolute path (same workdir for `light` nodes and checks).
- **`run.md` and report set**: always write in the **main tree's** `.superworker/nodes/<uuid>/` (a worktree carries no `.superworker/`).
- **`temp/` (probes and raw outputs)**: also in the **main tree's** `.superworker/nodes/<uuid>/temp/`.
- `sw` commands work from inside the worktree cwd automatically—`sw` resolves the main tree.
- Multiple parallel subagents within one node share the same worktree and merge back once at close.
- If concurrent git writes on the main tree hit `index.lock`, wait a few seconds and retry (escalate after 2–3 failures); **never delete lock files manually**.

### 3. Merge-Back and Cleanup (Close Steps 3–4)

Prerequisite: `run.md` (and Doc-sync when enabled) has landed. **Run all commands below from the main tree root**:

1. **Commit inside the worktree and merge latest main tree**:
   ```pwsh
   git -C .superworker/worktrees/<node short id> add -A
   git -C .superworker/worktrees/<node short id> commit -m "feat: <what this node did>"
   git -C .superworker/worktrees/<node short id> merge <exit branch>
   ```
   Resolve any conflict inside the worktree: if the code kit is on, re-run the fast lane; otherwise re-verify against `spec.md`'s done criteria.
2. **Squash-merge into the main tree as one commit**:
   ```pwsh
   git merge --squash sw/<node short id>
   git commit -m "feat: <same message>"
   ```
   If the main tree is not on the exit branch or squash still conflicts (another cycle merged meanwhile), stop and escalate to the user.
3. **Verify on the main tree**:
   - If the code kit is on, run full verification on the main tree; before reporting numbers, check `git log` to ensure no other cycle merged after your merge-back (if so, re-run full verification). Otherwise verify the deliverables on the main tree against `spec.md`'s done criteria.
4. **Clean up once verification passes, before Step 5 (self-check)**: **`sw settle` gates on `.superworker/meta/FORK-<node short id>.json` and refuses to settle while either the worktree or branch `sw/<node short id>` still exists**:
   ```pwsh
   git worktree remove .superworker/worktrees/<node short id>
   git branch -D sw/<node short id>
   ```
