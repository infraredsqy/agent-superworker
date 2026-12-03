"""The core mechanism that puts one node into the graph: mint it, text it, wire it.

**An insertion is a graph edit and nothing else.** It creates the node, writes its `spec.md`, and
hangs it into the graph. No session is opened, no prompt file is written, and the line's hand is not
moved: which node runs next -- this one or another -- is decided one step later, at the dispatch, by
the same picking rules every other node goes through (`_pick_next` and the ranking it reads). Nothing
here holds a shared decision, so two sources never have to know about each other: each lands its own
node, and the ranking is what orders them.

**A source declares, this file does.** A source says what node it wants (title, dedupe identity,
spec text) and where it goes (`after` / `before`); this file is the one implementation of the three
steps that turn that into a node:

  1. **the uuid** -- `dag-manage add` mints it, and it is printed on that command's stdout and
     nowhere else, so `read_new_node_id` goes through `seam.capture` (`run` throws stdout away);
  2. **the spec** -- `write_spec` puts the generated text where `nodes.node_spec_path` says, because
     the session that will read it boots long after this edit (`plan()` must stay a pure reader);
  3. **the edges** -- `depend` / `undepend`, in the one order the graph tool accepts.

Second source: declare, and call `insert()` / `mint()`. There is nothing to re-implement.

**The uuid is not known when the package is built**, so the package is written against the
`NEW_NODE` placeholder and `mint` fills the real one in. The chain is this long on purpose:

  1. `insert` writes the graph edit in terms of `NEW_NODE`; `actions._insert_node` carries it as an
     action and `writer.apply` runs it.
  2. The `add` command is handed over separately, in the slot `ADD_MARKER` marks: `apply` runs it at
     that spot through `capture`, so the close commands ahead of it really land first (the dedup
     judgement reads the graph), and `mint` rebinds the rest of the list to the uuid it read back.
  3. Nothing else moves. The node waits in the graph for a pick, like any other node.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import seam
from .nodes import node_spec_path


#: The action kind every insertion source hands back. The caller reads the kind, and the source's own
#: words ride along beside it (`note`, and whatever fields the source chose to report).
INSERT_ACTION = 'insert_node'

#: The new node's uuid, before `dag-manage add` has run. See the module docstring for the chain.
NEW_NODE = '%DUID%'
#: The slot marker `insert` leaves where `add` belongs in the command list (`writer.apply` runs the
#: real argv in its place and reads the uuid off its stdout).
ADD_MARKER = '%ADD%'
_UUID_PRINTED = re.compile(r'Node created:\s*([0-9a-fA-F-]{8,})')


class HalfLandedInsertion(RuntimeError):
    """A landing that failed after the node was on the graph: `node_id` names the node that exists.

    The count lands the moment `add` does -- a node on the graph is an insertion even when a later
    step of this landing fails (the spec write). Whoever catches this colors `node_id` into its
    line's subgraph anyway: a landed node belongs to the line, never to nobody -- uncolored, the
    subgraph would read finished over work nobody owns."""

    def __init__(self, node_id: str, cause: BaseException):
        super().__init__(f'the node {node_id} is on the graph, but its landing failed after the '
                         f'add: {cause}')
        self.node_id = node_id


# ── the declaration: what goes in, where it goes ────────────────────────────

def insert(project, *, title: str, spec_of, after: str | list | None = None,
           before: str | None = None, close_commands: list | None = None,
           inserted_by: str | None = None) -> dict:
    """The whole graph edit as one package: the node, its edges, and the commands that run them.

    `title` / `spec_of` are what the SOURCE decides, and nothing here looks inside them:
    `spec_of(node_id)` is the text, called twice on purpose (once here so a builder that explodes
    leaves nothing behind, once more in `mint` with the real uuid) because the uuid does not exist
    until `add` has run.

    `after` / `before` is the place: the new node becomes each named `after`'s direct dependent
    (one name, or a list of them -- the drain seam names every sink of the subgraph it re-opens, so
    the landed node reads as the line's downstream rather than a stray nothing owes), and `before`
    (when named) stops being `after`'s dependent and waits for the new node instead. `before`'s old
    direct edge is dropped first and only if it is there (`undepend` on an edge that is not present
    is a no-op), because while it is still in place `after -> new -> before` closes a cycle through
    it and the graph tool refuses a graph with a cycle in it. Dropping the edge is also what makes
    the insertion VOID the close's current pick: whatever `before` was going to be, it now waits.
    The other end is wired only when exactly one node is named -- with a list there is no single
    edge to re-hang. Both left out wires nothing: the node enters the graph ready.

    `close_commands` is the mechanical close this insertion rides on. It goes FIRST, and never the
    other way round: the judgement that decided to insert read the graph as it is on disk, so the
    node this close settles has to be marked before the new node is created.

    `inserted_by` is the landing node's dedupe identity (who asked for it -- the offer's own word,
    or the plugin's name): the package carries it and the `add` argv hands it to the graph writer,
    so the node record grows its `inserted_by` cell -- the identity's one landing place on the
    record, and the one cell the plugin's own dedupe question reads back.

    The `add` command is ALSO handed back on its own, as `add_command`: its stdout is the only place
    its uuid appears, so `writer.apply` runs it separately (`mint`). `commands` keeps the marker
    where it belongs, so the order the pipeline and the graph tool demand cannot drift.
    """
    spec = spec_of(NEW_NODE)
    if not isinstance(spec, str):
        raise TypeError(f'`spec_of` must return the node\'s text as a string, got {type(spec).__name__}')
    add = ['add', *_add_argv(title, inserted_by)]
    commands = [*(close_commands or []), [ADD_MARKER]]
    behind = [] if after is None else ([after] if isinstance(after, str) else list(after))
    if behind and before:
        commands.append(seam.dag('undepend', before, behind[0]))
    for name in behind:
        commands.append(seam.dag('depend', NEW_NODE, '--on', name))
    if len(behind) == 1 and before:
        commands.append(seam.dag('depend', before, '--on', NEW_NODE))
    return {
        'title': title, 'spec_path': node_spec_path(project, NEW_NODE),
        'add_command': seam.dag(*add), 'spec_of': spec_of, 'commands': commands,
        **({'inserted_by': inserted_by} if inserted_by else {}),
    }


def _add_argv(title: str, inserted_by: str | None = None) -> list:
    """`add`'s own arguments: the title, and the dedupe identity when the package carries one.

    The generated text does not travel through `add` at all: the node's record carries no cell for
    it, so `write_spec` puts it in `spec.md` and nowhere else. The identity is the one exception --
    the record's `inserted_by` cell IS its landing place, and `add --inserted-by` is the graph
    writer's door for it.
    """
    argv = [title]
    if inserted_by:
        argv += ['--inserted-by', inserted_by]
    return argv


# ── the mint: the uuid, the spec, the placeholders ──────────────────────────

def is_add_slot(argv) -> bool:
    """Is this the marker slot where `add` belongs? (`writer.apply` runs the real argv in its place.)"""
    return len(argv) == 1 and str(argv[0]) == ADD_MARKER


def fill(part, node_id: str) -> str:
    """The placeholder in one string, replaced by the uuid the child actually minted."""
    return str(part).replace(NEW_NODE, node_id)


def fill_all(parts, node_id: str) -> list:
    """`fill` over a list of strings: an argv, or the steps an action shows a reader."""
    return [fill(part, node_id) for part in parts]


def _new_node_id(stdout: str) -> str:
    """The uuid `dag-manage add` printed, or a loud failure (the close is half-applied by then)."""
    found = _UUID_PRINTED.search(stdout or '')
    if not found:
        raise RuntimeError(f'dag-manage add did not report a node id; its output was: {stdout!r}')
    return found.group(1)


def read_new_node_id(project, argv) -> str:
    """Run `add` and read the uuid it printed on its stdout.

    Captured rather than run through the seam's `run`: `run` discards stdout, and the uuid only
    exists in that stdout. This is the same move `nodes._rank_ready_nodes` makes to read
    `dag-manage list` -- the tool prints the fact, so the fact is read off the tool.
    """
    return _new_node_id(seam.capture(argv, project))


def write_spec(project, node_id: str, spec: str) -> Path:
    """Put the generated spec in the new node's ledger directory.

    The text travels one way: it is written here, into the new node's `spec.md`, and nowhere else.
    The node's record carries no cell for it, so `dag-manage add` is handed the title, and the
    `inserted_by` identity when the package carries one, and nothing beside them. Writing it here --
    from the same `add` step, with the uuid the child just minted -- is what keeps `plan()` a pure
    reader: the planner builds the text, `apply` is the only thing that touches a file.

    `node_id` comes straight from the child process's own output, so it is checked before it reaches
    a path: a uuid from anywhere is still a uuid.
    """
    if not re.fullmatch(r'[0-9a-fA-F-]{36}', node_id or ''):
        raise RuntimeError(f'refusing to write a spec under a node id that is not a uuid: '
                           f'{node_id!r}')
    path = Path(node_spec_path(project, node_id))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(spec, encoding='utf-8', newline='\n')
    return path


def mint(project, add_command: list, spec_of, commands: list) -> tuple:
    """Run the one command that mints the node's uuid, then fill the uuid in everywhere.

    Returns `(node_id, rest_of_commands)`, the second already carrying the real uuid where the
    placeholder was and holding no `add` itself -- the command has run by then, and leaving
    it in the list would run it twice. The node's `spec.md` is written here too, from the same step:
    what a session reads is that file, the session boots long after this call, and `plan()` is not
    allowed to touch a file.

    A landing that fails after the add ran raises `HalfLandedInsertion` carrying the uuid: the node
    is on the graph whatever happens next, and the caller's coloring duty follows the node, not the
    landing's success.
    """
    node_id = read_new_node_id(project, add_command)
    try:
        write_spec(project, node_id, spec_of(node_id))
    except (Exception, SystemExit) as e:
        raise HalfLandedInsertion(node_id, e) from e
    return node_id, [fill_all(c, node_id) for c in commands if not is_add_slot(c)]
