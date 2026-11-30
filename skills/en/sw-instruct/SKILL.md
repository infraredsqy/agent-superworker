---
name: sw-instruct
description: Append a constraint to the project's instruction list for subsequent pipeline sessions (pipeline sessions only).
disable-model-invocation: true
---

# sw-instruct

> Caller: the user, inside `sw-route` / `sw-conduct` sessions only (subsequent sessions read this list explicitly via `sw instruction list` during startup).
> Responsibility: record one user constraint **verbatim** in the project instruction list.
> Dispatches subagents: no.

If invoked outside a pipeline session, inform the user and do not write to the list.

All pipeline commands go through the `sw` CLI (`sw instruction --help` prints full usage).

Copy the user's constraint **verbatim** into the list. `--scope` controls who sees the entry (it defaults to `global`—spell it out all the same, so the recorded call reads as the decision it is):

```pwsh
# global: visible from any position a session can claim -- the session says where it stands
# by naming its node on the read (`sw instruction list --node <id>`) -- until removed
sw instruction add --text "<user's verbatim text>" --scope global

# cycle: the sessions working this line's nodes see it -- each names its node on the read --
# and it goes out of sight with the line's hand: once the line holds no node, nobody reads it
sw instruction add --text "<user's verbatim text>" --scope cycle --cycle <id>
```

- **Two scopes only**: `global` and `cycle`. Constraints that apply to a single node belong in that node's `spec.md`, not here.
- **Concurrent lines**: with two lines running side by side, `--cycle <id>` has to be named; when it cannot bind, the tool refuses the call.
- **Read at start**: a working run reads the list once when it starts — what you record midway is unseen by the run already in flight, and takes effect from the next one.
- **Stop conditions do not belong here**: run-length limits (e.g. "stop after 3 nodes") are the line's own knob, written with `sw config set stop_after_nodes 3 --cycle <cycle>` (`sw config unset stop_after_nodes --cycle <cycle>` takes the count away). This only adds a stop point to that line — each node's own `mode` still speaks first (`checkpoint` stops just the same). Instruction entries never trigger stops.
- **Confirmation**: once recorded, report the entry's `id` and `scope` back to the user.
