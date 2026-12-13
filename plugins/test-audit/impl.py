"""The test-audit plugin's own implementation: the judgement, and the node's own text.

This file is loaded **by path**, on its own, from the folder it sits in (`plugin.json` beside it is
this plugin's declaration). It therefore imports nothing from the pipeline package: everything it
may touch arrives in the `ctx` it is handed (`plugin_host.Context`) --

    ctx.knob(name)            the effective value of one knob, from the whole resolution chain
    ctx.reading(key)          the number one declared reading answers: the ticket's
    ctx.nodes_inserted_by(id) the ids of the unresolved nodes (`todo` or `shelved`) one identity
                              inserted (the dedupe question, read off the node record's
                              `inserted_by` cell)
    ctx.declaration(__file__) this folder's own declaration, parsed by the engine
    ctx.spec_path(node_id)    where a node's own `spec.md` lands (this tree's layout, not ours)
    ctx.project / ctx.cycle / ctx.node_id / ctx.sig / ctx.dag / ctx.target

**This copy is this plugin's alone.** Pairing the declaration with the prose table below, comparing
the number against the line, assembling the offer, writing the node's title and body -- all of it
is here; the other one in the same batch of plugins (the one watching the issue pool) carries its
own copy of the same machinery: this thing is not shared between plugins, and it is not lifted into
the core either. The one piece that comes from outside is the declaration reading: it is the
engine's (`ctx.declaration(__file__)` -- the folder asks with its own implementation file and the
engine answers the parsed `plugin.json`, once per process), so this folder keeps no reader of its
own and the shape test below only reads the tables it takes out of that declaration. The core merges
names, looks for collisions, and turns an offer into a node in `insertion.py`. Whether this plugin
is asked at all is the host's two gates (its own `enable_knob`, and the declaration's `requires`
against the installed parents) -- no judgement of that lives here.

`offer(ctx)` is the whole of its contract with the core: it answers the insertion this plugin wants
now (a title, the dedupe identity, a text builder and the sentence saying why), or `None` -- the
common case. It never writes a file, never opens a session, and never raises for a missing number:
no readable number this pass answers `None`, which is what keeps a close without a crossing
byte-for-byte what it was before this plugin existed.

**The number is optional, and a garbled one reads as "not known this pass".** The line lives in the
line's own policies (`policies.test_seconds_limit`) or a wider layer of the chain, and the ticket
carries the wall clock the session measured. Reading a missing number as 0 would make a real debt
look paid off, so it is read as absent instead.
"""

from __future__ import annotations

# ── the declaration beside it ────────────────────────────────────────────────
# The names (which reading is taken, which line it is compared against, what the dedupe method is
# called) live in `plugin.json` and are never copied a second time here; the engine reads it
# (`ctx.declaration(__file__)`, the one seam every plugin folder takes its own declaration from) and
# this file only pairs the answer with the prose below. A declaration that cannot be read equals no
# judgement this round for this plugin (the same path as blowing up inside `offer`).


#: What this plugin's reading measures, in the words the generated spec shows a reader. The
#: declaration owns the mechanical half (which line it is compared against, which dedupe method);
#: this owns the prose only, and a metric the declaration names but this table does not know is
#: simply not judged (the doctor is where a declaration that names an unknown reading is reported).
#:
#: `where` says how the number was obtained, so a node handed one knows whether to go and measure or
#: to go and look. `subject` / `criterion` / `remedy` are the mechanical completion rule the spec
#: carries: what is being pulled back under the line, what the next close must read, and what to run
#: to see it.
PROSE = {
    'test_seconds': {
        'unit': 's',
        'subject': 'the default single-round verification wall clock (seconds)',
        'where': 'the note\'s `outputs.reading.test_seconds` (measured by the session that ran the '
                 'default verification command: fast lane if split, otherwise full suite)',
        'criterion': 'the next closing note\'s `reading.test_seconds` must be **below**',
        'remedy': 'run the default verification command the project docs settle on (fast lane if '
                  'split, otherwise full suite) and **measure** it (never estimate), then report '
                  'the measured seconds in the note',
    },
}


# ── the reading: what the worker reported ────────────────────────────────────

def _number(value) -> float | None:
    """One reading, or `None`.

    A number is a number and nothing else: a bool is not one (it is the JSON spelling of a decision,
    not a measurement), and a string is not parsed -- guessing a number out of a worker's prose is
    how a threshold ends up firing on the wrong evidence.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


# ── the metric: the declaration's names, this file's prose ───────────────────

def metrics(decl: dict) -> list:
    """The declared metric, merged with the prose above, in the declaration's own order.

    A metric whose reading has no prose here cannot be written into a node and is left out. The
    source cell is checked for its shape only, the same half the sibling plugin (the one watching
    the issue pool) checks: a reading that names no source is not served (the doctor reports it),
    so this metric is not judged. No fallback source is invented, and the cell rides on nothing:
    the metric answers `reading` / `line` / `method`. Whether the core serves the word the cell
    does name is the registry's question, and it is the doctor's to report.
    """
    readings = decl.get('readings') or {}
    declared = decl.get('metrics') or {}
    out = []
    for key, spec in declared.items():
        prose = PROSE.get(key)
        if not isinstance(spec, dict) or prose is None:
            continue
        reading = readings.get(key) if isinstance(readings.get(key), dict) else {}
        if not isinstance(reading.get('source'), str):
            continue
        out.append({**prose, **spec, 'reading': key})
    return out


# ── the judgement ────────────────────────────────────────────────────────────

def _wired(metric: dict, values: dict, lines: dict):
    """(value, line) for one metric, or `None` when either half is missing.

    The comparison is `>=`: the line is the last acceptable number, so reading exactly the line means
    the debt is at its limit and the insertion opens.
    """
    value = values.get(metric['reading'])
    if value is None:
        return None
    line = lines.get(metric['line'])
    if line is not None and value >= line:
        return value, line
    return None


def offer(ctx):
    """The insertion this plugin wants now, or `None` (the common case).

    `None` covers every way the plugin stays shut: no number for the metric, no line on this line, a
    number under its line, and this metric's node still open on the graph -- one identity has one
    live node at a time (the dedupe reads the `inserted_by` cell the landed node carries). Whether
    this plugin is asked at all is not one of them: the host's two gates (its own `enable_knob`, and
    the declaration's `requires` against the installed parents) are answered before this door is
    knocked on.
    """
    decl = ctx.declaration(__file__)
    if not decl:
        return None
    declared = metrics(decl)
    if not declared:
        return None
    lines = {}
    for metric in declared:
        value = ctx.knob(metric['line'])
        if value is not None:
            lines[metric['line']] = value
    if not lines:
        # No line in force anywhere on the chain: the close's answer is `None`. (The declaration's
        # own `default` is the chain's last layer, so a project that states nothing still reads the
        # shipped line here.)
        return None
    values = {}
    for metric in declared:
        got = _number(ctx.reading(metric['reading']))
        if got is not None:
            values[metric['reading']] = got
    if not values:
        return None
    for metric in declared:
        got = _wired(metric, values, lines)
        if got is None:
            continue
        if ctx.nodes_inserted_by(metric['method']):
            # One identity, one live node: while this metric's node is still open, the next
            # crossing waits.
            continue
        value, line = got
        hit = {**metric, 'value': value, 'at': line}
        hit['title'] = title(hit)
        # A CALLABLE, not the text: the node's uuid decides where its spec lands, and the uuid does
        # not exist until the node has been created (`insertion.mint`).
        hit['spec_of'] = lambda node_id, _hit=hit: spec(_hit, ctx.spec_path(node_id))
        return _offer(ctx, hit)
    return None


#: The rehearsal face (`plugin_host.DOORS`): this whole judgement reads -- the knob chain, the
#: ticket's number, the dedupe question -- and writes nothing, so the rehearsal asks the same
#: function and the same question answers the same way.
offer_preview = offer


def _shown(value: float, unit: str) -> str:
    """One number as the reader sees it: an integer stays an integer, a fraction stays a fraction."""
    return f'{value:g}{unit}'


def _offer(ctx, hit: dict) -> dict:
    """The one crossing, as the core reads it: what to insert, and the words around it."""
    target = ctx.target or {}
    target_id = target.get('id') or ''
    closed = ctx.node_id or ''
    cycle_id = (ctx.cycle or {}).get('id')
    reading = _shown(hit['value'], hit['unit'])
    line = _shown(hit['at'], hit['unit'])
    note = (f'{hit["subject"]} read {reading}, over the line {line} in force for this close '
            f'(the `{hit["line"]}` knob): a node is inserted between the just-closed {closed[:8]} '
            f'and the {target.get("title") or target_id} it had picked. No session was opened, '
            f'and the inserted node is not claimed: the next pick takes it by the usual ranking. '
            f'After committing and pushing: '
            f'`sw advance --cycle {cycle_id} --json`.')
    return {
        'title': hit['title'],
        # The dedupe identity: the node's `inserted_by` cell carries it once landed, and one
        # identity has one live node at a time. The metric's method is the identity, exactly as the
        # declaration names it. Which line runs the node is the coloring's answer (the core colors
        # every landed insertion into the asking line's subgraph), not a word on the node.
        'identity': hit['method'],
        'spec_of': hit['spec_of'],
        'why': f'{hit["reading"]} = {reading} (line {line})',
        'note': note,
    }


# ── the node's own text ──────────────────────────────────────────────────────

def title(hit: dict) -> str:
    """The node's title: which measurement and which line, in one line a human reads in the DAG."""
    return (f'Maintenance: {hit["subject"]} = {_shown(hit["value"], hit["unit"])}, '
            f'over the line {_shown(hit["at"], hit["unit"])}')


def _closing_reading(hit: dict) -> str:
    """What the next judgement of this debt reads: the wall clock can only be measured by the session
    that ran the verification, and the printed ticket form points that slot out."""
    return ('- in the note\'s `-o`, carry `"reading": {"' + hit['reading'] + '": <measured number>}`'
            ' (the form points this slot out), so the next close can judge whether it is back '
            'under the line.\n')


def spec(hit: dict, spec_path: str) -> str:
    """The generated spec: why this node exists, what its scope is, which skill owns it, and how it is
    judged done.

    Written by the tool, not by the session that will run it -- the whole point is that the judgement
    was mechanical, so the node cannot be handed the judgement as well. What it does carry is the one
    thing a worker cannot derive: which measurement was read, what it read, and where the line is.

    No function name, file path or line number from the project appears here: which files move is the
    node's own business, and a template that guessed would be a template that lied.
    """
    return (
        '# Maintenance node (generated by the tool)\n'
        'This node\'s spec is generated by a conduct plugin and copied verbatim; it says **why this '
        'node was inserted**, **the scope of this one pass**, **how to do it**, and **the completion '
        'rule fixed from the start**.\n'
        '\n'
        '## Why this node was inserted\n'
        '\n'
        f'- metric: {hit["subject"]}\n'
        f'- where this number comes from: {hit["where"]}\n'
        f'- read at the close: **{_shown(hit["value"], hit["unit"])}**\n'
        f'- the line in force for this close: **{_shown(hit["at"], hit["unit"])}** '
        f'(the `{hit["line"]}` knob; it may be stated on the line, the project, the machine or a '
        f'node, and the value the close read is the one that counts)\n'
        '- this plugin is project-level: maintenance debt belongs to no line and has no edge in '
        'the graph, so the ranking always pushes it to the bottom; the close therefore inserts it '
        'against the line in force for that close.\n'
        '\n'
        '## Scope\n'
        '\n'
        '- **this pass does one thing only**: pull this one metric back under the line. No adding '
        'plugins on the side, no refactoring on the side, no cleanup unrelated to this metric.\n'
        '- another metric crossing its line, or other work in the graph being more urgent, is '
        'outside this node\'s scope -- whoever crosses comes in for a pass of their own.\n'
        '- the size of the change follows the criterion: keep going while it fails, stop when it '
        'passes.\n'
        '\n'
        '## How to do it\n'
        '\n'
        f'- `method: {hit["method"]}` (how to run it: `~/.zcode/skills/{hit["method"]}/SKILL.md`; '
        'that skill declares who runs it, and this spec only points at it)\n'
        '- respect the active `test_audit_delete` (`conservative` / `strict`) and '
        '`test_audit_split` (`on` / `off`) knobs; if those constraints prevent pulling the reading '
        'under the line, report `failed` with the measured seconds and leave this debt out in the '
        'open.\n'
        '\n'
        '## Completion rule (mechanically judgeable)\n'
        '\n'
        f'- {hit["criterion"]} {_shown(hit["at"], hit["unit"])}.\n'
        f'- how to see this number: {hit["remedy"]}.\n'
        '- if the criterion fails, do **not** report `completed`; report `failed` and write the '
        'number you read in `-s`, leaving this debt out in the open for a human.\n'
        '\n'
        '## Closing out\n'
        '\n'
        'Follow the "closing out" section of sw-conduct: get a freshly printed note form, then '
        'write the note -> close -> commit and push -> dispatch.\n'
        + _closing_reading(hit) +
        f'\n(this spec lands at: {spec_path})\n'
    )
