# Node Specification Guide (`intention.md` / `spec.md` / `method:`)

> When to read this: before writing a node's `intention.md` and `spec.md`, or when creating a `method:` debt-clearing node.

## `intention.md` vs `spec.md`

Separating goals/principles from point-in-time criteria prevents agents from collapsing both layers and silently following stale criteria.

| Aspect | `intention.md` | `spec.md` |
|---|---|---|
| Answers | What is wanted, what is not, and **why** | Where changes land, boundaries, and what counts as done |
| Who may edit | **The user only** | Downstream may only refresh stale snapshot counts/lists |
| When the workspace evolves | **Stays fixed** | Counts/lists may go stale and should be updated |
| Litmus test | Still holds after new modules, pages, sections, or data files appear? | Depends on the state on disk when written |

### Writing `intention.md`

- State the goals and principles this node protects (e.g., "all state transitions are event-driven", "applies only to the real editor; the mock page stays untouched as a control").
- Describe the desired end state, not the current state on disk.
- Prose or bullets are both fine. The only hard requirement: **a reader can answer "why," not merely "what."**
- Self-check: if a sentence describes how things currently look on disk, move it to `spec.md`.
- **Why agents must never edit `intention.md`**: it is the user-approved baseline. Editing it replaces the user's requirement with the agent's own interpretation, corrupting every downstream review and acceptance check. If the codebase has shifted, criteria no longer cover the intent, or the intent itself has a contradiction, stop and present the new state alongside `intention.md` to the user.

### Writing `spec.md`

- Specify the landing point (in project vocabulary; **folders and file names are allowed, while function names, call order, and implementation steps are forbidden**), read-only reference baselines, scope boundaries, and completion criteria matched to how the work is actually judged.
- **Point to references instead of paraphrasing**: when the repo already holds a reference artifact (mock page, design, sample, external spec), name its path directly and state what is excluded (e.g., dummy data or demo code)—**do not compress a rich reference into a few abstract bullets**. Completion criteria must include **side-by-side comparison of the real output against the reference under matching conditions**, and must not flatten shape or fidelity into mechanical proxies (font size, no overflow, element presence); non-engineering tasks state output paths, quantity bands, and format/structure standards instead (while the kit's `minimal` test tier is in force, the project's defined checks decide). A project rule saying "application code must not import/reference directory X" governs runtime code, not `spec.md` pointing to X as a read-only reference.
- **State replace vs. preserve explicitly**: if an old skeleton, stylesheet, or structure should be replaced wholesale, say so directly rather than writing vague "keep as-is" clauses that trap the new work inside the old shell. When an upstream node establishes a shared contract (such as shared visual tokens or a protocol), downstream nodes must explicitly require consuming it and retiring old private definitions.
- `spec.md` inevitably captures point-in-time snapshots (module counts, file lists, section structure, current readings). Whenever writing numbers, lists, or enumerations, phrase them so downstream can tell whether they have gone stale.
- **Do not pin volatile quantities to exact point values**: for quantities that naturally fluctuate with normal edits—such as word counts, page counts, line counts, test counts, or durations—ask **does the user care about this value?** before putting it in criteria:
  - **If yes (an external hard cap or explicit budget exists)**: write a **band or one-sided cap** with its **source** (e.g., "within the spec cap," "within the user-approved word-count band," "under the fast-tier time budget"), and never write a bare point value (do **not** write "cut to X lines" or "trim to Y words"—downstream will treat a bare number as an exact equality and spin on minor deltas). Definitional invariants such as fixed protocol field lengths or enum item counts are exempt.
  - **If no**: omit it from criteria. Point-in-time snapshots (current line counts, test counts) only describe the current state on disk and get refreshed when stale, never serving as done criteria; if the intent is "minimal disruption," state a **scope boundary** (e.g., "polish wording only, do not add or remove arguments," "leave unrelated existing tests untouched") rather than a constant-count promise on side-effect metrics (such as "keep word count identical" or "keep test count unchanged").
- **Refresh without bloating**: if downstream discovers that snapshot counts/lists are stale, it updates the current values directly (visible in the node's `git diff`) without writing history notes (no "was A, now B because…").
- **A green spec does not equal met intention**: if criteria no longer cover `intention.md`, the missing piece is still a delivery defect.
- **Legacy nodes**: for older nodes without `intention.md`, treat the entire `spec.md` as read-only `intention.md`.

## Optional Section: "Out of Scope / Rejected Approaches"

Include this section **only** when the discussion genuinely rejected a specific approach: one line per item — rejected approach, brief reason, and source (user decision / existing code / hard constraint).

- Do not invent entries to fill a quota, and do not list work belonging to future nodes.
- Decisions often happen by exclusion, and exclusions are the easiest details to lose across sessions; if an approach was actually ruled out, record it.

## Debt-Clearing Nodes (`method:`)

When a node clears a batch of tracked debt, **do not hand-write debt-clearing steps**:

1. Run `sw doctor` to see installed plugins and the **method name** (the dedupe identity) each plugin declares.
2. Add a single line `method: <method_name>` in `spec.md` (exact string from `sw doctor`). This tells the conductor to run that skill directly, taking precedence over `weight` (see "Method" in [`../../sw-conduct/SKILL.md`](../../sw-conduct/SKILL.md)).
3. Color the node into the line's subgraph (`sw cycle add <cycle> <node>`, or `sw dag add <title> --cycle <cycle>` at birth; a batch file walks the same door—`sw dag add --from-file <file> --cycle <cycle>` colors the whole batch in one write, the line belonging to the call and never to a row's cell) so the line can pick it — ownership is the coloring, and a node record carries no tags.
4. State the scope (one metric or one batch of same-domain debt) and completion criterion (reading back under threshold, or all entries in the batch reaching a terminal state).
5. If `sw doctor` lists no plugin covering this debt (or the plugin is not installed), write a normal node—**never invent a method name**. Plain nodes carry no `method:` line.

## Node Landing Rules (Titles, Creation & Edges)

- **Self-describing titles**: clear without external context; no internal numbering like "Direction X" or "Part X."
- **Unique scope**: every landing point named in `spec.md` has exactly one referent in the project; resolve the ambiguity before writing.
- **Attributes and coloring**: carry the confirmed `mode` and `weight`; when a whole batch belongs to one line, add `--cycle <line>` to the same `sw dag add --from-file` call, so the graph write and the coloring land together in one transaction (a line that is not on the account refuses the batch with not one byte written).
- **Connect both sides**: intra-batch edges go in the batch file's `depends_on` via `ref` (`sw dag add --depends-on a,b,c` takes comma-separated UUIDs for a single new node); edges touching existing nodes go through `sw dag depend <node> --on <dep>`, one `--on` UUID per call. Check upstream prerequisites and downstream dependents both ways, so no unintended orphan appears.
- **Batch write files**: once `sw dag add --from-file` returns the node IDs and directories, write each `intention.md` and `spec.md` directly (never read a nonexistent file first; batch independent writes). The origin session (`sessions.discussion`, readable with `sw session show <node>`) is recorded automatically—never write it by hand.

## Pre-Write Checklist

- **Handoff test**: hand `intention.md` and `spec.md` to someone who was not in this conversation, with only the repo—can they produce what you would judge as "pass" without guessing? Anything they must guess (reference paths, target form, replace vs. preserve) is missing from `spec.md`; anything they can look up in the code (function names, line numbers, implementation steps) stays out.
- **Criterion alignment test**: if every done criterion in `spec.md` turns green, could the deliverable still obviously fail at a glance? If yes, the criteria are mechanical proxies—add the real comparison or check that matches how you actually judge it.
- **Basics**: `intention.md` states goals and principles, answers "why," and contains no current-state snapshots; `spec.md` has a unique landing point, no function names or implementation steps, and is sized to a cohesive deliverable unit; includes "Out of Scope / Rejected Approaches" only if approaches were rejected; includes `method:` and scope for debt-clearing nodes.
