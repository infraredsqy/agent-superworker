# Issue Pool (Shared Conventions)

> Shared by `sw-issue-scan`, `sw-issue-discuss`, and `sw-issue-repair`. Refer to `sw issue --help` for CLI flags; this page defines conventions only.

The issue pool lives in `.superworker/issues/` as a unified quality-debt backlog. `source` records origin only: `scan` (code scan), `manual` (user-logged), or `conduct` (discovered during execution).

## Tool access only

Check `sw issue --help` (and `sw issue <verb> --help`) before operating on the pool.

- **All reads and writes must go through the `sw issue` command**. **Never read `.superworker/issues/issues.json` directly**—it is large, wastes context, and bypasses the tool's counting conventions.
- **Ask the verb that answers the question**: `sw issue status` for counts (it prints no rows), `sw issue by_module` for `{module: {count, weight}}` sorted heaviest first, `sw issue top` for what to pick up next, `sw issue open-plan <id>` for a linked spec path, and `sw issue export_plan <id1> <id2> ...` to assemble a plan. `sw issue list` is the row-by-row read—one line per row under a status heading, opening on unsettled entries; settled ones stay in the pool as dedup memory, and `--all` prints them all under their own headings. `--verbose` answers the whole records as JSON.

## Batching

Match the command's own arity instead of inventing flags:

- **Batch insert**: `sw issue add --from-file <file>.json [--auto-id]` — expects a **JSON array of objects** (`--auto-id` generates kebab-case IDs for entries without `id`). Single insert requires `--id <id>`. Any malformed entry (missing `id` without `--auto-id`, invalid `severity` or `decision`, non-list `files` or `functions`) rejects the entire batch atomically before writing; IDs already in the pool are skipped with a warning.
- **Multi-ID commands**: `sw issue mark <id1> <id2> ...` and `sw issue export_plan <id1> <id2> ...` natively accept multiple IDs (`mark` reports unknown IDs in `unknown_ids` without failing the rest).
- **Single-ID commands**: `sw issue update <id>`, `sw issue resolve <id>`, `sw issue reject <id> --reason "..."`, `sw issue acknowledge <id>`, and `sw issue remove <id>` each take a **single `<id>`**—call once per entry when updating or settling multiple items.

Place temporary batch JSON files in `.superworker/meta/batch/` and delete them once imported.

## Field and metric conventions

- **Status**: `open`, `acknowledged`, and `resolving` are **actionable**; `resolved` and `rejected` are not.
- **`decision`**:
  - `autofix`: ready for autonomous repair. **Any entry whose decision is already settled with a written solution is `autofix`**, even if it belongs to another node or cycle.
  - `external`: requires a user trade-off decision.
  - `unknown`: not yet triaged (default on insert).
- **Weighted sum**: computed by `sw issue weight` over actionable entries where `decision != external`, weighted by severity. **Authoritative weights live solely in `SEVERITY_WEIGHTS` (`plugins/issue/tools/storage.py`)** and are not duplicated here. Both `unknown` and `autofix` count toward the weight; reclassifying to `external` excludes the entry.
- **Severity**:
  - **P0**: duplicated logic carrying bug risk, or defects on a business-critical path.
  - **P1**: boundary/responsibility violations blocking iteration (business logic in UI, logic layer touching DOM, cross-layer coupling).
  - **P2**: structural improvements boosting velocity (extractable repeated patterns, scattered config, single feature requiring 3+ files).
  - **P3**: hygiene (naming, stale comments, dead code, formatting).
- **Large refactors as standalone entries**: refactor signals touching ≥3 files and changing inter-module dependencies get their own entry, with a recommendation to schedule them as a DAG node via `/sw-route`. Keep only the debt and criteria in the pool—do not expand the refactor plan here.
- **Deduplicate before inserting**: search the pool with `sw issue search "<pattern>"` before adding a new finding, and merge duplicates so the same debt is never tracked twice.
