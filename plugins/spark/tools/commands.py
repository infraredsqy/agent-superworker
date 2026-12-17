"""The spark pool's verbs: each verb is one entry of the command surface.

The surface's mechanics are `surface.py`'s one copy (the parse, the usage page, the closed-set
refusals, the writing verbs' lock). What is here is the pool's own words: which flags and verbs
exist, what each verb does to the pool, and the text a person reads. The tables below (FLAGS, SPECS,
RUNNERS, WRITING_VERBS) are this plugin's data; the surface is assembled from them once here.

A spark is **not graph work**: it carries no dependencies, buys no scheduling and never enters
`ideas.json`. `add` parks one; `promote` records what it turned into (a node id or a cycle name --
the target is the caller's word, stored verbatim; creating that node or line is the caller's
separate move); `done` records that the idea was finished outside the pipeline; `drop` sets it
aside; `list` reads the pool, the open sparks by default. Nothing here writes the graph.

A command answers text (what a person reads) or a number (the exit code it asks its caller to leave
with), and its ways of ending are different endings: a **usage error** -- an unknown verb, a flag
the verb does not take, the wrong number of positional arguments, a value outside a flag's closed
set, a line that names no target -- carries `code: 2` and is answered with the usage line; a
**record that does not read** carries the same code with one `Nothing was run` sentence, the word
having touched not one byte; a **state the record is already in** (`already promoted`,
`already done`, `already dropped`, `not found`) is the third kind: the line was well formed and
the record read fine, the pool says no (exit 1).

`--json` prints the record it acted on (or, for `list`, the rows in reading order) instead of the
sentence, so a caller that has to follow up with an id does not parse prose.
"""

from __future__ import annotations

import sys

from . import storage
from .storage import (RecordUnreadable, SparkError, VALID_STATUSES, missing_spark, new_spark,
                      read_sparks, write_sparks)
from .surface import EOL, UsageError, assemble, json_text, main as run_surface

#: The head of the usage page, and of every usage error's sentence.
USAGE_HEAD = 'usage: spark <verb> [options]'

USAGE_BLURB = [
    'the spark pool: ideas parked outside the graph, at `<root>/.superworker/sparks.json`.',
    'A spark carries no dependencies and never schedules. `promote` records what it turned into (a node id or a',
    'cycle name) without touching the graph; `done` marks one finished outside the pipeline; `drop` sets it aside;',
    '`list` reads the open sparks (`--all` puts the closed ones back).',
]

# ═══ The argument surface ════════════════════════════════════════════════════

#: The flags each verb knows: long spelling, how it takes a value, and the closed set of values.
FLAGS = {
    'note': {'long': '--note', 'kind': 'value'},
    'status': {'long': '--status', 'kind': 'value', 'choices': VALID_STATUSES},
    'all': {'long': '--all', 'kind': 'flag'},
    'node': {'long': '--node', 'kind': 'value'},
    'cycle': {'long': '--cycle', 'kind': 'value'},
    'json': {'long': '--json', 'kind': 'flag'},
}

#: One verb's option table and positional shape; `label` is the placeholder word the usage row spells.
SPECS = {
    'add': {'options': ['note', 'json'], 'positional': {'min': 1, 'max': 1, 'label': '<title>'}},
    'list': {'options': ['status', 'all', 'json'], 'positional': {'min': 0, 'max': 0}},
    'promote': {'options': ['node', 'cycle', 'json'],
                'positional': {'min': 1, 'max': 1, 'label': '<id>'}},
    'done': {'options': ['json'], 'positional': {'min': 1, 'max': 1, 'label': '<id>'}},
    'drop': {'options': ['json'], 'positional': {'min': 1, 'max': 1, 'label': '<id>'}},
}

# ═══ The pool's own reading order ════════════════════════════════════════════

#: What still needs a decision first, then what was turned into work, then what was finished
#: outside the pipeline, then what was set aside; newest first inside each. The four ranks are the
#: pool's own vocabulary, never a priority: a dropped spark is closed, and a record whose word is
#: outside the vocabulary reads as `open` -- nobody has closed it.
_STATUS_RANK = {'open': 0, 'promoted': 1, 'done': 2, 'dropped': 3}


def _state_of(spark: dict) -> str:
    word = spark.get('status')
    return word if word in _STATUS_RANK else 'open'


def _moment_of(spark: dict) -> str:
    """When the spark was parked, as the record carries it; an absent moment sorts last inside its
    group."""
    moment = spark.get('created_at')
    return moment if isinstance(moment, str) else ''


def _rank(spark: dict) -> int:
    return _STATUS_RANK[_state_of(spark)]


def _in_reading_order(sparks: list) -> list:
    """The rows in reading order: rank first, newest inside each rank, record order for equals --
    stable passes, each leaving the previous order alone within one key."""
    decorated = list(enumerate(sparks))
    decorated.sort(key=lambda cell: moment_sort_key(_moment_of(cell[1])), reverse=True)
    decorated.sort(key=lambda cell: _rank(cell[1]))
    return [spark for _index, spark in decorated]


def moment_sort_key(moment: str) -> str:
    """One moment as an ordering key: ISO seconds strings order lexicographically the same way they
    order in time, and an empty (unreadable) moment sorts last inside its group."""
    return moment if moment else '9999-12-31T23:59:59Z'


# ═══ Small output pieces ═════════════════════════════════════════════════════
# One structured answer and this surface's line ending are the skeleton's one copy
# (`surface.json_text` / `surface.EOL`): the verbs do not spell either of them a second time.


def _line_of(spark: dict) -> str:
    """One row of the human listing: the id a caller acts on, the state, the sentence, and -- when
    promoted -- what it became."""
    state = _state_of(spark)
    became = ''
    if state == 'promoted' and isinstance(spark.get('promoted_to'), str) and spark['promoted_to']:
        became = f'  -> {spark["promoted_to"]}'
    return f'{spark.get("id", "")}  {state}  {spark.get("title", "")}{became}'


# ═══ Verbs ═══════════════════════════════════════════════════════════════════

def cmd_add(args, ctx) -> str:
    title = args['positional'][0]
    record = new_spark(title, args['options'].get('note'))
    data = read_sparks(ctx['root'])
    data['sparks'][record['id']] = record
    write_sparks(ctx['root'], data)
    if args['options'].get('json'):
        return json_text(record)
    return f'Spark created: {record["id"]}{EOL}'


def cmd_list(args, ctx) -> str:
    """The pool's rows as `list` answers them: the default view is the open sparks, because a
    closed one (`promoted` / `done` / `dropped`) is a decision already made rather than a decision
    waiting, and a pool holding hundreds of closed ones would pour all of it into a caller that
    only asked what is live. `--all` puts the whole pool back, and `--status` names its own answer
    -- a caller who spells a state has said which view they want. The default says what it kept
    back in one parenthesized line after the rows; the `--json` answer carries no prose, because
    its array is what callers parse."""
    data = read_sparks(ctx['root'])
    pool = _in_reading_order(list(data['sparks'].values()))
    status = args['options'].get('status')
    open_only = status is None and args['options'].get('all') is not True
    view = [spark for spark in pool if _state_of(spark) == 'open'] if open_only else pool
    rows = view if status is None else [spark for spark in view if _state_of(spark) == status]
    if args['options'].get('json'):
        return json_text(rows)
    hidden = len(pool) - len(rows) if open_only else 0
    if rows:
        body = f'{EOL.join(_line_of(spark) for spark in rows)}{EOL}'
    else:
        body = f'No {"open " if hidden > 0 else ""}sparks.{EOL}'
    return f'{body}{_hidden_note(pool)}{EOL}' if hidden > 0 else body


def _hidden_note(sparks: list) -> str:
    """The one line a default listing leaves when it kept the closed sparks back: the counts, and
    the doors back to them."""
    promoted = 0
    done = 0
    dropped = 0
    for spark in sparks:
        state = _state_of(spark)
        if state == 'promoted':
            promoted += 1
        elif state == 'done':
            done += 1
        elif state == 'dropped':
            dropped += 1
    parts = [f'{count} {word}' for count, word in
             ((promoted, 'promoted'), (done, 'done'), (dropped, 'dropped')) if count > 0]
    return (f'(hidden {promoted + done + dropped} closed spark(s): {", ".join(parts)}; '
            'pass --all or --status promoted / done / dropped to see them)')


def _refusal_of(spark: dict) -> str | None:
    """The one state the closing verbs refuse: the pool is not reopened by a second `promote` /
    `drop` / `done`."""
    state = _state_of(spark)
    if state != 'promoted':
        return None
    became = spark.get('promoted_to')
    tail = f' (to "{became}")' if isinstance(became, str) and became else ''
    return f'spark "{spark.get("id", "")}" is already promoted{tail}'


def cmd_promote(args, ctx) -> str:
    spark_id = args['positional'][0]
    data = read_sparks(ctx['root'])
    spark = data['sparks'].get(spark_id)
    if spark is None:
        raise missing_spark(spark_id)
    already = _refusal_of(spark)
    if already is not None:
        raise SparkError(already)
    if _state_of(spark) == 'dropped':
        raise SparkError(f'spark "{spark_id}" is dropped: a dropped spark is not promoted')
    if _state_of(spark) == 'done':
        raise SparkError(f'spark "{spark_id}" is done: a done spark is not promoted')
    target = args['options'].get('node') if args['options'].get('node') is not None \
        else args['options'].get('cycle')
    spark['status'] = 'promoted'
    spark['promoted_to'] = target
    write_sparks(ctx['root'], data)
    if args['options'].get('json'):
        return json_text(spark)
    return f'Spark promoted: {spark_id} -> {target}{EOL}'


def cmd_done(args, ctx) -> str:
    spark_id = args['positional'][0]
    data = read_sparks(ctx['root'])
    spark = data['sparks'].get(spark_id)
    if spark is None:
        raise missing_spark(spark_id)
    already = _refusal_of(spark)
    if already is not None:
        raise SparkError(already)
    if _state_of(spark) == 'dropped':
        raise SparkError(f'spark "{spark_id}" is dropped: a dropped spark is not done')
    if _state_of(spark) == 'done':
        raise SparkError(f'spark "{spark_id}" is already done')
    spark['status'] = 'done'
    # Finished outside the pipeline: the idea claims no node or cycle association.
    spark['promoted_to'] = None
    write_sparks(ctx['root'], data)
    if args['options'].get('json'):
        return json_text(spark)
    return f'Spark done: {spark_id}{EOL}'


def cmd_drop(args, ctx) -> str:
    spark_id = args['positional'][0]
    data = read_sparks(ctx['root'])
    spark = data['sparks'].get(spark_id)
    if spark is None:
        raise missing_spark(spark_id)
    already = _refusal_of(spark)
    if already is not None:
        raise SparkError(already)
    if _state_of(spark) == 'dropped':
        raise SparkError(f'spark "{spark_id}" is already dropped')
    if _state_of(spark) == 'done':
        raise SparkError(f'spark "{spark_id}" is done: a done spark is not dropped')
    spark['status'] = 'dropped'
    # Set aside means no association is claimed any more: the field the promoted rows carry is
    # cleared.
    spark['promoted_to'] = None
    write_sparks(ctx['root'], data)
    if args['options'].get('json'):
        return json_text(spark)
    return f'Spark dropped: {spark_id}{EOL}'


# ═══ The command surface ═════════════════════════════════════════════════════

RUNNERS = {
    'add': cmd_add,
    'list': cmd_list,
    'promote': cmd_promote,
    'done': cmd_done,
    'drop': cmd_drop,
}

#: The verbs whose "read -> change -> write" runs exclusively: parking a spark, recording what one
#: became, marking one done, and setting one aside all change the same file, so each goes through
#: the pool's own ledger-lock write. The reading verb stays out: a write lands atomically, so a
#: read never needs the lock and must not wait behind one.
WRITING_VERBS = ('add', 'promote', 'done', 'drop')


def _line_check_add(parsed) -> None:
    title = parsed['positional'][0]
    if not isinstance(title, str) or not title.strip():
        raise UsageError(USAGE_HEAD,
                         'a spark needs a title: write the idea as the positional argument')


def _line_check_promote(parsed) -> None:
    node = parsed['options'].get('node')
    cycle = parsed['options'].get('cycle')
    if node is None and cycle is None:
        raise UsageError(USAGE_HEAD,
                         '--node <node-id> or --cycle <cycle-name>: a promoted spark records what '
                         'it became')
    if node is not None and cycle is not None:
        raise UsageError(USAGE_HEAD,
                         '--node and --cycle name one target each: give one of the two')
    target = node if node is not None else cycle
    if not isinstance(target, str) or not target.strip():
        raise UsageError(USAGE_HEAD, 'the target must be a node id or a cycle name')


def _with_pool_lock(ctx, body):
    """One writing verb's read -> change -> write, exclusive: the pool's record lock is the
    project's ledger lock (the same one the merge driver holds), held from the read through the
    landing, so a second writer -- another `spark` line, or a pull's write-back -- waits instead of
    erasing."""
    with storage.pool_lock(ctx['root']):
        return body()


_SURFACE = assemble(
    name='spark',
    head=USAGE_HEAD,
    blurb=USAGE_BLURB,
    flags=FLAGS,
    specs=SPECS,
    runners=RUNNERS,
    writing_verbs=WRITING_VERBS,
    with_write=_with_pool_lock,
    line_checks={'add': _line_check_add, 'promote': _line_check_promote},
)


def usage() -> str:
    """The `spark` usage page: verbs and flags, derived from the one table."""
    from . import surface
    return surface.usage(_SURFACE)


def main(argv: list, *, project) -> int:
    """One `spark` line, end to end: parse it, run it, print the answer; return the exit code."""
    ctx = {'root': storage.resolve_root(project)}
    try:
        answer = run_surface(_SURFACE, argv, ctx)
    except UsageError as e:
        print(str(e), file=sys.stderr)
        return 2
    except RecordUnreadable as e:
        # The one refusal that ends the word with code 2 and one `Nothing was run` sentence: the
        # line was well formed, the record under it does not read, and not one byte moved. A state
        # the pool refuses (`SparkError` below) stays exit 1 -- there the record read fine.
        verb = argv[0] if argv else '?'
        print(f'Error: spark {verb}: {e} Nothing was run, and the record is untouched '
              '-- `sw doctor` reports what is wrong.', file=sys.stderr)
        return 2
    except SparkError as e:
        print(f'Error: {e}', file=sys.stderr)
        return 1
    if isinstance(answer, str):
        print(answer, end='')
    return 0
