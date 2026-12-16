# Code Engineering Kit (On-Demand Module)

> When to read: read by `sw-conduct` when `sw config describe --node <id>` returns this file in its `guides:` block (effective `code = on`), and referenced by `sw-route` when configuring `test_tier` or running a "do it now" doc sync. When `code = off`, never read this file.

## Knobs

All three knobs of the code-engineering kit take four layers (`node → cycle → project → global`); read effective values and source layers via `sw config describe --node <id>` (or `sw config get <key> --node <id>` when querying individually):

- **`code`** (`on` / `off`): mounts or silences the code-engineering kit; when `off`, every plugin declaring `requires: ["code"]` (`file-split`, `test-audit`, `issue`; inspect via `sw doctor`) stays silent.
- **`test_tier`** (`full` / `minimal`): controls test authoring and per-round/close verification depth.
- **`doc_sync`** (`on` / `off`): controls whether close-out dispatches documentation sync.

## Test Tier and Verification (`test_tier`)

Read `test_tier` and `doc_sync` via `sw config describe --node <id>` during Prepare and pass them in dispatch supplements to Execute / Review / Fix (follow them yourself on `light` nodes).

| Aspect | `full` | `minimal` |
|---|---|---|
| Writing tests | Add tests for new logic, **locking invariants only** (never formulas, snapshots, or implementation details) | **None by default**; add only to block silent failures, stating which silent failure it guards |
| What stays | Full suite; excess duration triggers maintenance nodes | Numeric/precision cross-checks, cross-source structural consistency, rare paths |
| Per-round check | Fast lane (tests covering touched files) | Project-defined checks / probes / smoke run |
| Review on missing tests | Missing required test → finding | Missing ordinary test ignored; missing silent-failure guard → finding |

- **Two lanes and Close Out Step 4**: fast lane every round, full run by the conductor at Close Out Step 4 (defined by project docs; never build a test suite for `minimal`). If the fast lane becomes too slow, address it via the test-hygiene plugin (`sw doctor` lists the plugin and method) rather than skipping or over-running the full suite. Reports must include exact commands and counts, and `full` tier must include **actual measured wall-clock seconds of the default single-round verification command** (fast lane if split, otherwise full suite)—without evidence, treat as unrun.
- If neither `spec.md` nor project docs specify verification commands, stop and ask the user to add them via `sw-route`.
- If the project is `minimal` while a cycle configures a reading requiring full-suite timing, report the conflict with the disable command: `sw config unset <knob_name> --cycle <cycle>` (get `<knob_name>` from `sw doctor`'s plugin list; slot names are rejected).

## Subagent Code Verification Supplement

When `code = on`, fold these rules into the Execute / Review / Fix supplement:

- **Per-round checks (Execute / Fix)**: run **this project's fast-lane command** (from project docs, never copied from other projects) plus tests covering the files touched in this round; under `minimal`, run the project's defined checks or probes. Full-suite verification at node close belongs to the conductor—subagents do not run it.
- **Parallel file-group edits**: edit only the assigned file group; do not build, run tests, or commit—leave that to the subsequent serial integration check.
- **Test discipline**: follow the `full` / `minimal` test-writing rules above; **never weaken assertions or drop tests to bypass failures**. Commands that start services or spawn processes must avoid opening console or popup windows, write temp output to the OS temp directory, and use test ports.
- **Report item 2**: Execute lists added tests (write "none" under `minimal` if none added).

## Documentation Sync (`doc_sync`)

- **`doc_sync = on`**: at Close Out Step 1, dispatch a Doc-sync subagent using the sibling role card [`./doc-sync.md`](./doc-sync.md) (expand it to an absolute path for the subagent; `sw config describe`'s `guides:` block does not carry it — that block names only the runbooks this session follows, and the card travels with the session the close dispatches), **in the working tree** (worktree for `fork`, main tree for `off`), in parallel with writing `run.md`. May also run in parallel with a `minor`-only Fix if Fix edits code only and does not change public names or interfaces.
- **`doc_sync = off`**: skip documentation sync and proceed directly to writing `run.md`.
