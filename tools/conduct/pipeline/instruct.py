"""The standing-instructions account and the scope judgement.

`instruction_is_live` reads an entry's state, `entry_scope` / `scope_binding` resolve its scope,
and `instruction_in_scope` judges visibility.

That judgement is deliberately THE one: `state/instruct.py` -- what `sw instruction list`
runs -- loads this module by path and asks it the same question with the reader's own place, rather
than keeping a second reading of the rule. Two judgements are how one instruction comes to be read
two ways.
"""

from __future__ import annotations

from .store import _state_module


# ── instructions ─────────────────────────────────────────────────────────────

#: The word `state` is read as when it is left out. The vocabulary's one source is the writing side
#: (`state/instruct.py`'s `LIVE_STATE`), and this side borrows it through the loader -- spelling the
#: same word in two places is how one side changes and the other stops understanding it.
LIVE_STATE = _state_module('instruct').LIVE_STATE


def instruction_is_live(ins: dict) -> bool:
    """A row that is not an entry at all is read as out of force: every read skips it, and none
    dereferences it (the account views count it in one tail line instead -- `state/instruct.py`)."""
    if not isinstance(ins, dict):
        return False
    return ins.get('state', LIVE_STATE) == LIVE_STATE


# ── scope: where an instruction can be seen from ───────────────
# `scope` is the entry's main attribute, the way a declaration's scope is: it says WHERE the entry
# is visible from, and nothing about whether it is still in force (`state` owns that). `global` is
# visible from any position a reader can claim; `cycle` from the sessions working the line it was
# recorded on -- the reader names the node its dispatch gave it, and the line whose hand holds that
# node is the only line the entry is read on.
SCOPES = ('global', 'cycle')
#: The scope word an older account may still carry: `node` was a scope once, and it is retired, not
#: refused. A retired row stays on disk exactly as it is, is skipped by every read that answers
#: "what must I obey here", and is counted in the account views (`sw instruction list` says how
#: many sit there). Retiring a word instead of erroring on it keeps an account written by an older
#: tool readable: the rows are data, and no read has to die on them.
RETIRED_SCOPES = ('node',)
#: No field at all. The noisy direction on purpose: a constraint read as narrow evaporates
#: silently, while one read as global only costs a line in a prompt.
DEFAULT_SCOPE = 'global'


def entry_scope(entry: dict) -> str:
    """The scope of one account entry.

    An entry carrying no `scope` is `global`: an unreadable entry must never come back as "nothing to
    obey here". A retired word comes back as itself -- `instruction_is_retired` is the question the
    reads ask, and an account view may still want to name the word.
    """
    if not isinstance(entry, dict):
        return DEFAULT_SCOPE
    scope = entry.get('scope')
    return scope if scope in SCOPES or scope in RETIRED_SCOPES else DEFAULT_SCOPE


def instruction_is_retired(entry: dict) -> bool:
    """True when the entry carries a scope word this tool no longer writes (`node`): kept on disk,
    skipped by the reads, counted in the account views."""
    if not isinstance(entry, dict):
        return False
    return entry.get('scope') in RETIRED_SCOPES


def scope_binding(entry: dict) -> tuple:
    """What the entry's scope is measured against: `('cycle', <id>)` or `(None, None)`.

    The binding is filled in by `instruct add` from the pipeline state at the moment it recorded
    the sentence -- never by the caller, who is not supposed to know where it stands. An entry whose
    binding is empty (an old account, or one added outside a cycle) is measured against nothing and
    stays visible. A retired scope has no binding here: its rows are skipped by the reads before
    this question is asked of them.
    """
    if entry_scope(entry) == 'cycle' and entry.get('cycle'):
        return ('cycle', entry['cycle'])
    return (None, None)


def instruction_in_scope(ins: dict, cycle: str | None = None) -> bool:
    """Can this entry be seen from the step being built?

    `global` always can -- an entry with nothing to measure against, or a scope this reader does not
    know, stays visible: the direction of the error is "noisy", never "silently dropped". That is
    about the entry's own scope word, not about the reader: it decides what an unclear entry means,
    never who gets to read it.

    A `cycle` entry is read against **where the reader stands** (`cycle`, the line the reader works
    on -- the node its dispatch named, pinned to its line by the holding): the judgement is an exact
    comparison, and that is the whole rule. A reader naming no node stands on no line, and the
    entry is held back, not read out -- a working rule of one line is nobody else's business, and
    silence costs the outside reader nothing. Reading the line's rule into a stranger's eyes is the
    leak; missing the reader's place is not.
    """
    if not isinstance(ins, dict):
        return False                      # a row that is not an entry at all reaches no reader
    kind, bound = scope_binding(ins)
    if kind == 'cycle':
        if cycle is None:
            return False
        return bound == cycle
    return True


# How an instruction reaches the session that has to obey it: the session runs
# `state-manage.py instruct list` and reads what is visible from where IT stands -- the node its
# dispatch named, said back with `--node`. Nothing is injected into a prompt, and the record grants
# nothing to a session that says no node: the notes it keeps (`meta/sessions/`) are provenance, not
# claims -- creating a node or talking about it is not working it.
#
# There is deliberately no "write `done` when the scope ends" step either. Visibility is a pure
# derivation -- `scope` + the reader's claim + the records as they stand -- so an entry that has
# gone out of sight is simply not read out, and `state: live` keeps its one meaning: declared,
# never withdrawn. Writing an ending at the close would put "somebody has to remember to run this
# at that moment" back into the guarantee, and it would leak the first time a node was closed by
# hand, a cycle was abandoned, or the closing path was never reached -- while buying nothing.
