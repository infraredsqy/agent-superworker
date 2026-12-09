---
name: sw-cli
description: Inform the current session that the superworker (sw) CLI is available on PATH and can be invoked via shell as needed.
disable-model-invocation: true
---

# sw-cli

`sw` (the agent-superworker CLI) is installed on `PATH` in this environment to read and write the project's `.superworker/` dependency graph (DAG), cycles, configuration, and standing instructions.

- **Awareness only — no heavy workflow**: answer the user's current request directly; do not automatically start requirement routing, graph planning, or node execution ceremonies.
- **Check usage live**: run `sw --help` in the shell for all verbs, command groups, and installed plugin commands, and `sw <word> --help` for flags; do not guess commands from memory or hand-edit JSON files under `.superworker/`.
- **Windows quoting note**: `sw.cmd` strips double quotes and `|`; when an argument carries them, invoke `python -X utf8 <checkout>/tools/bin/sw.py ...` instead (find `<checkout>` via `sw version`).
- **When to escalate**: suggest `/sw-route` for full requirement alignment and graph creation, or `/sw-conduct` to run a node's full execution lifecycle.
