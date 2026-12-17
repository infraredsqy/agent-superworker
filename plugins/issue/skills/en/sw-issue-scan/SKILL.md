---
name: sw-issue-scan
description: Scan project code for untracked quality debt, record findings in the issue pool, and verify whether existing entries still exist.
disable-model-invocation: true
---

# sw-issue-scan

> Plugin: `issue` (installed and removed with the plugin).
> Caller: the user (`/sw-issue-scan`) or a conductor (named by a pipeline node spec's `method: ` line).
> Responsibility: scan code for new debt and check liveness of existing entries; pool updates only.
> Dispatches subagents: yes, one layer (scan); if a dispatched executor reads this file, stop and report back.

Scanning **fixes no code, holds no user discussion, and makes no `decision` rulings**—new entries always stay `unknown` for `/sw-issue-discuss` to triage later (decisions made at scan time go stale before repair).

Pool commands and conventions live in [`../sw-issue-repair/pool.md`](../sw-issue-repair/pool.md). Run `sw issue --help` (and `sw issue <verb> --help`) for exact flags.

## Inputs before dispatch

Before dispatching scan subagents, establish the project's module boundaries, architecture conventions, and code scope, and run `sw issue status` for the counts plus `sw issue list` for the **active entry list** (unsettled entries only by default), for liveness checks.

## Dispatch scans

Partition the scan by **module × dimension** (using subagents with write tools, since findings are written to disk), with each scan slice covering one target. Dimensions: duplicated code, boundary/responsibility violations, and structural issues. When there are only one or two modules, merge dimensions at your discretion.

Cap concurrent subagents at `sw config get max_agents`: **a single subagent may carry multiple scan slices**, so combine or batch slices accordingly.

Every prompt must provide:

- Absolute path to the role card: `~/.zcode/skills/sw-issue-scan/scan.md` (defines role, output schema, and prohibitions)
- Project architecture conventions and assigned file list (covering all slices assigned to that subagent)
- Active entry list (for liveness verification)
- Output path: `.superworker/meta/scan/<module-slug>.json` (one file per slice if a subagent carries multiple slices)

Wait until the full batch finishes before merging.

## Merge into the pool

1. Read all `.superworker/meta/scan/*.json` files.
2. **Deduplicate and merge**: if two findings share overlapping `files` **and** (overlapping `functions` or semantically equivalent `description`), merge them into one—keep the more detailed description and union their `files` and `functions`. **Strip any volatile line numbers from `description` and `suggestion`** (locate by file, symbol/function name, and semantics only).
3. **Batch insert**: run `sw issue add --from-file <merged>.json --auto-id` (JSON array format in [`../sw-issue-repair/pool.md`](../sw-issue-repair/pool.md) under "Batching"; do not call `sw issue add` one by one). For multi-file issues requiring new component design, include `"plan_path": ".superworker/issues/specs/<id>.md"` on the batch object (or pass `--plan-path` on single add).
4. **Liveness check**: aggregate `alive_ids` from all scan summaries → run `sw issue mark <id1> <id2> ...` (increments `check_count` and reports `candidates`; **never changes status**). Only resolve an entry individually via `sw issue resolve <id> --reason "<evidence>"` when a scan explicitly reports it could not be located across all three location layers; newly added entries missing from `alive_ids` is expected.
5. Delete temporary files under `.superworker/meta/scan/`.
6. Report: N new entries (broken down by severity), liveness check results, and the `candidates` list.

## Boundaries

- **User or conductor only**: this skill dispatches subagents.
- No code fixes, no spec edits, and no DAG node creation—prioritization belongs to the DAG.
- If you encounter a new feature that belongs in the DAG, note it in the report for the user; let `/sw-route` create the node.
- Log large-scale refactor signals as separate entries per the threshold in [`../sw-issue-repair/pool.md`](../sw-issue-repair/pool.md).

## Anti-patterns

Check [`./anti-patterns.md`](./anti-patterns.md) before starting.
