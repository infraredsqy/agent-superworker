# Optimization and Compression Criteria

> Used by scan subagents alongside [`./garbage-patterns.md`](./garbage-patterns.md). This document answers one question: **how to pull the measured wall-clock runtime of the default single-round verification command back under the threshold**.

## Identifying round-trip bottlenecks

A test or file slows the default round-trip verification if any of the following hold:

1. **High per-case system overhead in the default lane**: repeatedly spawning child processes, starting/stopping local servers or databases per test, waiting on fixed wall-clock `sleep` calls, loading heavy models, or making real network calls.
2. **Artificial serialization**: independent tests running serially without runner parallelism, or expensive setup repeated in `beforeEach` instead of shared once per suite.
3. **Matches project slow-lane criteria** or accounts for a disproportionate share of default verification runtime.

## Optimization first (zero coverage loss)

Before splitting or moving any valid test, **prioritize these runtime optimizations**:

1. **Enable or tune runner parallelism**: check test runner configuration (Vitest, Jest, pytest-xdist, CTest `-j`, etc.) and enable file- or worker-level parallelism wherever tests are isolated.
2. **Hoist heavy fixtures**: move read-only or safely resettable setup (schema creation, read-only config loading, shared local/mock servers) from `beforeEach` to `beforeAll` or suite-level fixtures.
3. **Replace blind `sleep` calls**: replace fixed `setTimeout` / `sleep` delays with event listeners, bounded condition/readiness polling, or injected fake timers.
4. **Consolidate redundant subprocess spawns**: share a single process invocation across assertions checking the same CLI output or build artifact.
5. **Eliminate heavyweight comparisons and repeated heavy rendering**: replace `deepEqual`-grade comparisons over large buffers, strings, or whole documents with digest or shallow equality checks (a failed deep comparison builds a full diff and can OOM), and stop re-rendering whole pages or reloading the full build bundle in unit tests.

> If **Tier 1 (Deletion) + Tier 2 (Optimization)** already bring the default single-round verification below `test_seconds_limit`, **do not create new fast/slow lanes**; in a repo that already has lanes, only home tests that match that project's own slow-lane criteria.

## Last resort: split or demote (gated by `test_audit_split`)

Only when `test_audit_split = on`, and either of the following holds:

- The default round-trip still exceeds `test_seconds_limit` after deletion and optimization; or
- The project **already has explicit fast/slow lanes** and heavy tests matching that project's own slow-lane criteria (real subprocesses, full bundle loads, heavyweight rendering) are sitting in the fast lane.

- **Prefer splitting over moving whole cases**: heavy tests often mix millisecond pure-logic assertions with real-environment/wait assertions. Extract self-contained pure-logic assertions (with zero dependency on slow-lane side effects) into the default fast lane and keep the heavy portion in the slow lane.
- **Lane demotion**: use the project's existing mechanism (`slow` tags, separate slow-lane script/directory) to move irreducible heavy tests out of the default round-trip command, updating both lane manifests. If no split exists yet, establish a minimal fast/slow split only when runtime remains over the line under `test_audit_split = on`, and measure both.
- **When `test_audit_split = off`**: creating or modifying fast/slow lanes is forbidden; `compression.action` must not be `move` or `split` (use `optimize` or `none` only).

## Prohibitions

- **Never trade valid business coverage for time**: never delete valuable tests to reduce runtime.
- **Never skip optimization and jump to moving**: if parallelism, fixture hoisting, or removing fixed sleeps can fix the runtime, do not hide the slowness in a slow lane.
- **Never move slow assertions into the fast lane**: only millisecond, self-contained assertions belong in the fast lane.

## Unified return schema

Merged with `garbage-patterns.md` into one JSON payload per finding:

```json
{
  "file": "tests/test_example.ts",
  "findings": [
    {
      "test_name": "validates port parsing and starts local server",
      "quality": { "class": "none", "type": "none", "line_start": 15, "line_end": 42, "judgment": "none" },
      "compression": {
        "slows_round_trip": true,
        "reason": "beforeEach cold-starts child process and sleeps 800ms",
        "optimizations": ["Hoist read-only server startup from beforeEach to beforeAll", "Replace fixed sleep with port-readiness poll"],
        "splittable": [
          { "what": "Pure-logic port parsing assertions", "lines": "18-25" }
        ],
        "action": "optimize"
      }
    }
  ]
}
```

- `compression.action`: `optimize` (preferred) / `split` (when `split=on`) / `move` (when `split=on` and unsplittable) / `none`
- **The conductor decides final actions** using the three-tier priority and policy knobs; scan subagents report facts and optimization options only.
