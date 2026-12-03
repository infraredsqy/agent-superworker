# Landing a Cycle, Verification, and Launch

> When to read this: during Step 5 close-out when the user wants to **run immediately** (default unless they say "not yet"). Skip if only building/editing/querying the graph.

Landing and launching are two distinct steps: **landing writes records without opening sessions; launching opens the `/sw-conduct` sessions**. Any decision to reuse an existing cycle or create a new one must already be approved by the user in Step 3—here you only execute it.

## 1. Land the Cycle

- **Reuse an existing cycle**: color the new work into its subgraph first (`sw cycle add <line> <node…>`; `sw hold <node> --cycle <line>` colors and claims in one step), keep the cycle id, and advance or hold directly in Step 4 (`sw advance --cycle <line>`; if the line is stopped behind a gate—a checkpoint delivery, a shelved node, the pause bit, or the derived archive—clear it first: `sw dag approve <node>` / `sw dag revive <node>` / `sw cycle resume <line>`; coloring unfinished work into an archived line is itself the un-archive).
- **Open a new cycle (standard, one step: create, color, pin the ready ones)**:
  ```pwsh
  sw cycle start <slug> --title "<user's exact words>" --nodes <id1,id2,…>
  ```
  The ready nodes among `--nodes` become the opening cells, pinned in ranking order up to the line's width (`--parallel` reads the chain when left out). The call also writes the default-line pointer, so later calls without `--cycle` land on this line.
- **Open a new cycle (no pinning yet, the two-step)**:
  ```pwsh
  sw cycle create <slug> --title "<user's exact words>" --kind <code|art|doc|none>
  sw cycle add <slug> <node…>
  ```
  Then Step 4's `sw hold` pins the named node.

`--nodes` is required on `cycle start`: it is the line's first subgraph, and only nodes in that set are ever scheduled (`--kind` defaults to `code`; `none` is pure execution—type-scoped plugins are never asked on such a line). A start that cannot pin one ready node refuses and no line stands; a delivered node refuses every door. The `Node:` lines in `sw cycle current` and `STARTED:` from `sw cycle start` record which nodes the cycle holds; sessions do not open until Step 4.

## 2. Commit

Make the commit from Step 5 of `SKILL.md` (the "do it now" outputs). The records stay on this machine (or go into the `.superworker/.git` repository), never into the project repository, and launching does not wait for them.

## 3. Verify Readiness

Run:
```pwsh
sw plan --cycle <line> --json
```
(Omit `--cycle` when the default line is the one you mean—`cycle start` wrote the pointer.)

- The output must point to a dispatchable node.
- If the graph has nothing ready, go back and fix the graph; if blocked by a gate, the pause bit, or the derived archive, report the `reason` verbatim (a paused line lifts with `sw cycle resume <line>`; an archived line runs again once its unfinished work is colored back in with `sw cycle add`)—**never hand over a command that cannot run**.
- If the user named a specific node, also check `sw dag info <node_id>`: it must be `todo` with every dependency `completed`. Otherwise report its current state and wait until it is ready.

## 4. Launch

- **No specific node named (default)**:
  ```pwsh
  sw advance --json
  ```
  Pins nodes for open slots, writes their prompts (`/sw-conduct <node_id> [pipeline]`), and invokes the resolved spawner (`dsh` / `zcode`, overrideable via `--spawner` or `sw config set spawner <dsh|zcode> --cycle <line>`) to open sessions.
- **User named a specific node** ("start this node", "run it now"):
  ```pwsh
  sw hold <node_id> --cycle <line>
  sw dispatch <line>
  ```
  Pins and dispatches that exact node without ranking selection.
- **Cycle already holds another node** (`Node:` in `sw cycle current` is non-empty): **do not `sw hold` a second node** (`sw dispatch` launches every held node together). Present this to the user and let them choose which runs first.
- **`spawn_error` or degradation marker**: spawning failed so no session opened and the node remains waiting. Fall back to Step 5 and hand over the prompt path and call line honestly.

## 5. Hand Over Keys (Only When Step 4 Opened No Session)

End your report with a single copy-pasteable command:
- For a specific node: `/sw-conduct <node_id> [pipeline]`
- When the running cycle auto-picks next nodes: `/sw-conduct`

**Never omit `[pipeline]`**—without it, the session runs only that single node and stops without close-out, commit/push, or advancing to the next node. If a gate still stands or no ready node exists, do not give a launch command: name the line you landed and the gate still standing, and say the state as it is.
