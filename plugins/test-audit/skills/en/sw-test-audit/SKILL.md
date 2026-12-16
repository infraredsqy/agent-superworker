---
name: sw-test-audit
description: Audit a test suite using a strict three-tier priority—Delete garbage, Optimize runtime, then Split or demote to a slow lane—and verify with measured round-trip timings.
disable-model-invocation: true
---

# sw-test-audit

> Plugin: `test-audit` (installed and removed with the plugin).
> Caller: the user (`/sw-test-audit`, runs end-to-end) or a conductor (named by a node spec's `method:` line for maintenance-channel nodes).
> Responsibility: reduce default single-round verification wall-clock time—delete worthless tests first, optimize execution overhead second, and only split or demote heavy tests to a slow lane as a last resort when splitting is enabled.
> Dispatches subagents: yes, one layer (scan / apply); if a dispatched executor reads this file, stop and report back.

> **Hard constraints (violating any one = task failure)**
> 1. **Conductor does not read test source**: delegate scanning to subagents; the conductor works solely from high-level context and structured scan findings.
> 2. **Decide autonomously, never pause for confirmation**: never produce a to-be-confirmed checklist or stop the pipeline to ask the user; only narrow scope when the caller passes explicit constraints.
> 3. **Verify with measured timings after every change**: build passes, remaining tests pass, and report the measured wall-clock seconds of the default single-round verification command.

## Three-tier priority and policy knobs

Execute reductions in strict order so the suite is simplified at its root before any lane splitting is introduced:

1. **Tier 1: Delete** — remove tests that verify no real business invariant (see [`./garbage-patterns.md`](./garbage-patterns.md)).
   - **Class A (Hard Garbage)**: delete unconditionally—**no "covered elsewhere" gate**.
   - **Class B (Gray Area)**: governed by the active `test_audit_delete` knob—`strict` deletes them; `conservative` preserves them, lists them under "suspected low-value tests" in the wrap-up report, and allows Tiers 2–3 to optimize or demote them.
2. **Tier 2: Optimize** — eliminate unnecessary runtime overhead in kept tests without losing coverage (runner parallelism, fixture hoisting, condition-based waits instead of fixed sleeps, fewer cold subprocess spawns, removing heavyweight `deepEqual`-grade comparisons and repeated whole-page rendering; see [`./compression-criteria.md`](./compression-criteria.md)).
   - **If Tiers 1 and 2 already bring the default round-trip verification below `test_seconds_limit`, do not create new fast/slow lanes** (a repo with existing lanes may still home tests that match the project's own slow-lane criteria).
3. **Tier 3: Split or Demote** — **last resort**, enabled only when `test_audit_split = on` and either Tiers 1–2 still leave the default round-trip above the threshold or pre-existing lanes hold heavy tests matching the project's slow-lane criteria: extract millisecond pure-logic assertions into the default fast lane and move genuinely heavy environment/wait tests into a slow lane. When `test_audit_split = off`, introducing or modifying fast/slow lanes is forbidden.

Quality and compression verdicts are collected in a single scan pass:

| Quality verdict \ Runtime impact | Slows default round-trip | Does not slow default round-trip |
|---|---|---|
| **Class A (Hard Garbage)** | Delete | Delete |
| **Class B (Gray Area)** | `strict`: delete; `conservative`: optimize → (if `split=on`) split/move | `strict`: delete; `conservative`: keep & report |
| **Real business value** | Optimize → (if still over line & `split=on`) split/move | Keep |

## Entry points and scope

| Caller | Scope source |
|---|---|
| User invokes `/sw-test-audit` | Caller-supplied scope note; defaults to the entire test suite |
| Pipeline node (`method:` in `spec.md`) | Scope defined by `spec.md`; do not expand to the full repo unprompted |

Pipeline pause/continue policies are managed by `sw-conduct`.

## Execution workflow

Run `sw config --help` (and `sw --help`) for exact CLI flags.

### 1. Inspect test structure, runtime hotspots, and active policy

Before dispatching scans, read the effective policy knobs and threshold (`sw config get test_audit_delete`, `sw config get test_audit_split`, `sw config get test_seconds_limit`—pass `--node <id>` or `--cycle <id>` in pipeline context), identify the test framework, build/test commands, default single-round verification entry point (fast lane if split, otherwise full suite), and concurrency cap (`sw config get max_agents`), and **run one per-file timing/memory profile** to pinpoint the slowest or OOM-prone Top N files for prioritized scanning. Dispatch a discovery subagent if needed; the conductor never reads test source directly.

### 2. Dispatch scans

Size scan subagents to the file count: default to 1 covering the full list, splitting into batches within `max_agents` only for large suites. Each scan prompt must include:

- **Absolute paths** to [`./garbage-patterns.md`](./garbage-patterns.md) and [`./compression-criteria.md`](./compression-criteria.md)
- Pattern examples translated to the project's test framework
- Active `test_audit_delete` and `test_audit_split` values
- Target file list (marking the measured hotspot files) and the unified dual-verdict JSON schema (Class B and mixed findings must carry a one-line objective "alternative coverage / retention value" evidence note so the conductor can decide decisively)

Dispatch all scan subagents in parallel and wait for reactive wakeup—never poll.

### 3. Consolidate and decide

Group findings by file and assign each item an explicit action (`delete_entire` / `delete_partial` / `optimize` / `split` / `move` / `report_only`) following the three-tier priority and policy knobs, with concrete justification per item.

### 4. Apply and verify

Dispatch an apply subagent (default 1; split only for sweeping edits):

- **Delete**: remove specified test cases or garbage assertions; remove emptied files from the build/test configuration.
- **Optimize**: enable runner parallelism, hoist heavy fixtures (`beforeEach` → `beforeAll`), replace blind sleeps with condition/readiness polling, and consolidate redundant process launches.
- **Split / Demote** (only when `test_audit_split = on` and Tiers 1–2 still exceed the threshold, or existing lanes hold heavy tests matching the project's slow-lane criteria): extract self-contained fast assertions into the default lane and move heavy cases to the slow lane, updating both lane entry points.

**Post-deletion diff check**: Whenever full cases or large assertion blocks are removed, review `git diff` before finalizing to confirm three things—no exported function or public behavior with real business value lost its sole coverage (**Class A hard garbage such as constant locks, directory hash locks, or cross-repo coupling leaves no remaining coverage by design and is exempt**), no `describe`/`it` title or comment still describes removed assertions, and no unused imports or helper variables remain.

**Verification requirement**: verify build success and that all remaining tests pass across every active lane. Run the project's default single-round verification command (per the `code` kit guide or `sw config get test_tier`) and **measure actual wall-clock seconds**—estimating is never allowed.

- **When policy constraints prevent clearing the line**: if `test_audit_delete = conservative` and `test_audit_split = off` (or irreducible core tests) leave the measured runtime above `test_seconds_limit`, **never delete valid business tests or bypass `split = off`**. Report the measured seconds, applied optimizations, and gray-area list honestly; in a pipeline node, report `failed` as required by `spec.md` so the debt stays visible for human decision.

### 5. Wrap up

Report: deletions (full cases N / partial assertions M), optimizations applied and their effect, splits/moves (if any), emptied files removed, build and test pass status, measured wall-clock seconds for the default single-round verification (plus full suite if split), and the "suspected low-value tests" list (Class B items preserved under `conservative`).

- **Standalone run**: commit only the files modified in this pass; leave unrelated dirty files untouched.
- **Pipeline node**: do not commit—hand back the report to `sw-conduct` for close-out, commit/push, and dispatch.

## Boundaries

| Situation | Handling |
|---|---|
| Caller restricts to read-only or specific paths | Narrow scope accordingly (e.g., scan and report only) |
| Build or remaining tests fail | Report the exact failure and stop; do not guess, revert silently, or weaken assertions |
| Large-scale test architecture overhaul needed | Recommend routing a dedicated node via `/sw-route` |
| Project has no tests | Report "no test files found" and exit |

**Artifacts stay in the report**: do not persist scan outputs to the ledger; if raw output must be saved, use `.superworker/nodes/<node-uuid>/temp/` inside a node or `.tmp/` standalone.

## Anti-patterns

Check [`./anti-patterns.md`](./anti-patterns.md) before starting.
