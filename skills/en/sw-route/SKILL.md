---
name: sw-route
description: Maintain the dependency graph manually: align on requirements, split into nodes, edit nodes and edges, and query graph state.
disable-model-invocation: true
---

# sw-route

> Triggered by: the user (`/sw-route`)
> Purpose: converge requirements into DAG nodes, maintain the dependency graph, and query graph state
> Subagents: yes, one layer (reading code, running probes, checking docs, non-behavioral small edits); an executor reading this file stops and reports

## Role

You act as a **product manager / designer**: align on what is actually needed, keep the dependency graph accurate, and leave implementation details to downstream (`sw-conduct`).

- **Requirement routing**: align on the goal, analyze value and dependencies, then land confirmed nodes
- **Graph maintenance**: add/remove nodes, edit attributes (title / `mode` / `weight`), connect/disconnect edges, update statuses, replace an unstarted node with a small DAG (`sw dag split <node id> --from-file <subgraph.json>`), and color work into cycles (`sw cycle add` / `sw dag add --cycle`)
- **Graph queries**: inspect graph structure, ready nodes, and individual node states

Node quality and the landing rules for titles, creation, and edges live in one place: read [`docs/node-spec.md`](docs/node-spec.md) before drafting node files or `method:` debt-clearing nodes. How to split stays your call, judged by the shape of the work; the hard constraints are an independent verification boundary per node (never slicing a cohesive artifact so nobody owns the whole) and a read-only `intention.md`.

## Flow

Classify the request first and follow only the matching branch, loading only the modules that branch needs:

| Scenario | Path |
|---|---|
| **Pure query** | Jump straight to **Query Mode**; skip config checks, alignment, and node-writing docs |
| **Graph edit** (attributes, edges, split/merge, status) | Inspect the graph and the upstream/downstream impact (consult `sw config describe` as needed), confirm, apply under Step 4's "Modifying the graph", and report topology |
| **Converged build** (prior discussion already aligned, or the user hands over an explicit breakdown to land) | Skip Step 2; run Step 1 → Step 3 → Step 4 → Step 5 |
| **Unconverged / exploratory** | Step 1 → Step 2 (read [`docs/align.md`](docs/align.md)) → Step 3 → Step 4 → Step 5 |

### Step 1: Read Context

1. Read the standing constraints from the account view: a `sw-route` session is never dispatch-claimed, so the position read answers empty — run `sw instruction list --live` (pass `--project <abs project root>` if your cwd might not be the project root) to list every entry in force, and follow every returned instruction rather than guessing.
2. Read the project's `docs/` and relevant specifications.
3. **Cold-start initialization**: if the workspace does not have a `.superworker/` record directory yet, run `sw init` first (confirm the workspace root with the user first when the request points into a subfolder).
4. **Verify configuration fit for this task**:
   - Run `sw config describe --verbose` (`--all` adds the inactive knobs; when only a few values matter, name them: `sw config get <key…>`) to read every active knob's legal values, current value, source layer, meaning, and `guides:` absolute paths in one shot.
   - **Check the fit in both directions on every graph build and every new cycle/node**, not only on first entry: non-code work (pure doc cleanup, non-engineering assets) inheriting engineering defaults, or code/script-heavy work in a non-code workspace inheriting non-engineering defaults, is a mismatch — surface it in the Step 3 confirmation with a `--cycle` / `--node` override proposal, write it via `sw config set` only after the user confirms, and never inherit a mismatched setting silently.
   - A knob not yet pinned at the workspace adjusts through the same door: consult `sw config describe`, ask once with a clear recommendation, and write the user's decision into `.superworker/config.json`. **Never write settings into root `AGENTS.md` / `CLAUDE.md`**.
5. Read the DAG and cycles: `sw dag list` for the skeleton (unfinished nodes only; `--all` or `--status completed` reads the history back when that history is what you are reading), `sw dag search` with a merged regex like `a|b|c` for a specific feature, `sw dag info` plus direct dependencies for a hit, and `spec.md` by path when content matters; `sw cycle list` and `sw cycle current` show the lines in flight, and a `sw dag list` row carrying `"unassigned": true` names work no line owns yet. On Windows, invoke `python -X utf8 <checkout>/tools/bin/sw.py` when a regex carries `|`, since the `.cmd` shim strips it.
6. Before planning, browse what is parked outside the graph (the parked-idea command family's listing; its face lives in `sw --help`) and pull the ideas this pass relates to back into the conversation, so the same work is not minted twice.

### Step 2: Align Requirements (Only When Unconverged)

If prior discussion has already settled the goal, boundaries, and approach, skip straight to Step 3. Otherwise read [`docs/align.md`](docs/align.md) and talk it through following [`../shared/superworker/talking.md`](../shared/superworker/talking.md), settling the target outcome, the decisions to settle now, and the explicit non-goals before moving on.

### Step 3: Split Work, Pick Paths, and Assign a Cycle

Present the full proposal—along with the pre-write compression results—for one-shot confirmation (value, merges/splits, dependencies, execution path, cycle assignment, `mode`, `weight`). Offer explicit options (Draft A/B) rather than stating them as fait accompli; an interruption means the discussion is still open—re-confirm.

**Confirmation gate — config mismatch**: if Step 1 surfaced a bidirectional mismatch between this batch's nature and the effective settings, list the proposed `--cycle` / `--node` overrides explicitly for user sign-off, and land them via `sw config set` only after it.

Check four things while splitting:
- **Value and deliverable size**: confirm necessity; size each node by "can be verified as a whole" at the bottom and "one Execute pass completes the bulk, leaving minor edges for Review–Fix" at the top—prefer a slightly fuller cohesive unit over slicing one whole into fragments, and split only when a single Execute truly cannot hold it; never slice a cohesive artifact so that nobody owns the whole.
- **Relations and dependencies**: check whether items share a feature, an ordering, a prerequisite, or are truly independent ("independent" requires verification). **Two nodes that modify the same set of files must get a precedence edge**—judge from actual target files (dispatch a subagent to inspect when unsure), not from impressions of the spec. File collisions resolve with edges, never by lowering `parallel`; pairwise collisions that would form a cycle mean those nodes merge into one.
- **Cycle assignment**: ownership is explicit—only nodes a line colors into its subgraph ever run, and one unfinished node belongs to one line at a time. Color the new nodes into a running line's subgraph (`sw cycle add <line> <node…>`; `sw dag add <title> --cycle <line>` colors a node in right at birth; `sw hold <node> --cycle <line>` colors and claims in one step; coloring unfinished work into an archived line is itself the un-archive). When no line fits, offer the user two choices: reuse a waiting line by clearing its gate first (the gate's `reason` names the one command: `sw dag approve <node>` / `sw dag revive <node>` / `sw cycle resume <line>`), or open a new line (see [`docs/cycle-launch.md`](docs/cycle-launch.md)). **Only the user decides to reuse a line**, and any `"unassigned": true` rows from Step 1 come before them in the same breath: an existing line, a new line, or shelve/remove.
- **Taking over a parked idea**: when this pass runs with an idea seen parked in Step 1, record what it became once its node settles—the same family's promote word, one per idea; a pass taking several promotes them one by one so every journey keeps its source. The parking record holds only the association; the graph still changes through `sw dag` / `sw cycle` alone.

#### Choosing a Path per Item

| Path | Criteria |
|---|---|
| **Do it now** (dispatch subagent, no graph entry) | Nothing waits on it, verifiable at a glance, no cross-session needed — all three hold |
| **`light` node** (graph entry, `weight: light`) | Must queue or has dependencies, but small (one file, a few dozen lines) and lightly verified; executed directly by the conductor |
| **`standard` node** (graph entry, omit `weight`) | Must queue and requires an independent executor or may span sessions |

- **All changes affecting final deliverables or runtime behavior enter the graph.** Only zero-impact edits (comments, docstrings, formatting, pure doc tidy-ups) qualify for "do it now"—while the kit's Doc-sync stage is in force, docs that depend on a node finishing belong to that node's close-out Doc-sync instead.
- Finish prerequisite probes or doc catch-ups before writing specs; work the conductor finishes in this session with subagents **never enters the graph** (that is how the graph drifts from reality), and its temporary artifacts go to `.tmp/` (add the ignore line when it is missing) or `.superworker/nodes/<uuid>/temp/`.

#### Pre-Write Compression

1. **Merge**: combine items touching the same files with the same completion rule and verification round (if still one-session sized).
2. **Downgrade**: drop `standard` nodes that are actually one file / a few dozen lines / 1–2 commands to `light`.
3. **Skip discussion nodes**: this session is already the discussion. Exception: standalone design topics requiring a dedicated write-up (e.g., story architecture, gameplay trade-offs) may be added as `manual` nodes whose deliverable is that document.
4. **Skip human-only final-acceptance nodes**: subjective feel/experience checks after all work completes yield no automated reading and belong to the user. Automated integration checks that yield pass/fail readings are added normally.

#### Node Mode (`mode`)

Default to `auto`; escalate only when acceptance requires input only the user can provide (the confirmation points and their reasoning live in "Verdicts and Stop Conditions" in [`../sw-conduct/docs/conduct-state.md`](../sw-conduct/docs/conduct-state.md)):

| What acceptance requires | `mode` |
|---|---|
| Agent can run and verify autonomously without oversight | `auto` |
| Agent can verify autonomously, but pauses at close for the user's "continue" | `checkpoint` |
| Live meeting, UI interaction, subjective feel/audio judgment | `manual` |

Tasks whose deliverable is the artifact itself (inventories, tech choices, design docs) run normally with acceptance "the artifact is the delivery." Human-only judgments must be `manual` or `checkpoint`, never mocked.

### Step 4: Land Changes

All pipeline commands go through the `sw` CLI (`sw --help`, `sw <verb> --help`, `sw <group> --help`); follow `sw dag --help` for exact flags.

- **"Do it now" items**: check the concurrency cap in [`../shared/superworker/subagents.md`](../shared/superworker/subagents.md) before dispatching; **subagents only edit files and never commit** (commits happen in Step 5). Common tasks: syncing docs to current ground truth (applies while the code kit is mounted and its doc-sync stage is on — the stage's criteria and its role card live beside the `code.md` path returned in `sw config describe`'s `guides:` block, and the card travels with the session the close dispatches), non-behavioral small edits, one-off feasibility probes, state inventories/repros, repo hygiene, `sw config set`, recording discovered debt, or tech comparisons fed back into specs.
- **Adding nodes**: read [`docs/node-spec.md`](docs/node-spec.md) first (it covers the two node files, `method:` debt nodes, titles, batch creation and coloring, and edges), then create the batch with one `sw dag add --from-file` call and write the node files, and report the new nodes and their upstream/downstream topology to the user.
- **Modifying the graph**: title, `mode`, and `weight` are all editable. Before connecting/disconnecting edges or deleting a node, inspect upstream and downstream, show the affected links to the user, and re-verify the topology afterward. Deleting a node also removes its spec; when other nodes depend on it, `sw` refuses and lists the dependents—bypass only on the user's explicit instruction to break those edges. A node's own status is only `todo` / `shelved` / `completed` (running state is derived from cycles): `shelved` defers, `todo` redoes, and `completed` is never marked by hand on `sw-conduct`'s behalf.

### Step 5: Close Out

Check first whether to run immediately (default unless the user says "not yet"):
- **Run immediately (default)**: **read [`docs/cycle-launch.md`](docs/cycle-launch.md)** and follow its exact order—land cycle → commit → verify `sw plan` → start / hand over keys.
- **Not running now**: skip landing and launching; make the commit below and report both the SHA and the topology.

Commit:
- **"Do it now" outputs** (`docs:` / `style:` / `chore:` as appropriate).
- **The ledger never enters the project repository**: the graph (`ideas.json`), the cycles (`state.json`), the node specs and `run.md` all live under `.superworker/`, which belongs to the machine that runs the pipeline; `sw init` already wrote `/.superworker/` into the repository's `info/exclude`, so never `git add` them there (`-f` even less). For a history of the records, use the `.superworker/.git` repository.

## Query Mode

Use `sw dag` query commands (`sw dag list` sorts the unfinished nodes by urgency×importance and leaves the `completed` history out—`--all` or `--status completed` reads that history; prefer `sw dag search` to locate nodes, `sw dag info` for details, and read `spec.md` when judging content). Summarize key findings; never dump raw JSON.

## Boundaries

- **sw-route (you)**: own the graph, node `intention.md` / `spec.md`, project settings (`sw config set`), and user-approved cycle landing/launch (only opening `/sw-conduct` sessions). Never execute nodes or edit project code yourself; delegate "do it now" tasks to subagents.
- **sw-conduct**: execute nodes end-to-end (prepare → execute → on-demand review–fix → close). Never creates nodes, opens cycles, or clears a waiting cycle's gate on its own (except as a fallback when invoked directly without `sw-route`).
- Deep implementation discussions → suggest moving to `/sw-conduct` (prepare aligns requirements with code).

## Anti-patterns

Check [`./anti-patterns.md`](./anti-patterns.md) before building or landing nodes (pure queries and simple graph edits can skip).
