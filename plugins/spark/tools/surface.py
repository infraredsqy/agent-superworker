"""The spark command surface's mechanics: split a line into flags and positional arguments, check
the positional count, decide the closed-set refusals, render the usage page from the same tables,
and run the writing verbs under the pool's own lock. The words -- which verbs and flags exist, what
each does to the pool -- stay in `commands.py`, which hands its tables to `assemble` and runs the
assembled `main` as its command entry point.

A refusal about how the line was written (an unknown verb, a flag the verb does not take, the wrong
positional count, a value outside a closed set, a line that names no target) is a `UsageError`: it
carries `code: 2` -- the same code the core's own parser answers a refused line with -- and is
answered with the usage page. A failure about the record splits in two, and the runner tells the
two apart: a record that does not read is the record-refusal's own code (2, one `Nothing was run`
sentence), while a state the record is already in (`not found`, `already promoted`) is the word
having run and lost -- exit 1.

A writing verb's own-content checks run after the line is parsed and BEFORE the lock is taken: a
refused line reaches no record, so it cannot bring the lock's own directory into being on its way.
"""

from __future__ import annotations

import json

#: The line ending of the text a command hands back to a person (stdout and the usage page). The
#: answers are printed through a text pipe, which carries the platform's own ending; a record on
#: disk is LF on every platform.
EOL = '\n'


def json_text(value) -> str:
    """One structured answer, spelled the record's way: two-space indent and this surface's line
    ending. The surface skeleton owns the answer's text shape -- the verbs only pick what goes into
    it -- so every `--json` answer this word prints is one spelling."""
    return f'{json.dumps(value, ensure_ascii=False, indent=2)}{EOL}'


class UsageError(Exception):
    """A refusal about how the line was written, never about what the record holds: `code = 2`,
    answered with the usage page."""

    code = 2

    def __init__(self, head: str, sentence: str):
        super().__init__(f'{head}{EOL}{EOL}{sentence}')
        self.head = head
        self.sentence = sentence


def assemble(*, name: str, head: str, blurb: list, flags: dict, specs: dict, runners: dict,
             writing_verbs: tuple, with_write, line_checks: dict | None = None) -> dict:
    """One command surface from its tables. `writing_verbs` without `with_write` is an assembly
    mistake and is refused here -- a writing verb that could not take its lock would be a silent
    writer."""
    if writing_verbs and with_write is None:
        raise TypeError(f'the command surface of {name} names writing verbs but hands in no withWrite')
    for word, verb_spec in specs.items():
        if verb_spec['positional']['min'] > 0 and not verb_spec['positional'].get('label'):
            raise TypeError(f'the command surface of {name}: {word} takes positional arguments '
                            'but names no placeholder word')
    return {'name': name, 'head': head, 'blurb': blurb, 'flags': flags, 'specs': specs,
            'runners': runners, 'writing': set(writing_verbs), 'with_write': with_write,
            'line_checks': line_checks or {}}


def usage(surface: dict) -> str:
    """The usage page: the verbs and their flags, derived from the one table."""
    flags = surface['flags']
    lines: list = [surface['head'], '']
    if surface['blurb']:
        lines.extend(surface['blurb'])
        lines.append('')
    for word, verb_spec in surface['specs'].items():
        pos = verb_spec['positional']
        positional = '' if pos['min'] == 0 else f' {pos["label"]}'
        cells = ' '.join(_flag_usage(flags[key]) for key in verb_spec['options'])
        lines.append(f'  {word}{positional}' + (f' {cells}' if cells else ''))
    lines.append('')
    return EOL.join(lines)


def _flag_usage(cell: dict) -> str:
    tail = '' if cell['kind'] == 'flag' else ' <value>'
    return f'[{cell["long"]}{tail}]'


def _looks_like_flag(token: str) -> bool:
    """Whether this token counts as a flag (a negative number like `-1` is a value, not a flag)."""
    return token.startswith('-') and len(token) > 1 and not token[1].isdigit()


def parse_args(surface: dict, argv: list, verb_spec: dict) -> dict:
    """Split one verb's rest into flags and positionals; a token the verb does not know is refused
    on the spot."""
    flags = surface['flags']
    name = surface['name']
    options: dict = {}
    positional: list = []
    index = 0
    while index < len(argv):
        token = argv[index]
        if token == '--':
            positional.extend(argv[index + 1:])
            break
        matched = None
        if token.startswith('--'):
            bare = token.split('=', 1)[0]
            matched = next((key for key in verb_spec['options'] if flags[key]['long'] == bare), None)
        if matched is None:
            if _looks_like_flag(token):
                raise UsageError(surface['head'],
                                 f'unrecognized argument: {token} (run `{name} help` for the flags '
                                 'this verb takes)')
            positional.append(token)
            index += 1
            continue
        cell = flags[matched]
        inline = token.split('=', 1)[1] if '=' in token else None
        if cell['kind'] == 'flag':
            if inline is not None:
                raise UsageError(surface['head'], f'argument {cell["long"]}: takes no value')
            options[matched] = True
            index += 1
            continue
        raw = inline
        if raw is None:
            index += 1
            raw = argv[index] if index < len(argv) else None
        if raw is None:
            raise UsageError(surface['head'], f'argument {cell["long"]}: expected one value')
        if cell.get('choices') is not None and raw not in cell['choices']:
            raise UsageError(surface['head'],
                             f'invalid {matched} "{raw}", valid: {", ".join(sorted(cell["choices"]))}')
        options[matched] = raw
        index += 1
    pos = verb_spec['positional']
    if not (pos['min'] <= len(positional) <= pos['max']):
        wanted = f'{pos["min"]}' if pos['min'] == pos['max'] else f'{pos["min"]} to {pos["max"]}'
        raise UsageError(surface['head'],
                         f'this verb wants {wanted} positional argument(s), got {len(positional)} '
                         f'(run `{name} help`)')
    return {'options': options, 'positional': positional}


def main(surface: dict, argv: list, ctx) -> object:
    """The command's entry point: the first entry of argv is the verb. The line is parsed, its
    content checks decided, and a writing verb run under the pool's own lock; the runner's answer is
    the text a person reads."""
    name = surface['name']
    if not argv or argv[0] in ('help', '--help', '-h'):
        return usage(surface)
    spoken = argv[0]
    runner = surface['runners'].get(spoken)
    if runner is None:
        raise UsageError(surface['head'], f'unrecognized command "{spoken}" (run `{name} help`)')
    if len(argv) > 1 and argv[-1] in ('--help', '-h'):
        return usage(surface)
    parsed = parse_args(surface, argv[1:], surface['specs'][spoken])
    if spoken in surface['writing']:
        # What the line itself must carry is decided here, still outside the lock: a refused line
        # reaches no record, so it cannot bring the lock's own directory into being on its way.
        check = surface['line_checks'].get(spoken)
        if check is not None:
            check(parsed)
        return surface['with_write'](ctx, lambda: runner(parsed, ctx))
    return runner(parsed, ctx)
