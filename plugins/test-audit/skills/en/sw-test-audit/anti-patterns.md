# sw-test-audit Anti-Patterns

Review before starting. Full rules live in [`./SKILL.md`](./SKILL.md), [`./garbage-patterns.md`](./garbage-patterns.md), and [`./compression-criteria.md`](./compression-criteria.md); this page lists symptoms and correction signals only.

## `test-audit-conductor-reads-code` · Conductor reads test source directly

**Symptom**: the conductor opens test source files directly with `read_file`.
**Correction signal**: the conductor already read source code that a subagent was supposed to scan.

## `test-audit-only-shuffles-lanes` · Shuffling lanes without deleting garbage or optimizing

**Symptom**: scan finds Class A hard garbage or obvious serialization / `beforeEach` cold starts / fixed sleeps, yet the pass only moves tests to a slow lane.
**Correction signal**: the report is full of `move` actions with no `optimize` or Class A deletions.

## `test-audit-keeps-garbage-for-coverage` · Preserving Class A garbage under a coverage excuse

**Symptom**: refusing to delete `constant-or-enum-bound`, `trivial-init`, or `field-roundtrip` because "no other test checks that constant or default".
**Correction signal**: a Class A item was kept by invoking a coverage gate.

## `test-audit-splits-when-disabled` · Splitting lanes when `test_audit_split = off` or unnecessary

**Symptom**: creating slow-lane tags or scripts even though `test_audit_split = off`, or after Tiers 1–2 already brought runtime under the limit.
**Correction signal**: lane-splitting configuration introduced when forbidden or already below threshold.

## `test-audit-trades-coverage-for-time` · Deleting valid business tests for speed

**Symptom**: deleting slow tests that verify real business invariants (`quality.class = none`, or deleting Class B under `conservative`).
**Correction signal**: a deleted item had `quality.class = none`, or a Class B item was deleted under `conservative`.

## `test-audit-ships-without-verifying` · Closing without measured verification

**Symptom**: finishing edits without building, running remaining tests, or measuring actual wall-clock seconds.
**Correction signal**: the wrap-up report lacks build status or measured default round-trip seconds.

## `test-audit-deletes-a-whole-mixed-case` · Deleting an entire mixed test case

**Symptom**: deleting an entire test case when only some of its assertions are garbage.
**Correction signal**: a whole case was deleted despite containing assertions on real business invariants.

## `test-audit-empties-a-file-without-the-build` · Emptying a file without updating the build

**Symptom**: leaving an emptied test file referenced in `CMakeLists.txt`, `Cargo.toml`, `package.json`, or test manifests.
**Correction signal**: an empty test file remains registered in the build or test runner.

## `test-audit-moves-one-lane-only` · Moving out of the fast lane without updating the slow lane

**Symptom**: removing a test from the fast lane under `split = on` without wiring it into the slow-lane command/manifest or running it.
**Correction signal**: moved tests disappear from both lanes or lack post-move slow-lane verification.

## `test-audit-scanner-decides` · Scan subagent issues deletion verdicts

**Symptom**: scan output says "recommend deleting" instead of reporting pattern/compression facts.
**Correction signal**: structured scan JSON contains final action verdicts instead of objective findings.

## `test-audit-asks-the-human` · Pushing decisions back to the user

**Symptom**: pausing or writing "please confirm which tests to delete" in the report.
**Correction signal**: an autonomous audit report contains confirmation prompts.
