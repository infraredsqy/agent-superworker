---
name: sw-conduct
description: Conduct a single DAG node from prepare to close: query active settings and guides via sw config describe, coordinate execution, follow active guides, and settle or hand off.
disable-model-invocation: true
---

# sw-conduct

> Triggered by: the user (`/sw-conduct <node id or keyword>`) or pipeline dispatch (call line carries `[pipeline]`)
> Purpose: drive one DAG node from prepare to close (prepare → execute → any stages in the loaded guides → close), then dispatch the next node or stop
> Subagents: yes, one layer (Execute, plus any roles or stages the loaded guides or the review–fix loop require); an executor reading this file stops and reports

You are the **conductor** for this node: concrete edits and checks are handled by subagents (except on `light` nodes), while you own coordination, records, and decisions.

### Four Hard Boundaries

1. **Do not create nodes or modify the graph**: if a node needs splitting or graph edits, stop and return to `sw-route`.
2. **Never edit `intention.md`; never alter `spec.md` scope**: `intention.md` is strictly read-only (user-only). `spec.md` is the execution contract—never change its goals or scope; only refresh stale snapshot numbers/lists as the workspace evolves. If requirements themselves fail to hold up, stop and escalate to the user.
3. **Do not read or edit workspace artifacts directly**: dispatch a subagent with paths and questions when you need details. **Exception: `light` nodes** (see "Weight").
4. **One layer of subagents only**: subagents you dispatch must never dispatch further subagents. Pipeline continuation happens via new sessions opened by `sw advance`—when the plan returns `dispatch`, hand off and stop.

### Mode (`mode`)

| `mode` | Loop | Behavior |
|---|---|---|
| `manual` | **Skips** the automatic execution loop | Conducted interactively with the user; once the user says "mark complete, continue", close with `completed` and proceed |
| `checkpoint` | Runs | Completes the loop and close-out, then stops for user's "continue" (see [`docs/close-and-handoff.md`](docs/close-and-handoff.md)) |
| `auto` | Runs | Relays automatically; after settling, committing, and pushing, run `sw advance --cycle <cycle> --json` to open the next session and stop. Escalate only on stuck loops or conflicting requirements |

- **`checkpoint` and `auto` nodes must never call interactive user-question tools (do not pause to ask the user)**: when uncertain, pick the option closest to intent and log the choice and rationale under "Autonomous decisions" in `run.md`. `manual` nodes have no such restriction.
- See [`docs/conduct-state.md`](docs/conduct-state.md) for confirmation points and derived stop gates.

### Weight (`weight`)

- **`standard` (default)**: dispatch Execute subagents for implementation and verification.
- **`light`**: **you directly** implement, verify, write `report.md`, and handle any follow-up rounds required by the loaded guides or the review–fix loop. Independent stages and all close-out steps remain unchanged.
  - If Prepare reveals the task is too large for `light`, promote to `standard` (dispatch Execute) and log under "Autonomous decisions." **Never downgrade `standard` to `light`.** `light` has no extra effect on `manual` nodes.

### Method (`method`)

When `spec.md` contains `method: <skill name>`, read `~/.zcode/skills/<skill name>/SKILL.md` (expand to an absolute path before passing it to any subagent).

- **Precedence: `method` overrides `weight`.** Maintenance/debt-clearing nodes carry no `weight` and do not follow the `standard` → Execute path.
- **Self-declared layer**: if the method skill states it dispatches subagents, **you run it directly** rather than delegating it to Execute; if it does not dispatch, follow `weight`. Subagents dispatched by a method skill still may not dispatch further.
- **Review self-declaration & precedence**: a `method` skill may declare its own review behavior at the top of its `SKILL.md` (e.g., skipping outer review or defining an internal review pass). Convergence precedence from low to high is: **`project / cycle inherited default < method skill self-declaration < node explicit override`** (check the node-layer source in `sw config describe --node <id>`).
- Resolving a skill name to a path applies **only** to `method:`; workspace paths come from `sw`, active guide paths from `sw config describe`'s `guides:` block, and this skill's own docs and role cards resolve beside this `SKILL.md`.

### Three-Layer Concurrency Cap

1. **Graph dependency edges**: determine which nodes **can** run in parallel.
2. **Cycle `parallel`**: limits how many nodes the cycle **holds** concurrently.
3. **`max_agents`** (read from `sw config describe`): outermost hard cap on **in-flight** subagents in this session (check [`../shared/superworker/subagents.md`](../shared/superworker/subagents.md) before every dispatch).

## Entry Routing

All pipeline commands go through the `sw` CLI (`sw --help`, `sw <verb> --help`, `sw <group> --help`).

| Entry | Next Step |
|---|---|
| **Pipeline dispatch** (call line has `[pipeline]` and `<node id>`) | Go straight to **Prepare**; run the full pipeline close chain |
| **User-specified node** (`/sw-conduct <node id or keyword>`, no `[pipeline]`) | If given a keyword, locate with `sw dag search` (ask user if multiple match); go to **Prepare**; at close, commit/push as applicable and report to user, **skipping `sw handoff`/`sw settle`/`sw advance`** |
| **No args / `status` / manual start** (`/sw-conduct` or `/sw-conduct status`) | Read [`docs/startup.md`](docs/startup.md) to inspect status, pick a cycle, or start a new one |

## Prepare

Confirm the workspace is at the project root (parent of `.superworker/`). If `.superworker/` is uninitialized (missing `.gitignore` and `.gitattributes`), run `sw init` once first. If the project's git tracks it, follow "When the project's git tracks the records" in [`docs/git-and-worktree.md`](docs/git-and-worktree.md).

### 0. Sync

- If `.superworker/.git` exists and has a remote, run `git -C .superworker pull --rebase` as usual (the record repo is independent of the main tree).
- If the project itself is a git repo with a remote: run `git fetch` first. Run `git pull --rebase` **only when the main tree has no uncommitted tracked changes and no in-progress git operation**. When the main tree carries unrelated uncommitted changes, **never force `git pull --rebase` and never auto-stash/reset/checkout**—record the baseline `HEAD` SHA (and commits behind upstream, if any) in `run.md` under "Facts checked" and proceed from that committed `HEAD`.
- No remote, or any rebase / merge-driver conflict: **read [`docs/git-and-worktree.md`](docs/git-and-worktree.md)**.

### 1. Instructions and Policies

Read active global and cycle instructions explicitly by running:

```pwsh
sw instruction list --node <node id>
```

(Pass `--project <abs project root>` as well if your cwd might not be the project root.) Nothing is auto-injected by the host—running this command is how instructions reach the session.
- **Your `--node` is the claim**: it pins the line whose hand holds that node, and `cycle` entries reach that line only—always name the node your dispatch gave you (naming no node reads as empty; the full claim rules live in [`docs/conduct-state.md`](docs/conduct-state.md)).
- Instructions are added only via `/sw-instruct` and archived/restored only by the user; `scope: global` instructions remain active and need no sign-off.
- Cycle policies (`when_shelved`, `parallel`, `worktree_mode`, `model`, `spawner`, plus maintenance thresholds) appear on the `Policy:` line of `sw cycle current` and are set via `sw config set <key> <value> --cycle <cycle>` (`sw config unset <key> --cycle <cycle>` clears a layer's entry).

### 2. Read Everything Up Front

1. Batch independent lookups in one message: `sw dag info <id> --verbose`, `sw dag context <id>`, `sw dag open <id>`, `sw cycle current`, and `sw config describe --node <id>`.
2. Read `spec.md` (if missing, stop and ask the user to write it via `sw-route`).
3. Read sibling `intention.md` if present (strictly read-only); if absent, treat `spec.md` as read-only `intention.md`.
4. If `spec.md` contains `method: <skill name>`, read that skill's `SKILL.md` and follow "Method."
5. Read reference files cited in `spec.md` and relevant project docs.
6. If `sw config describe` returns a `guides:` block, read every listed file by its absolute path and follow it throughout the run; a guide not listed means its stage is not in force—proceed along the core flow. Record effective settings and loaded guide paths in `run.md` under "Facts checked."

### 3. Validate the Spec (Gate Before Work)

- **Open items**: resolve genuine "or" / "TBD" ambiguities (in scope / out of scope / another node) and log under "Autonomous decisions" without editing `spec.md` (`manual` nodes ask the user immediately); ignore normal enumerations and literal feature names.
- **Source hard constraints**: tag every "must" / "must not" / cap with its source—user's words, project goal docs (`*goals*`), or derived earlier (budgets, quotas, caps). Only the first two represent true requirement boundaries.
- **Check snapshot freshness**: if module counts, file lists, or enumerations in `spec.md` are stale due to workspace evolution, update the current values directly in `spec.md` and log one line in "Autonomous decisions" (**never touch `intention.md`**; write no history notes). If unsure whether the intent is still covered, stop and present `intention.md` alongside the new state to the user.
- **Verify executable acceptance**: if there is no verifiable completion check (or only vague goals like "design/tune it"), stop and ask the user to complete it via `sw-route`.
- **Verify intent, references, and criterion alignment**: read `spec.md` alongside `intention.md`—if the intent depends on a read-only reference or upstream shared contract that `spec.md` omits, or the done criteria are purely mechanical proxies that miss the core intent, **do not guess through it via "autonomous decisions."** Confirm the unique reference from the workspace or an upstream node where possible (pass it in the dispatch supplement and record it in `run.md`); if ambiguous or materially misaligned, stop and ask the user to complete it via `sw-route`.

Unrelated pre-existing issues encountered during work: dispatch one subagent to record them according to the installed plugin's skill (`sw doctor` lists plugins); do not expand this node's scope.

### 4. Size Check, Execution Mode & Pre-Flight

- Stop and ask the user to split via `sw-route` only when a single Execute clearly cannot fit the bulk without overflowing the session (same if discovered mid-run); do not over-split a cohesive deliverable merely because it touches many files.
- **Execution mode & mid-run recovery**: read the effective `worktree_mode` from `sw config describe --node <id>` (resolves `cycle > project > global > default`):
  - **Fresh node**: if `fork` or `reuse`, **read [`docs/git-and-worktree.md`](docs/git-and-worktree.md) for pre-flight checks and worktree creation**; if `off`, work directly in the main tree. Record the actual mode used for this round in `run.md` under "Facts checked."
  - **Mid-run / retry after a mode switch**: inspect `git worktree list --porcelain` and `refs/heads/sw/<node short id>`—if this node already has a valid registered worktree, keep using it through merge-back and cleanup even if the mode switched to `off`; if this round already started in the main tree under `off`, finish in the main tree even if switched to `fork`. On orphan directories, stray branches, or conflicting evidence, never delete blindly—preserve the workspace and escalate to the user.
- If loaded guides specify pre-execution setup steps, complete those checks and isolation setup; otherwise work directly in the current workspace.
- **Never mark the DAG node complete manually**—completion is recorded by the close command.

## Execution Loop

After dispatching subagents, **do not poll**—the runtime wakes you when they finish. Batch independent dispatches in one message, checking [`../shared/superworker/subagents.md`](../shared/superworker/subagents.md) before every dispatch.

### Execute

- **`standard` nodes**: dispatch an Execute subagent (read/write + commands) with three prompt items:
  1. Read `<this skill dir>/subagent-prompts/execute.md` and follow it
  2. Node docs: `<abs path to intention.md>` (omit if absent) and `<abs path to spec.md>`
  3. Supplement: `run.md` "Facts checked" (absolute working directory path, subagent cap, loaded guide rules, project conventions), active instructions, read-only reference paths (if any), node-specific cautions, and required docs
- **`light` nodes**: implement, verify, and write `report.md` yourself.
- **Parallel file groups**: when applying uniform edits across multiple file groups, you may dispatch parallel subagents (within `max_agents`) that **only edit files** (no verification or commit). Once all finish, run a single serial integration subagent to verify and report.
- Verify all four required sections are present in `report.md`; ask for specifics if vague.

### Additional Stages

- If the guides returned by `sw config describe` require post-execution stages, run them as directed by those guides; if no such guide is active or the `method` skill skips them, proceed directly to Close Out.
- Independent of guides, the review–fix loop runs while the node's effective `node_review_rounds` is not zero and the `method` skill does not skip the outer review: **read [`docs/review-fix.md`](docs/review-fix.md) and run the loop it states**; otherwise there is no review–fix round—go straight to Close Out.

### Report Conventions

Store reports directly in `.superworker/nodes/<node uuid>/` (no stage subdirectories): `report.md` (Round 1), `run.md`, the `review-{N}.md` / `fix-{N}.md` pairs from the review–fix loop, and any stage reports required by the loaded guides. Put raw logs, long quotes, and probes in `temp/` under the same node directory and link by path.

- Execution receipts like `report.md` stay concise (~dozens of lines): what changed, where, verification readings; one `report.md` per node.
- Omit what the reader already has; overwrite or delete stale readings rather than appending pointers.

## Close Out

Execute these 9 steps in order (only Steps 1 and 2 run in parallel):

| Step | Action |
|---|---|
| 1. Pre-close guide actions | If loaded guides declare pre-close actions, run them per the guides; otherwise skip |
| 2. Write `run.md` | Write `.superworker/nodes/<uuid>/run.md` in the main tree (four sections: What I did, Autonomous decisions, Known unresolved, Facts checked + change list and report paths; append Step 1 outputs if any) |
| 3. Commit / integrate | In `fork` mode, follow [`docs/git-and-worktree.md`](docs/git-and-worktree.md) for merge-back and path-scoped commit; in `off` mode inside a git repo, never run bare `git add -A`/`git commit`—stage new files with `git --literal-pathspecs add -N -- <new_files>` and commit strictly via `git --literal-pathspecs commit --only -m "feat: <summary>" -- <this node's paths>` (if commit fails, clear only your `-N` slots with `git --literal-pathspecs reset -- <new_files>`, leaving disk bytes and other files untouched); skip for non-git workspaces |
| 4. Final verification | Verify deliverables, command readings, and format criteria per loaded guides and `spec.md` (do not attribute unrelated dirty files in other modules to this node); fix failures here, and re-run if another cycle merged commits after your merge-back. In `fork` mode remove the worktree and branch once passing ([`docs/git-and-worktree.md`](docs/git-and-worktree.md)) |
| 5. Self-check | Verify all active instructions were followed; confirm deliverables, reports, and `temp/` are in place (`temp/` is never versioned) |
| 6. Close node | Pipeline (`[pipeline]`) only: `sw handoff --form` → `sw handoff` → `sw settle` (see [`docs/close-and-handoff.md`](docs/close-and-handoff.md)) |
| 7. Commit records | If `.superworker/.git` exists, commit close-generated graph, cycle, and handoff records (otherwise records stay on this machine) |
| 8. Push | If in a git repo with a remote, push all pending commits (on rejection: run `git pull --rebase` and retry only if the main tree is clean; if dirty, run `git fetch` and report behind-count to the user without forcing rebase/stash); **all pushes must succeed before Step 9** |
| 9. Advance | Run `sw advance --cycle <cycle> --json` and follow its `action` (see [`docs/close-and-handoff.md`](docs/close-and-handoff.md)) |

- **Before Step 6, read [`docs/close-and-handoff.md`](docs/close-and-handoff.md)** — its sections are the readings and actions Steps 6 and 9 follow.
- **Manual invocation (no `[pipeline]`)**: skip Steps 6 and 9; commit/push as applicable and report deliverable locations to the user.
- **User-facing talk happens only at a human stop**: read and follow [`../shared/superworker/talking.md`](../shared/superworker/talking.md) when the run actually stops for a person—a `manual`-mode dialogue, a `checkpoint` pause, or an `auto` run escalating a stuck loop or a requirement conflict. Waiting on dispatched subagents, or finishing a normal close-out in `auto` mode, is not such a stop and does not read it.

## References & Anti-patterns

All relative paths below are rooted at this skill's directory (`cd ~/.zcode/skills/sw-conduct/ && pwd` for absolute paths; always pass absolute paths to subagents):

- State machine contract & invariants: [`docs/conduct-state.md`](docs/conduct-state.md)
- Manual startup & cycle selection: [`docs/startup.md`](docs/startup.md)
- Git sync, the record repository & worktree runbook: [`docs/git-and-worktree.md`](docs/git-and-worktree.md) (in force while `worktree_mode` is not `off`)
- Node close, handoff readings & `sw advance` actions: [`docs/close-and-handoff.md`](docs/close-and-handoff.md)
- Node ownership & `unassigned` intake: [`docs/conduct-node-tags.md`](docs/conduct-node-tags.md)
- On-demand review–fix loop: [`docs/review-fix.md`](docs/review-fix.md) (while `node_review_rounds` is not zero)
- Spawner dispatch & auth internals: [`docs/conduct-dsh-dispatch.md`](docs/conduct-dsh-dispatch.md)
- Role cards: `subagent-prompts/` (`execute.md`; `review.md` / `fix.md` live for the review–fix loop; `doc-sync.md` mirrors the Doc-sync guide's role card)
- Active settings & guides: run `sw config describe`; installed plugins & diagnostics: run `sw doctor`
- **Anti-patterns**: read [`./anti-patterns.md`](./anti-patterns.md) before starting.
