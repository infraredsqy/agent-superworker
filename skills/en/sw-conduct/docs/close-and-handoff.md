# Node Close, Handoff Readings, and `sw advance` Actions

> When to read this: when a `[pipeline]` session reaches Close Step 6. Manual invocations (without `[pipeline]`) skip this file.

## 1. Closing the Node (Close Step 6)

Identify `<cycle>` by matching the node ID in `sw cycle current`'s `Node:` lines; `<node>` is the ID on the call line.

```pwsh
sw handoff --form <cycle>
sw handoff <cycle> <node> completed -s "<one-line summary>" -o @<json-file-path>
sw settle <node> --json
```

- `sw handoff --form` only prints the schema; `sw handoff ... -o` only writes the handoff slip; `sw settle` reads the slip, verifies any `FORK-<short id>.json` worktree/branch was cleaned up, marks the node `completed` / `shelved`, and runs the close-time plugin seam (which may insert maintenance nodes)—it pins no new nodes, opens no sessions, and writes nothing about the line itself: a stop leaves a gate standing, and the answer's note names the move that clears it.
- For a read-only preview of where the cycle would go next, run `sw plan --after <node> --json`.
- **Non-completed outcomes**: if requirements are impossible or `spec.md` is self-contradictory, use `failed`; if you chose to stop, use `stopped`, explaining why in `-s`. `sw settle` automatically marks the node `shelved` (no manual status edit needed).

### Handoff JSON (`-o`) and Readings

- **Pass `-o @<json-file-path>` or `-o -` (via stdin)**: on Windows, the `sw.cmd` shim strips double quotes and `|` from inline JSON arguments before Python starts. Write the JSON object to a file under `.superworker/nodes/<uuid>/temp/` and pass `-o @path`, or pipe it into `-o -` (when any other argument carries shell punctuation, invoke `python -X utf8 <checkout>/tools/bin/sw.py ...` directly).
- **Follow the exact shape printed by `sw handoff --form <cycle>`**. Standard keys are `deliverable`, `acceptance`, `touched`, plus `reading` when configured. Use forward slashes in paths.
- `sw` stores the JSON as-is without validating missing keys—verify completeness yourself. Write 1–3 `acceptance` items at the level of "what would be missing if this node had not run."
- **`reading` fields**: report only slots printed by `--form` (e.g., measured full-suite seconds from Close Step 4). **Delete any unmeasured reading key entirely—never fill `0`** (missing = unknown; `0` falsely reports debt as cleared). Readings computed from external sources never appear on `--form` (check `sw doctor` for plugins and reading sources).

## 2. Advancing the Pipeline (Close Step 9)

After Close Step 7 (commit) and Step 8 (push) succeed, **the conductor itself runs** `sw advance --cycle <cycle> --json` (the host also runs it automatically at turn end; optional `--spawner <dsh|zcode|path>`; a session's model is decided at the spawner, not on this command line). Handle the returned `action`:

| `action` / Case | Handling |
|---|---|
| `dispatch` (spawned) | **Hand off and stop**: the slip is written and settled, and the next session has been spawned by `sw advance` calling the spawner. End this session immediately without waiting or running extra dispatch commands. Only if the next session never opens should someone run `sw advance --cycle <cycle>` manually |
| Maintenance nodes inserted | `sw settle` lists newly inserted maintenance nodes and their spec paths (placed ahead of the next queued node, without changing current holdings; **may insert more than one**). Commit and push as usual, then run `sw advance --cycle <cycle> --json` so normal ranking dispatches them. Each carries a `method:` line—the next session runs that skill strictly within the inserted spec's scope |
| `stop_pipeline` | Report `reason` verbatim to the user (plus `attention` if non-empty) and stop. Stop gates are derived from node/path facts (no persisted status bit): clear a checkpoint with `sw dag approve <node>` or a shelved stop with `sw dag revive <node>`, then run `sw advance --cycle <cycle>` |
| `wait` | Follow `note` / `close_with` (closing command is `sw settle <node>`); **never poll** |
| `spawn_error` / degradation marker | Spawning failed and left a broken-chain marker on disk (see [`conduct-dsh-dispatch.md`](conduct-dsh-dispatch.md)). Report honestly and hand the user the prompt path, the `/sw-conduct <node_id> [pipeline]` call line, and the marker location |

- `node_shelved` in `attention` means the node did not deliver and its downstream is paused; to redo it, run `sw dag revive <node_id>`.
- No need to inspect `sw handoff` output; from `sw settle` read only inserted nodes and `note`; from `sw plan` / `sw advance` read `action`, `note`, `close_with`, `reason`, `attention`. Never run extraneous commands or hand-edit state files.
- Spawner selection, double-dispatch guards (on refusal, check whether a session is already running for that node—never force), degradation markers, and dry-run (`DSH_CONDUCT_SPAWN_DRY_RUN=1`) details: [`conduct-dsh-dispatch.md`](conduct-dsh-dispatch.md).

## 3. `checkpoint` Pause and Resume

After `sw settle` and push on a `checkpoint` node, `sw advance` returns `stop_pipeline` without pinning new nodes because the checkpoint delivery is unapproved. Report the deliverables and record paths to the user and wait. When the user replies "continue", run in order:

```pwsh
sw dag approve <node>
sw advance --cycle <cycle> --json
```

Then end this session (records persist on disk even across sessions).
