"""The standing-instructions account and the scope judgement.

`instruction_is_live` reads an entry's state, `entry_scope` / `scope_binding` resolve its scope,
and `instruction_in_scope` judges visibility.

That judgement is deliberately THE one: `state/instruct.py` -- what `sw instruction list`
runs -- loads this module by path and asks it the same question with the reader's own place, rather
than keeping a second reading of the rule. Two judgements are how one instruction comes to be read
two ways.
"""

from __future__ import annotations

from pathlib import Path

from .store import _state_module, load_dag, load_state
from .planner import cycle_derived_state


# ── instructions ─────────────────────────────────────────────────────────────

#: The word `state` is read as when it is left out. The vocabulary's one source is the writing side
#: (`state/instruct.py`'s `LIVE_STATE`), and this side borrows it through the loader -- spelling the
#: same word in two places is how one side changes and the other stops understanding it.
LIVE_STATE = _state_module('instruct').LIVE_STATE


def instruction_is_live(ins: dict) -> bool:
    return ins.get('state', LIVE_STATE) == LIVE_STATE


# ── scope: where an instruction can be seen from ───────────────
# `scope` is the entry's main attribute, the way a declaration's scope is: it says WHERE the entry
# is visible from, and nothing about whether it is still in force (`state` owns that). `global` is
# visible anywhere; `cycle` while the line it was recorded on still carries work -- running, or
# waiting on a human at its stop gate (`cycle_derived_state`).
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
    scope = entry.get('scope')
    return scope if scope in SCOPES or scope in RETIRED_SCOPES else DEFAULT_SCOPE


def instruction_is_retired(entry: dict) -> bool:
    """True when the entry carries a scope word this tool no longer writes (`node`): kept on disk,
    skipped by the reads, counted in the account views."""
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


def _scope_facts(project: Path, dag: dict | None = None) -> set:
    """The lines a `cycle`-scoped entry is measured against, read once per call: the lines that
    carry work -- running (holding nodes), paused, or waiting on a human at a stop gate. An idle
    line carries nothing, and neither does the derived archive: a milestone is history, and an
    entry bound to it goes out of sight with the walk that finished.

    `dag` is the graph the caller has already read: the close reads the whole graph once, and the
    scope judgement reads the copy handed down instead of reading the disk again for itself. Left
    out, it reads its own (the other entries have no ready copy).
    """
    nodes = (dag if dag is not None else load_dag(project)).get('nodes') or {}
    return {c.get('id') for c in load_state(project).get('cycles', [])
            if cycle_derived_state(c, nodes) not in ('idle', 'archived')}


def instruction_in_scope(ins: dict, served: set, cycle: str | None = None) -> bool:
    """Can this entry be seen from the step being built?

    `global` always can -- an entry with nothing to measure against, or a scope this reader does not
    know, stays visible too: the direction of the error is "noisy", never "silently dropped".

    A `cycle` entry is read against **where the reader stands** (`cycle`, the line the reader works
    on): the judgement is an exact comparison -- the entry's own binding against that line -- which
    is the whole rule: a session running `instruction list` and the close settling a node stand in
    the same place, so they read the same constraints. A constraint bound to another line is not
    read at this one.

    Left out, the entry falls back to the line it is bound to still carrying work (`served`, the
    reading `_scope_facts` computes): that is the wide reading, and it exists for a reader whose
    place nothing can pin down -- with two lines running side by side and no line named, "its line
    still carries work" is true of every line the project runs, so the entry is read rather than
    dropped. Missing a real constraint is the expensive mistake; carrying an extra line is not.
    """
    kind, bound = scope_binding(ins)
    if kind == 'cycle':
        if cycle is not None:
            return bound == cycle
        return bound in served
    return True


# How an instruction reaches the session that has to obey it: the session runs
# `state-manage.py instruct list` and reads what is visible from where the pipeline stands. Nothing
# is injected into a prompt.
#
# There is deliberately no "write `done` when the scope ends" step either. Visibility is a pure
# derivation -- `scope` + the bound line + the records as they stand -- so an entry that has gone
# out of sight is simply not read out, and `state: live` keeps its one meaning: declared, never
# withdrawn. Writing an ending at the close would put "somebody has to remember to run this at that
# moment" back into the guarantee, and it would leak the first time a node was closed by hand, a
# cycle was abandoned, or the closing path was never reached -- while buying nothing.
