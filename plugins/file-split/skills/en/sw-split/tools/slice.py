#!/usr/bin/env python3
# Slice scaffolding: cut a source file into a subdirectory of new files, by line range.
# The source file is read only and never rewritten; lines no range claims stay in the original
# file (a partial split is the natural case).
#
# Usage:
#   python slice.py --source <source file> --plan <plan.json> [--dry-run]
#
# Plan shape:
#   {
#     "outDir": "play",                 # required, product subdirectory, relative to the source
#                                       # file's directory, created as needed
#     "parts": [
#       {
#         "range": [41, 210],           # required, 1-based inclusive
#         "file": "parser.py",          # required, relative to outDir; one file takes one range
#         "header": "from y import x"   # optional, a string or a list of strings, written at the
#                                       # top of the product
#       }
#     ]
#   }

from __future__ import annotations

import json
import re
import sys
from pathlib import Path


def fail(msg: str) -> None:
    print(f'slice: {msg}', file=sys.stderr)
    sys.exit(1)


def parse_args(argv: list) -> dict:
    args = {'dry_run': False}
    index = 0
    while index < len(argv):
        token = argv[index]
        if token == '--dry-run':
            args['dry_run'] = True
        elif token in ('--source', '--plan'):
            index += 1
            value = argv[index] if index < len(argv) else None
            if not value:
                fail(f'{token} needs a value')
            args[token[2:]] = value
        else:
            fail(f'unknown argument {token}')
        index += 1
    if not args.get('source'):
        fail('--source <source file> is missing')
    if not args.get('plan'):
        fail('--plan <plan.json> is missing')
    return args


def check_rel_path(path, what: str) -> None:
    if not isinstance(path, str) or len(path) == 0:
        fail(f'{what} must be a non-empty string')
    if Path(path).is_absolute() or re.match(r'^[A-Za-z]:', path):
        fail(f'{what} must not be an absolute path: {path}')
    if '..' in re.split(r'[\\/]', path):
        fail(f'{what} must not carry ..: {path}')


def header_lines(header) -> list:
    if header is None:
        return []
    pieces = header if isinstance(header, list) else [header]
    return [line for piece in pieces for line in str(piece).splitlines()]


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    args = parse_args(list(sys.argv[1:] if argv is None else argv))
    source_path = Path(args['source']).resolve()
    plan_path = Path(args['plan']).resolve()

    try:
        raw = source_path.read_text(encoding='utf-8')
    except (OSError, ValueError):
        fail(f'cannot read the source file {source_path}')
    try:
        plan = json.loads(plan_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        fail(f'cannot read the plan JSON {plan_path}')
    if not isinstance(plan, dict):
        fail('the plan must be a JSON object')

    check_rel_path(plan.get('outDir'), 'plan.outDir')
    parts_raw = plan.get('parts')
    if not isinstance(parts_raw, list) or not parts_raw:
        fail('plan.parts must be a non-empty array')

    eol = '\r\n' if '\r\n' in raw else '\n'
    lines = re.split(r'\r?\n', raw)
    line_count = len(lines) - 1 if raw.endswith('\n') else len(lines)

    parts = []
    for i, p in enumerate(parts_raw):
        label = f'parts[{i}]'
        if not isinstance(p, dict) or not isinstance(p.get('range'), list) \
                or len(p['range']) != 2:
            fail(f'{label}.range must be [start, end]')
        a, b = p['range']
        for n in (a, b):
            if isinstance(n, bool) or not isinstance(n, int):
                fail(f'{label}.range must be integers: [{a}, {b}]')
        if a < 1 or a > b or b > line_count:
            fail(f'{label}.range is out of bounds: [{a}, {b}], the source file has '
                 f'{line_count} lines')
        check_rel_path(p.get('file'), f'{label}.file')
        parts.append({'a': a, 'b': b, 'file': p['file'],
                      'header': header_lines(p.get('header')), 'label': label})

    parts.sort(key=lambda part: part['a'])
    for prev, cur in zip(parts, parts[1:]):
        if cur['a'] <= prev['b']:
            fail(f'ranges overlap: {prev["label"]} [{prev["a"]}, {prev["b"]}] and '
                 f'{cur["label"]} [{cur["a"]}, {cur["b"]}]')
    # Windows / macOS file systems are case-insensitive: duplicate targets compare lower-cased, so
    # Parser.py and parser.py count as the same target.
    seen = set()
    for p in parts:
        key = p['file'].lower()
        if key in seen:
            fail(f'duplicate target file: {p["file"]} (one file takes one range; to cut two '
                 'ranges, split first and join after)')
        seen.add(key)

    out_root = source_path.parent / plan['outDir']
    if not args['dry_run']:
        out_root.mkdir(parents=True, exist_ok=True)

    claimed = 0
    rows = []
    for p in parts:
        body = p['header'] + lines[p['a'] - 1:p['b']]
        target = out_root / p['file']
        rows.append((p['file'], f'[{p["a"]}, {p["b"]}]', len(body)))
        claimed += p['b'] - p['a'] + 1
        if not args['dry_run']:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(eol.join(body) + eol, encoding='utf-8', newline='')

    mode = 'dry run (nothing written)' if args['dry_run'] else 'written'
    print(f'slice {mode}: {len(parts)} product(s) -> {out_root}')
    for file, span, count in rows:
        print(f'  {file:<32}{span:<14}{count} lines')
    print(f'  left in the original file: {line_count - claimed} lines '
          f'(the source has {line_count} lines)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
