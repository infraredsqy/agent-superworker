# Conduct: Explicit Subgraph Coloring

> Design reference for **how a line owns its work**: the `nodes` subgraph, the exclusivity gate, `unassigned`, and the line's `kind`.
> For state and advancement contracts, see [`./conduct-state.md`](./conduct-state.md); for dispatch, see [`./conduct-dsh-dispatch.md`](./conduct-dsh-dispatch.md); for instruction scope visibility across concurrent cycles, see the session launch and instruction reading section in [`./conduct-state.md`](./conduct-state.md) (instructions exist at two levels only: `global` and `cycle`).
>
> Core rule in one sentence: **Only nodes a line colors into its `nodes` subgraph are ever scheduled; one unfinished node belongs to one line at a time; work no line owns reads as `unassigned` and never runs by itself.**

## 0. Motivation

When a single DAG holds copywriting, code, and art tasks together, a pick-time filter cannot answer the questions that matter: which line owns which work, what remains unclaimed, and whether two lines might grab the same node.

Explicit coloring answers all three: each cycle carries a `nodes` set (its subgraph), and only nodes in that set are ever picked, by DAG dependency order. A node outside every line's subgraph is `unassigned`—visible on the graph, scheduled by nothing, waiting for a line to take it in.

## 1. The Line's `kind`

Each line declares one work kind: `code` (the default), `art`, `doc`, or `none`. `sw cycle start --kind` and `sw config set kind <value> --cycle <line>` write it; the value rides on the line record's own `kind` cell (never inside `policies`), and the default `code` is simply the absent key.

- `none` is pure execution: type-scoped plugins are never asked on such a line.
- The word lives on the settings chain: the read criterion and the write door are the same place (see the settings section of [`./conduct-state.md`](./conduct-state.md)).

## 2. The Doors of Ownership

A node enters a line's subgraph only through these doors, and every one of them passes the same exclusivity gate (next section):

- **`sw cycle start <slug> --title "…" --nodes <id1,id2,…>`**: creates the line, colors the named nodes in, and pins the ready ones (ready = `todo`, every dependency delivered, held by no other line), in ranking order up to the line's width. `--nodes` is required: ownership is explicit from birth. A start that cannot pin one ready node refuses—no line stands and no pointer is written; a delivered node is refused the same way. The call also writes the default-line pointer (`current`).
- **`sw cycle create <slug>`**: creates the line and colors nothing in—the first step of the two-step, with `cycle add` taking the work in afterwards.
- **`sw cycle add <line> <node…>`**: colors nodes into the line without claiming them—how an `unassigned` node is taken in. The whole batch is one write: every id is judged first, and one refusal colors nothing. Coloring unfinished work into an archived line is itself the un-archive.
- **`sw hold <node…> --cycle <line>`**: colors and claims in one write. A claim is a claim on work, so the claimed node joins the subgraph right here—held and owned never come apart.
- **`sw dag add <title> --cycle <line>`**: birth coloring on the graph—a fresh node joins the line's subgraph the moment it lands. Two serial writes: the graph first, then the coloring; a refused coloring (an unknown line, or the gate refusing) leaves the node on the graph reading `unassigned`, waiting for `cycle add`. A node added without the flag lands `unassigned` too. A batch file walks the same door: `sw dag add --from-file <file> --cycle <line>` colors the whole batch into that line in one write—the line belongs to the call, never to a row's cell.
- **Nodes a plugin inserts** land colored into the asking line's subgraph at the moment they land (the close's insertion path; half-landed insertions included).

## 3. The Exclusivity Gate

One **unfinished** node belongs to one line at a time—counted by subgraph and by claim alike. `cycle add` and `hold` refuse a node another line colors or holds, naming that line; `cycle start` passes the same gate before the line exists. A delivered node is refused at every door: it is history, and coloring or claiming it would strand a cell no session may run.

Re-claiming an id the line already holds is the restart reading, and the gate lets it through; coloring unfinished work into an archived line is the explicit un-archive, and the gate lets that through too.

## 4. What Coloring Touches, and What It Leaves Alone

- **In-flight nodes are unaffected**: once a line claims a node, it finishes and closes normally, whatever else changes.
- **Dependencies and statuses are untouched**: being outside a subgraph is its own reading. An `unassigned` node stays `todo`, keeps its edges, and its readiness still computes—only no line will pick it. "Not picked this round" and "something is wrong with it" are several steps apart.
- **Ranking is computed once**: scores are still computed over the entire graph (the ranking has exactly one implementation, the graph's); the subgraph only drops rows. The top node within a subgraph follows the exact same ranking as the full graph.

## 5. `unassigned`

A node is `unassigned` while it is unfinished, no line colors it in, and no line holds it. This is a derived reading—no such word lands on disk, and `dag list` / `dag info` name it. The engine never auto-schedules `unassigned` work—there is no background collector line. Taking it in is a human decision with one road: `cycle add` (birth coloring is the other door, `sw dag add --cycle`).

## 6. The Stops When the Subgraph Has Nothing Ready

If the line's own subgraph has ready nodes, it picks the top-ranked one. When it has none, the stop `reason` says which of the four cases this is:

- **Empty subgraph**: this line's subgraph has no nodes colored in yet. The `reason` says so honestly—a line that never colored anything is one case, a legacy line that walked steps without coloring is the other—and names the two coloring doors: `sw cycle add <line> <node…>` or `sw dag add <title> --cycle <line>`.
- **Waiting on dependencies**: the subgraph still holds unfinished nodes whose dependencies have not delivered—the reason names them.
- **Held elsewhere**: a ready node of this subgraph is in another line's hand (a hand-built or legacy state; live coloring gates prevent it)—the reason names that line.
- **Archived (milestone)**: the whole subgraph is delivered and the hand is empty. Archived lines refuse new work until nodes are colored back in; coloring is the explicit un-archive.

Stopping returns the decision to the user: this line's work is done, and whether or when to feed it more is a human decision.

## 7. Legacy Records (the Compatibility Floor)

The read side is tolerant of every old shape, and the write side has exactly one:

- A legacy line record without a `nodes` key reads as an empty subgraph; an empty hand with every walked node delivered reads as archived (the smooth reading of a pre-coloring record), and a line that never colored or walked anything does not.
- When `dag rm` takes a node off the graph, the line account is tidied with it: every subgraph that colored it loses it, every hand holding it lets go, and every `path` step naming it is dropped—removed means never walked. A line whose only evidence of work was such a step therefore reads as "nothing finished to archive" rather than archived—what is gone is gone from the account too.
- Old keys `tags` / `status` are skipped as unknown—never migrated, never refused.
- A legacy bare-string `holding` shape reads as `since: null`.
- The node record's `inserted_by` cell is where an insertion's identity lands: the graph writer puts it there when a plugin's node is born (a person-added node carries no such cell).
