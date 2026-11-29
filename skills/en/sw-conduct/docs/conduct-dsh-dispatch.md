# Conduct: Spawner Dispatch and Authentication

> Reference for **how `sw` opens worker sessions** (`dsh-spawn.ps1` and `zcode-spawn.ps1`), why the calls are structured this way, and how to troubleshoot or dry-run dispatch.
> For conductor operations, see [`../SKILL.md`](../SKILL.md); for state and recovery contracts, see [`./conduct-state.md`](./conduct-state.md); for explicit subgraph coloring, see [`./conduct-node-tags.md`](./conduct-node-tags.md).

## 1. Single Entry Point and Spawner Resolution

`tools/conduct/pipeline/writer.py` (`spawn_session()`) is the pipeline's **sole session-opening door**. It calls `tools/conduct/spawn/conduct_spawn.py` (the sole argv builder) to invoke the selected spawner script with the prompt file already materialized on disk.

- **Two pipeline callers**: `sw advance` (pin, materialize, spawn in one call) and `sw dispatch <cycle>` (spawn already-held cells only). `sw plan` is read-only and `sw settle` only records; neither spawns sessions.
- **Required prompt**: `-PromptFile` is mandatory—spawners only open worker sessions and exit with an error if no prompt file is supplied.
- **Skill-driven chains (`tools/conduct/spawn/chain-spawn.py`)**: A CLI wrapper routed through the same `spawn_session()` door so session notes and degradation markers stay uniform. Because skill chains place prompts outside the standard launch directory, launch-claim mutex does not prevent two concurrent calls from firing the same prompt file twice.
- **Session note capture**: On success, the spawner's final stdout line (`spawned: session <id> (...)` on DSH, `spawned: automation <id> (session <id>, ...)` on ZCode) is the single source of the new session ID, which `sw` records in the node's local run manifest (machine-local, never committed).
- **Dry-run**: Set `DSH_CONDUCT_SPAWN_DRY_RUN=1` to run the full argv/dispatch path and report the command without opening a real session. `sw dispatch --dry-run` is the other reading: it rehearses the plugin gate and prints what would open, opening nothing and writing nothing — the two switches stay distinct.

### Spawner Selection Precedence

Selection is resolved by `writer.resolve_spawner` (using `tools/conduct/spawn/host.py` for host detection), most specific wins:

1. Explicit CLI flag: `--spawner <dsh|zcode|path>` on `sw advance` / `sw dispatch`
2. Line-layer policy knob: `sw config set spawner <dsh|zcode> --cycle <cycle>` (**words only, never machine-local paths**, because cycle records are shared across machines)
3. Machine environment variable
4. Host auto-detection (falls back to `dsh` when detection cannot determine the host)

## 2. DSH Spawner (`tools/conduct/spawn/dsh-spawn.ps1`)

### Three Empirically Calibrated API Rules

1. **Slash-form endpoints**: Use `POST {base}/api/{method}` (default `base`: `http://127.0.0.1:3080`) with `workspace/create`, `session/create`, and `session/prompt`. Dot notation (`session.create`) returns `not found`.
2. **Envelope shape**: The JSON payload must carry `args` as a plain object containing the named endpoint key (`request` for all three endpoints). Read `result.value` on success; when `result.ok` is false, inspect `result.error`. Reuse the helper inside `dsh-spawn.ps1` rather than hand-crafting requests.
3. **Workspace grouping first**: Call `workspace/create` (idempotent per directory) first, then pass **only `workspaceId`** to `session/create`—never pass both `workspaceId` and `cwd` (rejected by the endpoint), and never pass `cwd` alone (the session lands under "Ungrouped" in the GUI instead of the project workspace). When given `workspaceId`, the session automatically inherits that workspace's directory as its `cwd`.

### Authentication

The `/api` endpoints use cookie authentication so the created session appears inside the user's DSH GUI. `dsh-spawn.ps1` signs a browser-session cookie (`New-BrowserSessionCookie`) using the local DSH signing key already stored in `~/.dsh/.credentials.yaml` under `client-connection/browser-session` (`secret`), matching cookies minted by `dsh web` (default lifetime `cookieMaxAgeDays`, 30 days).

- **Why launch tokens are not used**: Launch tokens rotate on every `dsh web` restart while `~/.dsh/web-run.log` is not refreshed, causing 401 failures mid-chain. The persistent signing key remains valid across restarts.

## 3. Failure Modes, Retries, and Degradation Markers

- **Never resume old sessions**: Every dispatch opens a brand-new session.
- **Retries and timeout ceiling**: `dsh-spawn.ps1` retries each of the three API calls up to three times with increasing backoff (30s per-request timeout). `conduct_spawn.py` sets `DEFAULT_TIMEOUT = 300` seconds so retries finish cleanly instead of being killed mid-backoff before a failure marker can be written.
- **Single source of truth for degradation markers (`tools/conduct/spawn/marker.py`)**: `marker.py` defines the per-cycle marker path and JSON shape; `conduct_spawn.py` passes the resolved path via `-MarkerPath` so shell spawners never hardcode `.superworker/meta/` paths.
  - On exhausted retries (or any fatal spawner failure), the spawner writes the marker; on the next successful spawn, the marker is cleared.
  - Python writes use atomic temp-file + same-volume rename with retry; the shell spawners mirror the exact shape and are pinned against `marker.py` by `conduct/tests/cases_spawn_shell.py`.
  - A present marker means the chain is broken—hand the prompt path and `/sw-conduct <node_id> [pipeline]` command to the user (see Recovery in [`./conduct-state.md`](./conduct-state.md)).
- **Troubleshooting order**:
  - `401`: check cookie signing and `~/.dsh/.credentials.yaml`
  - `404`: check slash vs. dot endpoint spelling
  - `result.ok=false`: read `result.error`
  - Session created but placed under "Ungrouped": verify `workspaceId` (not `cwd`) was passed
  - When changing auth or dispatch logic, verify end-to-end with a scratch cycle ID (session created → prompt delivered → `/sw-conduct` loaded).

## 4. ZCode Spawner (`tools/conduct/spawn/zcode-spawn.ps1`, Experimental)

On ZCode hosts, `zcode-spawn.ps1` delegates to `zcode-dispatch.py`, which inserts a row into `~/.zcode/v2/tasks-index.sqlite` (`automations` table) so ZCode's desktop cron scheduler opens the session inside the GUI task list (CLI-launched sessions never appear there).

> **Experimental best-effort path**: This path writes directly to ZCode's own task database. Any ZCode schema or field-meaning change can break it silently—validate against a temporary database with `tests/cases_zcode.py` (`ZCODE_DATA_BASE_DIR`) before modifying it.

- **Shared shell wrapper (`tools/conduct/spawn/spawn-common.ps1`)**: Both `dsh-spawn.ps1` and `zcode-spawn.ps1` share argument validation, prompt-file checks, and degradation-marker write/clear logic (including ZCode-specific failures such as missing Python). Only the host dispatch body and final `spawned:` line differ.
- **Permission mode (`mode = yolo` default)**: Unattended worker sessions would otherwise stall on the first file edit waiting for interactive approval. Tighten via `--mode` (`build` / `edit` / `plan`) or environment variable when supervised or read-only. Verify the active mode on the opened session itself rather than the queued task row.
- **Model selection**: Default model is controlled by a single constant in `zcode-dispatch.py`; `--model` overrides per call, and environment variables override the default (note that host process environment snapshots—including persisted `HKCU\Environment` values—require restarting the host after changes).
- **Sandboxed testing**: `tests/cases_zcode.py` points `ZCODE_DATA_BASE_DIR` at a temporary directory so tests verify routing, row schema, rejections, final stdout line, and markers without touching a live ZCode install or opening real sessions.
