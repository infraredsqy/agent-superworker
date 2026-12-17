# Independent Review and Fix Loop (On-Demand Module)

> When to read: read when `sw config describe --node <id>` returns this file in its `guides:` block (effective `node_review_rounds != 0`) and the node's `method` skill does not declare skipping outer review. When `node_review_rounds = 0` or skipped by `method`, never read this file.

## Convergence Controls and Precedence Chain

- **Lookup and precedence (low to high)**: read effective values and source layers for `node_review_rounds` and `on_review_limit` from `sw config describe --node <id>`. Precedence is `project / cycle inherited default < method skill self-declaration < node explicit override` (`sw config set node_review_rounds <value> --node <id>`).
- **`node_review_rounds` semantics**:
  - **`0`**: pass-through. Skip Review and Fix after Execute and go straight to Close Out.
  - **`N` (positive integer)**: run at most `N` independent Review rounds. If Round `N` still reports `critical > 0`, run one final Fix round and **do not re-review**, then follow `on_review_limit`:
    - `stop` (default): stop and escalate to the user with the unresolved items and evidence.
    - `continue`: record unresolved items under "Known unresolved" in `run.md` and proceed with normal Close Out.
  - **`unlimited`**: repeat Review → Fix until `critical = 0`.

## Review

- Dispatch **one read-only subagent** with three items: role card `../subagent-prompts/review.md` (expand to an absolute path for the subagent) / node `<abs path to intention.md>` (omit if absent) and `<abs path to spec.md>` / supplement (criteria, read-only reference paths, cautions, and output path `.superworker/nodes/<node uuid>/review-{N}.md`).
- **Report format**: `review-{N}.md` lives directly under `.superworker/nodes/<node uuid>/` and carries actionable judgments—be as detailed as needed for Fix to act immediately.
- **Two severities**:
  - `critical`: blocks delivery (unmet `intention`, bug, violation of `spec` hard boundaries or sourced thresholds)—must reach zero (unless `node_review_rounds` cap applies `on_review_limit`).
  - `minor`: polish/edge/wording not worth another review round—fix and close without re-review.
- **Disputes**: **never dismiss a `critical` as a false positive yourself**; re-run Review once with a fresh verification prompt framing the dispute, and escalate to the user if still unresolved.
- **Neutrality (no leakage)**: never include prior findings, what Fix changed, or your evaluation in the Review prompt (reuse the Round 1 supplement verbatim). Only update the supplement if a general project boundary itself changed—never add rules targeting a specific prior finding.

## Fix

- **`critical > 0`**: dispatch a **new** Fix subagent (role card `../subagent-prompts/fix.md`, expand to an absolute path). Give three items:
  1. Path to `review-{N}.md` (never copy findings text into the prompt)
  2. Node `<abs path to intention.md>` (omit if absent) and `<abs path to spec.md>`
  3. Supplement: absolute working directory path, active guides and the kit's test-tier / fast-lane-command rules, one-line settled decisions, and output report path (`.superworker/nodes/<node uuid>/fix-{N}.md` in the main tree; concise receipt of ~dozens of lines)
  - If current round `< node_review_rounds` (or `unlimited`), return to Review.
  - If current round `== node_review_rounds`, do not re-review; apply `on_review_limit` (`stop` or `continue`).
- **`critical = 0, minor > 0`**: dispatch Fix **without returning to Review**; Fix verifies and checks off the list. Unfixable items go into the report and `run.md`'s "Known unresolved" (closed within this node, never carried to the next).
  - While the kit's Doc-sync stage is in force, Fix may run in parallel with Close Step 1 (Doc-sync) if Fix edits code only and does not change public names or interfaces; otherwise finish Fix before dispatching Doc-sync.
- **`light` nodes**: Review still runs independently and owns `critical` rulings (on dispute, re-run Review once; if still unresolved, escalate to the user); you perform Fix directly following `../subagent-prompts/fix.md` discipline and write `fix-{N}.md`.
- **Stuck-loop detection**: if the same issue resists repeated fixes, or two consecutive reviews flag the same locations, pause and check `intention.md`, `spec.md`, and project goal docs:
  - If the conflict comes from a constraint you derived yourself (budget, quota, cap): modify or drop it, log under "Autonomous decisions," and proceed.
  - If still unresolved against `spec.md` and goal docs: stop, mark "Known unresolved" with evidence and attempts, and escalate to the user.
