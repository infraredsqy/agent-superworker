# Requirement Alignment (Read Only When Unconverged)

> Read this only when the user's requirements have not converged yet — a vague direction or scattered proposals. Skip it when prior discussion has already settled the scope, and on pure queries or simple graph edits.
> While aligning, talk with the user following [`../shared/superworker/talking.md`](../shared/superworker/talking.md).

## Step back to what is actually wanted

The user's first message is raw input—often a proposed solution ("add multi-window" might actually mean comparing two documents side by side). Step back to the underlying goal first, then work backward to what must be done.

Put three things in front of the user together:
- **Target outcome**: synthesized from the user's request, the project's goal docs, the existing DAG nodes, and the current state
- **Decisions to settle now**: scope, trade-offs, boundaries, and the relation to existing nodes
- **Explicit non-goals**: what this pass intentionally excludes (an unstated exclusion reads as an omission)

**Nothing lands in the graph before alignment is reached**, especially not on the user's first message. Details still unsettled stay open—do not guess for the user.

## Parking an unformed idea

When an **idea not yet ready to scope** shows up in the discussion, you may offer to park it: **run the command that registers a parked idea only once the user raises it or confirms it** (a light record—it never enters the graph and buys no scheduling; the command's face lives in `sw --help`). Formed ideas this pass explicitly excludes belong under "Explicit non-goals," not parked for later.
