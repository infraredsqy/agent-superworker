# Garbage Test Patterns

> Used by scan subagents alongside [`./compression-criteria.md`](./compression-criteria.md); the conductor does not read this file.

Low-value tests are partitioned into **Class A (Hard Garbage)**—always safe and desirable to delete—and **Class B (Gray Area)**—context-dependent tests governed by `test_audit_delete`.

## Class A: Hard Garbage (delete unconditionally, no coverage gate)

Class A tests lock language guarantees, literal constants, or internal mock wiring. When production code evolves legitimately, they produce pure maintenance noise. **Any Class A match qualifies for deletion—never preserve one on the excuse that nothing else asserts that constant or default.**

| # | Pattern | Description | Typical examples |
|---|---|---|---|
| A1 | `constant-or-enum-bound` | Asserts a constant, limit, or enum member equals a hardcoded literal | `expect(MAX_RETRY).toBe(3)`, `REQUIRE(static_cast<int>(Enum::A) == 0)` |
| A2 | `hardcoded-count` | Asserts the fixed length of a collection, export list, or method table rather than a contract | `expect(methods.length).toBe(10)`, `REQUIRE(result.size() == 36)` |
| A3 | `trivial-init` | Verifies only the language- or framework-guaranteed default initial value | `expect(obj.count).toBe(0)`, `assert(field is None)` |
| A4 | `field-roundtrip` | Assigns or passes a value and immediately reads it back with no transformation | `obj.name = "foo"; expect(obj.name).toBe("foo")` |
| A5 | `container-op` | Tests basic add/remove/size behavior of standard library containers | `arr.push(x); expect(arr.length).toBe(1)`, `map.erase(k); REQUIRE(map.empty())` |
| A6 | `pure-mock-wiring` | Asserts only mock call counts or invocation order without verifying any observable output or state | `expect(spy).toHaveBeenCalledTimes(2)` with no behavioral assertion |
| A7 | `trivial-error` | Asserts only a fixed error code for obviously invalid/empty input with no state-recovery or boundary check | `REQUIRE(func(bad) == -1)` |
| A8 | `artifact-or-dir-hash-lock` | Locks a directory tree, doc snapshot, or build artifact to a semantic-free hash or whole-body byte comparison (not a persistence roundtrip) | Hardcoding a hash of the `.superworker/` tree, so any legitimate doc edit or rebuild turns the test red |
| A9 | `external-checkout-coupling` | Hardcodes a dependency on a sibling checkout's path or another local repo's mutable build output | Byte- or sha256-comparing against a sibling repo's `dist/` — one rebuild over there breaks this test (delete it, or replace it with a self-contained manifest check) |

## Class B: Gray Area (governed by `test_audit_delete`)

Class B tests touch real code paths but suffer from low signal-to-noise ratio, high refactor fragility, or heavy duplication.

| # | Pattern | Description | Typical examples |
|---|---|---|---|
| B1 | `brittle-ui-snapshot` | UI layout, pixel-bounds, CSS class, or verbatim copy snapshot assertions unrelated to business invariants | Asserting DOM pixel coordinates, element overflow bounds, or full-prose snapshots |
| B2 | `combinatorial-bloat` | Large grids of near-identical parameter combinations exercising the same branch with negligible marginal value | 30 separate slow test cases running 30 similar valid strings through one validator |
| B3 | `redundant-coverage` | Duplicates the exact same happy path already covered end-to-end with no extra edge case | Spinning up a separate isolated environment to re-test a path already verified in an integration suite |

**Class B rules and coverage checks**:

- **Check alternative coverage only for `B2` / `B3` (duplicate business cases)**: search sibling tests and integration suites before marking for deletion; if it is the sole coverage of that business path, preserve it.
- **`B1` (brittle UI/layout/snapshot) requires no business coverage check** and follows `test_audit_delete` directly:
  - `test_audit_delete = strict`: mark for deletion (`entire` or `partial`).
  - `test_audit_delete = conservative`: mark `quality.judgment: "gray"`, **do not delete**, list under "suspected low-value tests" in the report, and allow Tier 2/3 optimization or slow-lane demotion.

## Deletion granularity

- Entire `TEST_CASE` / `it(...)` matches deletable patterns → `judgment: "entire"` (delete whole case).
- Mixed case (some assertions are garbage, others verify real invariants) → `judgment: "partial"` (delete only the garbage assertion lines).
- All tests in a file removed → remove the emptied file from the build system / test manifest as well.

## Safety exceptions (never delete)

The following verify real business invariants and are **not** garbage:

- Fields explicitly initialized to non-default business values or cross-layer config default contracts
- Boundary behavior (empty-collection queries not crashing, negative index clamping, concurrency guards)
- Real serialization/persistence roundtrips (encode/write then decode/read back and verify semantic fidelity)
- State-machine transition validity and side-effect invariants
- Pass-through counters on real I/O (filesystem, network, database) that guard cache hits or prevent N+1 redundant read/write regressions (not A6 `pure-mock-wiring`)

## Return schema (`quality` object)

Merged with [`./compression-criteria.md`](./compression-criteria.md) into one JSON payload per finding:

```json
"quality": {
  "class": "A",
  "type": "constant-or-enum-bound",
  "line_start": 15,
  "line_end": 22,
  "judgment": "entire"
}
```

- `class`: `A` (hard garbage) / `B` (gray area) / `none` (real business value)
- `judgment`: `entire` / `partial` / `gray` (Class B preserved under `conservative`) / `none`
