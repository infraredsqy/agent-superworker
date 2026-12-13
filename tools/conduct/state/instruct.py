"""Standing instructions: the account and everything about "what is visible from where".

Owns the account's vocabulary and read/write helpers, the position rules that decide which
entries a reader sees from where it stands -- the reader's own dispatch claim, the node its
dispatch named, and the line whose hand holds it -- and the `instruction` subcommands
(add / list / resolve / rm / revive).
"""
import json
import sys

from .store import (_holding_ids, _ledger_lock, _now, _read_instructions, _read_state,
                    _write_instructions)
from .pipeline_loader import _load_pipeline


# ── Standing instructions ────────────────────────────────────────────────────
# One account, one writer (this CLI). Any session may ADD one; the visibility of what it added is
# decided by the entry's own `scope`, and the session that closes a node may RESOLVE one. The two
# moves that take an entry OFF the account -- archiving it, and taking it away text and all -- are
# the owner's alone. Two scopes; the defaults lean the "noisy" way on purpose (see the module notes
# below). An older account may still carry the retired `node` word: those rows are kept and counted,
# read by no view.

VALID_TARGETS = ('stage', 'boundary')

#: The word a missing `state` is read as: an entry with no `state` field counts as this word. The
#: reading side (`pipeline/instruct.py`) borrows the name through the loader instead of copying it.
LIVE_STATE = 'live'
#: The account has two states, and one of them is written by the owner alone: `live` (in force) and
#: `withdrawn` (archived -- still on the account, no longer read). Nothing else ends an entry: where
#: it can be seen from is derived on every read from its scope and the bound line (the impl's
#: `instruction_in_scope`), so a scoped entry goes out of sight on its own. A record carrying any
#: other word in `state` is not one of these; it is read as archived, and nothing writes it back
#: (`_retired`). Taking an entry off the account is NOT a third state: the entry is not in the list
#: at all, and the trace it leaves carries no `state` (`cmd_instruction_rm`).
VALID_INSTRUCTION_STATES = (LIVE_STATE, 'withdrawn')

#: Where the account keeps the traces a removal leaves: one `id` and the moment, no text. They are
#: what holds a removal against a pull from a machine that still has the entry (`tools/conduct/
#: ledger-merge.py`) and what keeps the id from being handed out again (`_next_instruction_id`). No
#: view of the account shows them -- archiving is for the reader, this is bookkeeping.
REMOVED_KEY = 'removed'

_SCOPE_RULES = None


def _scope_rules():
    """`conduct_pipeline.py` loaded by path: it owns the reading of the older `lifetime` field.

    Deliberately not a copy: `entry_scope()` there is the single place that decides what an entry
    with `once` / `run` / `forever` -- or with neither field -- is scoped as, and this command has to
    read the account exactly the way the pipeline reads it.
    """
    global _SCOPE_RULES
    if _SCOPE_RULES is None:
        _SCOPE_RULES = _load_pipeline('conduct_pipeline_scopes')
    return _SCOPE_RULES


def valid_scopes() -> tuple:
    """The `scope` vocabulary: `conduct_pipeline`'s one, not a second copy kept here.

    `SCOPES` lives in `pipeline/instruct.py` (the source of the judgement); this tool borrows it
    instead of copying -- the price of a copy is that after a fourth scope is added to the
    judgement, `--scope` refuses it first, at the argparse step.
    """
    return _scope_rules().SCOPES


def _scope_from_flag(raw: str | None) -> str | None:
    """A `--scope` value as a scope, or None when it is not one of the two."""
    if raw is None:
        return None
    return raw if raw in _scope_rules().SCOPES else None


def _retired(entry: dict) -> bool:
    """True unless the entry is in force: `live` is the only state that is read.

    `withdrawn` is the archive, and a record an older tool wrote with any other word in `state` is
    archived the same way -- out of force, still on the account, never rewritten.
    """
    return not _is_live(entry)


def _is_live(entry: dict) -> bool:
    return entry.get('state', LIVE_STATE) == LIVE_STATE


def _removed(data: dict) -> list:
    """The removal traces on this account: one pair of `id` + moment per entry taken off it.

    No key at all reads as none, and an account that never had a removal is written back with the
    key absent -- a file gains it the first time something is actually removed, and not before.
    """
    traces = data.get(REMOVED_KEY)
    return traces if isinstance(traces, list) else []


def _locate(data: dict, ins_id: str) -> tuple:
    """`(the entry, its removal trace)` for one id: at most one of the two is not None.

    Both None means the account never had this id -- which is a different refusal from an id whose
    entry was removed, and the difference is worth saying out loud (`_unknown_id_error`).
    """
    for item in data['instructions']:
        # The same reading of a row `locate` takes everywhere: a row that is not an entry at all is
        # skipped, not dereferenced -- an id it cannot carry never existed on this account.
        if isinstance(item, dict) and item.get('id') == ins_id:
            return item, None
    for trace in _removed(data):
        if isinstance(trace, dict) and trace.get('id') == ins_id:
            return None, trace
    return None, None


def _unknown_id_error(ins_id: str, trace: dict | None, cannot: str) -> None:
    """The one refusal for an id that is not on the account, in its two shapes."""
    if trace is None:
        print(f'Error: no instruction {ins_id!r}', file=sys.stderr)
    else:
        print(f'Error: instruction {ins_id!r} was removed at {trace.get("at")}; {cannot}',
              file=sys.stderr)
    sys.exit(1)


def _next_instruction_id(data: dict) -> str:
    """The next id: one past the highest one ever handed out, removal traces included.

    Counting the list (`len(items) + 1`) was enough while nothing ever left it. A removal makes the
    count go BACK, and the id would be minted a second time -- on a ledger two machines pull from
    each other, the id is the only thing that tells "that entry came back" from "another entry with
    the same number". The traces are what the high-water mark survives on.
    """
    highest = 0
    for record in list(data.get('instructions') or []) + _removed(data):
        value = record.get('id') if isinstance(record, dict) else None
        if isinstance(value, str) and value.startswith('i-') and value[2:].isdigit():
            highest = max(highest, int(value[2:]))
    return f'i-{highest + 1:04d}'


# ── where the pipeline stands, and what is visible from there ──

def _cycle_of_node(running: list, node: str) -> str | None:
    """Node to line, backwards: which running line is holding this node right now?

    A node id is unique in the whole DAG, and a cycle's record says which set of nodes it holds at
    this moment -- so "which line the reader stands on" can be read off disk even with two lines
    running side by side, with no guessing at a "current cycle". Only exactly one hit counts: when
    two lines hold the same node (the same work started by two lines at once), the answer is more
    than one, and None comes back.
    """
    hits = [c['id'] for c in running if node in _holding_ids(c)]
    return hits[0] if len(hits) == 1 else None


def _position(project: str | None = None, node: str | None = None) -> tuple:
    """`(current cycle id, current node id)` -- the reader's position, and only what its own
    claim pins.

    Read through the store's own door (`_read_state`) rather than the module-level `LEDGER_DIR`, so
    `--project` decides which workspace answers.

    The position is the reader's dispatch claim: the node its dispatch named it to work, said back
    on the read line (`instruction list --node <id>`). Only that name pins anything -- the unique
    line currently holding the node (`_cycle_of_node`, exactly one hit) is the line the read stands
    on. The account invents no position out of the running book: a reader that cannot say which
    node it works stands on no line, and nothing names it one for it -- with one line running or
    with two, the answer to an unnamed read is the same silence.

    Both halves come back None when the claim pins nothing: no node named, or a named node that no
    single running line holds (nobody's hand, or two lines holding the same node -- the same work
    started by two lines at once).
    """
    if not node:
        return (None, None)
    running = [c for c in _read_state(project).get('cycles', []) if _holding_ids(c)]
    cycle_id = _cycle_of_node(running, node)
    return ((cycle_id, node) if cycle_id else (None, None))


def _fold(entry: dict) -> dict:
    """One entry as the reader-facing view carries it: the sentence, where it is visible, how it is
    delivered. Ids and bookkeeping stay in the account."""
    return {
        'id': entry.get('id'),
        'text': entry.get('text', ''),
        'scope': _scope_rules().entry_scope(entry),
        'target': entry.get('target'),
    }


def _instruct_empty_lines(total: int, scope: str | None, global_total: int) -> list:
    """Nothing matched one of the ACCOUNT views (`--scope` / `--all` / `--live`), or the account is
    empty. Say which of the four situations this is.

    The distinctions matter to a reader: "no instructions" is a green light, while "the account
    exists but nothing matched" is a different thing and must not be described as the first. Getting
    this wrong in the reassuring direction is exactly how a live instruction reads as absent. The
    vocabulary is the account's: an entry is `global` or `cycle` (an older account may still carry
    the retired `node` word; those rows are counted in the account views, read by no view).
    """
    if not total:
        return ['This project has no instruction record at all.',
                'That is not an error: work can start as usual.']
    if scope:
        return [f'No instruction with scope={scope} is still in force.',
                f'(The instruction record has {total} entries.)']
    if not global_total:
        return ['This project has no global instruction.',
                f'(The instruction record has {total} entries, and none of them is global.)']
    return ['No instruction record is in force right now.',
            f'(The instruction record has {total} entries, and none of them is in force. Only the '
            f'owner can archive an instruction.)']


def _nothing_visible_lines(total: int) -> list:
    """The reader's view found nothing, on a project that has an account.

    This is the dangerous silence: a session that reads it must be able to tell "there is nothing
    for me here" from "there is nothing at all", and the second sentence is what keeps it from
    reading as a green light. It is also the gate's own sentence: an unnamed read lands here with
    live entries on the account, and the sentence has to say why that is silence on purpose.
    """
    return ['No instruction is visible from this step.',
            f'(The instruction record has {total} entries: an entry reaches the session its '
            f'dispatch named -- working the node its line holds, and saying so with --node. '
            f'A reader that names no node stands on no line and carries not one byte. '
            f'Reading as empty here means nothing really reaches this step.)']


def _retired_scope_line(items: list) -> str | None:
    """The one sentence an account view appends when retired rows sit on it: they are kept, read by
    no view, and `sw instruction rm` is how one is taken off."""
    retired = [i for i in items if _scope_rules().instruction_is_retired(i)]
    if not retired:
        return None
    word = 'entry' if len(retired) == 1 else 'entries'
    return (f'({len(retired)} more {word} on this account carry a retired scope word: kept, read '
            f'by no view. sw instruction rm {retired[0]["id"]} takes one off.)')


def _malformed_line(count: int) -> str | None:
    """The one line the account views append when a row that is not an entry at all (a `null`, or
    not an object) is sitting on the account: every read skips it the way `_locate` does -- no view
    dereferences it -- and this is the one place its existence is said out loud."""
    if not count:
        return None
    return (f'({count} row{"" if count == 1 else "s"} on this account '
            f'{"is" if count == 1 else "are"} not an entry at all -- a null or a non-object, '
            f'skipped by every read. No verb reaches it; clean the record by hand.)')


#: How a scope is spelled for the reader. The vocabulary is English in the account and in the flag
#: (`--scope global|cycle`); the sentences a session reads spell the scope out in words, and
#: none of them carries the word `cycle`, which is also how the cycle ids in this account start.
SCOPE_WORDS = {'global': 'global (counts anywhere)',
               'cycle': 'for this run (it stops counting once this run ends)'}


def _render_constraints(items: list) -> None:
    """The reader-facing rendering: what a session reads off `instruction list`.

    Text, where it is visible from, and how it is delivered. The bookkeeping (ids, and which cycle
    and node the entry was bound to) stays in the account and in `--json`: a reader has no use for
    it, and showing it invites treating a past reading as a reason the instruction might not apply
    now.
    """
    print(f'This project has {len(items)} instruction(s) visible from this step:')
    print()
    for i, it in enumerate(items, 1):
        print(f'{i}. {it["text"]}')
        if it.get('scope'):
            print(f'   visibility: {SCOPE_WORDS.get(it["scope"], it["scope"])}')
        deliver = {'stage': 'every node', 'boundary': 'read only at the close'}.get(it.get('target'))
        if deliver:
            print(f'   reach: {deliver}')
        print()


def _new_entry_binding(scope: str, cycle: str | None, state: dict) -> tuple:
    """`(cycle, node)` for one new entry -- what its scope is measured against, plus the node the
    line held when it was said (provenance; no scope is measured against a node any more).

    The line comes from what the caller named (`--cycle`), then the pipeline's own position (which
    exists only while exactly one line is running). `scope` decides what "neither" means. A `cycle`
    entry with no binding has nothing to measure against, so it is read as visible everywhere and
    never goes out of sight -- that scope is refused here rather than written that way. `global`
    needs no binding; it still records where it was said, for the account's own sake.

    The name is checked against the state before it is written: a mistyped `--cycle` would otherwise
    make an entry nobody can ever read, which is the same silence in the other direction.
    """
    running = [c for c in state['cycles'] if _holding_ids(c)]
    known = [c['id'] for c in state['cycles'] if c.get('id')]
    if cycle is not None and cycle not in known:
        print(f'Error: --cycle {cycle!r} is not in state.json; the account has {known or "no cycle"}',
              file=sys.stderr)
        sys.exit(1)
    cycle_id = cycle if cycle is not None else (running[0]['id'] if len(running) == 1 else None)

    node_id = None
    if cycle_id:
        cycle = next((c for c in state['cycles'] if c.get('id') == cycle_id), None) or {}
        holding = _holding_ids(cycle)
        node_id = holding[0] if holding else None

    if scope == 'cycle' and not cycle_id:
        print(f'Error: a cycle-scoped entry needs a line to bind to. '
              f'{len(running)} running cycle(s) {[c["id"] for c in running]}, so name it: `--cycle '
              f'<id>`. Without a binding the entry would be read as visible to everyone, forever, '
              f'so nothing was written.', file=sys.stderr)
        sys.exit(1)
    return cycle_id, node_id


def cmd_instruction_add(text: str, scope: str, target: str, said_by: str,
                     note: str | None, cycle: str | None = None) -> None:
    """Record one instruction, VERBATIM.

    The caller supplies the sentence and the scope, and nothing else: the line it was said on is
    read from state, so a busy session does not have to know where it is. Defaults are the safe
    direction -- `global` + `stage` -- because missing a real constraint is silent while an
    over-broad one is merely noisy.

    **How far a line runs is not recorded here.** To stop part-way, draw that node as
    `mode=checkpoint` -- the stop point lives in the graph, where it reads as a human gate waiting
    for approval. The stop rule reads the graph and the line record, and an entry in this account
    takes no part in stopping.

    `--scope` is what the entry is scoped to (`global`, or `cycle` for the line it was said on).
    `--cycle` is the caller naming that binding itself, which the state cannot do on its own while
    two lines run side by side. The node the line held when it was said is written down as
    provenance; no scope is measured against a node any more.
    """
    if not text or not text.strip():
        print('Error: --text must not be empty', file=sys.stderr)
        sys.exit(1)
    scope = _scope_from_flag(scope)
    if scope is None:
        print(f'Error: --scope must be one of {list(valid_scopes())}', file=sys.stderr)
        sys.exit(1)
    if target not in VALID_TARGETS:
        print(f'Error: --target must be one of {list(VALID_TARGETS)}', file=sys.stderr)
        sys.exit(1)

    # Read-append-write-the-whole-file must sit inside the lock: with two sessions adding at
    # once, the later writer would overwrite the whole file and the entry written first would
    # vanish without a word (each also getting an id of the same number). The id is taken as "the
    # highest number ever handed out + 1", which is unambiguous only inside the lock.
    with _ledger_lock():
        state = _read_state()
        cycle_id, node_id = _new_entry_binding(scope, cycle, state)

        data = _read_instructions()
        items = data['instructions']
        entry = {
            'id': _next_instruction_id(data),
            'text': text,
            'scope': scope,
            'target': target,
            'state': LIVE_STATE,
            'cycle': cycle_id,
            'node': node_id,
            'said_by': said_by,
            'at': _now(),
            'resolved_at': None,
            'note': note,
        }
        items.append(entry)
        _write_instructions(data)
    if scope == 'global':
        # A global entry has no binding: the `@ line / node` tail would only be misread as a
        # scoped entry.
        print(f'INSTRUCTION {entry["id"]}: [{scope}/{target}] {text}')
    else:
        where = (f'{cycle_id} / {node_id[:8]}' if (cycle_id and node_id)
                 else cycle_id or node_id or '(no binding)')
        print(f'INSTRUCTION {entry["id"]}: [{scope}/{target}] {text}   @ {where}')


def cmd_instruction_list(as_json: bool, live_only: bool, project: str | None = None,
                      scope: str | None = None, all_entries: bool = False,
                      node: str | None = None) -> None:
    """The instruction channel.

    Nothing is injected into a dispatch prompt, so this command is how a session learns
    what the user asked for: it runs it among its first commands and reads the answer. The default
    view is therefore the reader's own: the position is its dispatch claim -- the node its dispatch
    named it to work, said back with `--node <id>` -- and the view is computed from there, not from
    the whole account. A view narrower than the truth is a constraint that does not exist for the
    session reading it; a view wider than the claim hands one line's working rule to a reader that
    works nothing.

    The gate is the unnamed read: naming no node is standing nowhere, and the answer is the
    silence -- not even the globals. A record can only vouch for a session it dispatched and
    noted (`meta/sessions/`, the `run` half); a consult, a hand-opened session, a session a node
    was merely born in or discussed in was dispatched to no node, so nothing pins a line under
    it, and nothing is read out to it. The `--node` half has no gate of its own: a named node
    stands as named, and the unique line whose hand holds it is the line the read stands on --
    a node nobody holds pins nothing, and the globals alone are what reach such a read.

    `--json` is the machine view of the same answer (a parseable array, `[]` when there is nothing).
    `--all`, `--live` and `--scope` are the account views: a caller asking for the raw rows gets the
    raw rows, with ids, marks and every entry of the account -- plus the retired rows counted in one
    tail line, kept on disk and read by no view. The views are the owner's face and see everything;
    the gate is the reader's, and the two do not mix.
    """
    rules = _scope_rules()
    if scope is not None and scope not in rules.SCOPES:
        print(f'Error: --scope must be one of {list(rules.SCOPES)} ({scope!r} is a retired scope '
              f'word: those rows are kept on disk and counted in the account views, read by no '
              f'view)', file=sys.stderr)
        sys.exit(2)
    raw_items = _read_instructions(project)['instructions']
    # A row that is not an entry at all leaves every view here, counted for the one tail line the
    # account views carry: the reader's view and the account views weigh entries, not shapes.
    malformed = [item for item in raw_items if not isinstance(item, dict)]
    all_items = [item for item in raw_items if isinstance(item, dict)]
    global_total = len([i for i in all_items if rules.entry_scope(i) == 'global'])

    if not all_entries and scope is None and not live_only:
        # The reader's view: the position comes from the reader's own claim (`_position`), and
        # whether an entry is read is the pipeline's one judgement (`instruction_in_scope`).
        # Naming no node pins no position, and the view answers empty before any entry is weighed.
        cur_cycle, cur_node = _position(project, node=node)
        visible = [] if node is None else [
            _fold(i) for i in all_items
            if _is_live(i)
            and not rules.instruction_is_retired(i)
            and rules.instruction_in_scope(i, cycle=cur_cycle)]
        if as_json:
            print(json.dumps(visible, ensure_ascii=False, indent=2))
            return
        if not visible:
            # The helpful sentences are for a human or a model reading stdout; `--json` stays a
            # parseable array on purpose, so a caller can branch on `[]` without string matching.
            lines = (_instruct_empty_lines(len(all_items), None, global_total) if not all_items
                     else _nothing_visible_lines(len(all_items)))
            for line in lines:
                print(line)
            return
        _render_constraints(visible)
        return

    # The retired rows no view lists: kept on disk, counted in the one tail line below.
    items = [i for i in all_items if not rules.instruction_is_retired(i)]
    if not all_entries:
        # `--all` is the archive view; every other path leaves archived entries out of the way.
        items = [i for i in items if not _retired(i)]
    if scope is not None:
        items = [i for i in items if rules.entry_scope(i) == scope]
    if live_only:
        items = [i for i in items if _is_live(i)]

    if as_json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return
    if not items:
        for line in _instruct_empty_lines(len(all_items), scope, global_total):
            print(line)
    else:
        marks = {LIVE_STATE: '●', 'withdrawn': '✗'}
        for i in items:
            # Any word other than `live` -- including one an older tool wrote -- reads as archived.
            mark = marks.get(i.get('state', LIVE_STATE), '✗')
            scoped = rules.entry_scope(i)
            deliver = {'stage': 'visible while working', 'boundary': 'read only when closing out'}.get(
                i.get('target'), '?')
            print(f'{mark} {i["id"]}  [{scoped}/{deliver}]  {i.get("text","")}')
            if i.get('note'):
                print(f'      note: {i["note"]}')
    for tail in (_retired_scope_line(all_items), _malformed_line(len(malformed))):
        if tail:
            print(tail)


def cmd_instruction_resolve(ins_id: str, state: str, note: str | None,
                         project: str | None = None) -> None:
    """Archive one instruction: the owner putting an entry out of force without losing its sentence.

    Visibility is not this command's business, and neither is the ending of a `cycle` entry's life:
    `scope` decides where an entry can be seen from, and that is derived on every read from the
    bound line and the records as they stand. A scoped entry therefore needs no resolve at
    all -- it goes out of sight on its own. The account has two states, and the only move here is
    archiving a live entry; a record an older tool left with another word in `state` is read as
    archived already (`_retired`) and nothing writes those words back.

    The archive is the state and the moment, and nothing else: only the owner archives an entry, so
    there is no second hand for a field to name (`cmd_instruction_revive` clears the same two).
    """
    allowed = ('withdrawn',)
    if state not in allowed:
        print(f'Error: resolve --state must be one of {list(allowed)} (not {state!r}): withdrawing '
              f'is the only move left, and only the owner makes it. A scoped entry goes out of '
              f'sight on its own when the line it was said on stops carrying work.', file=sys.stderr)
        sys.exit(1)
    with _ledger_lock(project):
        data = _read_instructions(project)
        hit = None
        for item in data['instructions']:
            # The same reading of a row `_locate` takes: a row that is not an entry at all is
            # skipped, not dereferenced -- an id it cannot carry never existed on this account.
            if isinstance(item, dict) and item.get('id') == ins_id:
                hit = item
                break
        if hit is None:
            print(f'Error: no instruction {ins_id!r}', file=sys.stderr)
            sys.exit(1)

        hit['state'] = state
        hit['resolved_at'] = _now()
        if note:
            hit['note'] = note
        _write_instructions(data, project)
    print(f'INSTRUCTION {ins_id} → {state}')


def cmd_instruction_rm(ins_id: str, project: str | None = None) -> None:
    """Take one instruction off the account, text and all: the owner's other hand.

    `resolve` archives -- the sentence stays on the account and stops being read. This one takes the
    entry away, because a sentence that is wrong, or that should never have been recorded, is not
    something an archive makes right: it would still be read out by `--all` and by anyone looking at
    the record. What is left is the id and the moment (`REMOVED_KEY`), which is what
    `tools/conduct/ledger-merge.py` holds the removal on -- a pull from a machine that still has the
    entry does not bring it back -- and what keeps the id from being minted again.

    The sentence is printed first: the one reading that proves the caller and the tool meant the same
    entry, since after the write there is nothing on the account to compare against.
    """
    with _ledger_lock(project):
        data = _read_instructions(project)
        hit, trace = _locate(data, ins_id)
        if hit is None:
            _unknown_id_error(ins_id, trace, 'its text is already off the account')
        print(f'INSTRUCTION {hit["id"]}: [{_scope_rules().entry_scope(hit)}/{hit.get("target")}] '
              f'{hit.get("text", "")}')
        data['instructions'].remove(hit)
        data.setdefault(REMOVED_KEY, []).append({'id': ins_id, 'at': _now()})
        _write_instructions(data, project)
    print(f'REMOVED {ins_id}')


def cmd_instruction_revive(ins_id: str, project: str | None = None) -> None:
    """Put an archived entry back in force: the owner undoing their own archive.

    Only the state moves: `live`, and the moment the archive wrote is cleared back to the shape an
    added entry has, because an entry in force has no moment for a withdrawal. Those two fields are
    one act of one code path, so the merge driver resolves them as a unit (see the NOTES in
    `tools/conduct/ledger-merge.py`): a revive on one machine is not torn apart by a pull on another.

    Any other field on the record is ordinary data, and reviving does not rewrite it: this command
    writes the state and its one stamp, and nothing else.

    An entry that is already live is refused, and so is an id the account does not have. Neither is
    putting something back, and a quiet success would be a lie about what is in force.
    """
    with _ledger_lock(project):
        data = _read_instructions(project)
        hit, trace = _locate(data, ins_id)
        if hit is None:
            _unknown_id_error(ins_id, trace, 'its text went with it, and putting an entry back is '
                                             'not how a removal is undone')
        if _is_live(hit):
            print(f'Error: instruction {ins_id!r} is already live: there is nothing to put back',
                  file=sys.stderr)
            sys.exit(1)
        hit['state'] = 'live'
        hit['resolved_at'] = None
        _write_instructions(data, project)
    print(f'INSTRUCTION {ins_id} → live')

