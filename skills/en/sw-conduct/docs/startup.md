# Manual Startup and Cycle Selection

> When to read this: when invoked manually as `/sw-conduct` (no node argument), `/sw-conduct status`, or with a direct user request—not via `[pipeline]` dispatch.

Run `sw cycle list` first, then route by input and state:

| Input & State | Action |
|---|---|
| `/sw-conduct status` | Run `sw cycle list` + `sw cycle current`; report status only, do not advance |
| `/sw-conduct`, exactly 1 `running` cycle | Run `sw advance --json` to continue |
| `/sw-conduct`, multiple `running` cycles, no default line written | Bare `sw advance` answers `ask_user` with the candidate list; present candidates to the user and run `sw advance --cycle <cycle_id> --json` for their choice (a pointed line answers a bare call by itself—`cycle start` writes the pointer) |
| `/sw-conduct`, cycles exist but none `running` | List candidates for the user to choose (never pick for them), then run `sw advance --cycle <id> --json` directly (a waiting line stands behind a stop gate—a checkpoint delivery or a shelved node: run `sw dag approve <node_id>` / `sw dag revive <node_id>` first; a paused line lifts with `sw cycle resume <cycle_id>`; an archived line carries on once its unfinished work is colored back in with `sw cycle add`) |
| `/sw-conduct`, no cycle yet | Follow "Start-up" below |
| User states a task directly, no cycle yet | Follow "Start-up" below with `--title` set to the user's exact words |

## Start-up (No Cycle Yet)

Prerequisite: the graph must have at least one ready node. If the graph is empty, stop and ask the user to design the graph via `/sw-route` first.

```pwsh
sw cycle start <slug> --title "<user's exact words>" --nodes <id1,id2,…>
sw advance --json
```

- Multiple cycles can be created concurrently without any status lock; bare `sw advance` requires `--cycle <id>` when several lines hold nodes and no pointer is written.
- `--nodes` is **required**: it is the line's first subgraph, and only nodes in that set are ever scheduled. The ready ones among them are pinned in ranking order (`--kind` defaults to `code`; `--parallel` reads the chain when left out). A start that cannot pin one ready node refuses and no line stands. `--title` takes only the user's exact words (used as the cycle name, never injected into prompts).

## Stopping After `sw advance`

`sw advance` pins top-ranked ready nodes up to `parallel`, writes their prompts and run docs, and invokes the resolved spawner (`dsh` / `zcode`, selectable via `--spawner` or `sw config set spawner <dsh|zcode> --cycle <cycle>`):
- **Spawn succeeded**: the spawner opened the next session(s); end this session here—**do not wait**.
- **Spawn failed (`spawn_error` or degradation marker)**: report honestly and hand the user the prompt paths, `[pipeline]` call lines, and degradation marker location (see [`conduct-dsh-dispatch.md`](conduct-dsh-dispatch.md)), then stop.

Before stopping, tell the user how far the cycle will run (for full auto: "Full auto is active; this cycle will keep running until no ready nodes remain, or this line stands behind a gate.").

> Stop boundaries are derived live from node `mode` (e.g., `checkpoint`), `when_shelved`, the pause bit, and the derived archive. When a stop gate applies, `sw advance` returns `stop_pipeline` without pinning new nodes; clear the gate and run `sw advance --cycle <cycle>` to resume (see [`conduct-state.md`](conduct-state.md)).
