#!/usr/bin/env python3
# split 的切分脚手架：按行段把源文件切成子目录里的多个新文件。
# 源文件只读不改；没被任何 range 认领的行留在原文件（部分拆分即天然支持）。
#
# 用法：
#   python slice.py --source <源文件> --plan <plan.json> [--dry-run]
#
# plan 格式：
#   {
#     "outDir": "play",                 # 必填，产物子目录，相对源文件所在目录，自动创建
#     "parts": [
#       {
#         "range": [41, 210],           # 必填，1-based 闭区间
#         "file": "parser.py",          # 必填，相对 outDir，一个文件只吃一个 range
#         "header": "from y import x"   # 可选，字符串或字符串数组，写在产物开头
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
                fail(f'{token} 缺值')
            args[token[2:]] = value
        else:
            fail(f'未知参数 {token}')
        index += 1
    if not args.get('source'):
        fail('缺 --source <源文件>')
    if not args.get('plan'):
        fail('缺 --plan <plan.json>')
    return args


def check_rel_path(path, what: str) -> None:
    if not isinstance(path, str) or len(path) == 0:
        fail(f'{what} 必须是非空字符串')
    if Path(path).is_absolute() or re.match(r'^[A-Za-z]:', path):
        fail(f'{what} 不允许绝对路径：{path}')
    if '..' in re.split(r'[\\/]', path):
        fail(f'{what} 不允许 ..：{path}')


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
        fail(f'读不到源文件 {source_path}')
    try:
        plan = json.loads(plan_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        fail(f'读不出 plan JSON {plan_path}')
    if not isinstance(plan, dict):
        fail('plan 必须是 JSON 对象')

    check_rel_path(plan.get('outDir'), 'plan.outDir')
    parts_raw = plan.get('parts')
    if not isinstance(parts_raw, list) or not parts_raw:
        fail('plan.parts 必须是非空数组')

    eol = '\r\n' if '\r\n' in raw else '\n'
    lines = re.split(r'\r?\n', raw)
    line_count = len(lines) - 1 if raw.endswith('\n') else len(lines)

    parts = []
    for i, p in enumerate(parts_raw):
        label = f'parts[{i}]'
        if not isinstance(p, dict) or not isinstance(p.get('range'), list) \
                or len(p['range']) != 2:
            fail(f'{label}.range 必须是 [起, 止]')
        a, b = p['range']
        for n in (a, b):
            if isinstance(n, bool) or not isinstance(n, int):
                fail(f'{label}.range 必须是整数：[{a}, {b}]')
        if a < 1 or a > b or b > line_count:
            fail(f'{label}.range 越界：[{a}, {b}]，源文件共 {line_count} 行')
        check_rel_path(p.get('file'), f'{label}.file')
        parts.append({'a': a, 'b': b, 'file': p['file'],
                      'header': header_lines(p.get('header')), 'label': label})

    parts.sort(key=lambda part: part['a'])
    for prev, cur in zip(parts, parts[1:]):
        if cur['a'] <= prev['b']:
            fail(f'range 重叠：{prev["label"]} [{prev["a"]}, {prev["b"]}] 与 '
                 f'{cur["label"]} [{cur["a"]}, {cur["b"]}]')
    # Windows / macOS 文件系统不区分大小写：重名判定按小写归一比较，Parser.py 与 parser.py 算同一目标。
    seen = set()
    for p in parts:
        key = p['file'].lower()
        if key in seen:
            fail(f'目标文件重复：{p["file"]}（一个文件只吃一个 range，要拆两段就先切后并）')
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

    mode = 'dry-run（未写盘）' if args['dry_run'] else '已写出'
    print(f'slice {mode}：{len(parts)} 个产物 → {out_root}')
    for file, span, count in rows:
        print(f'  {file:<32}{span:<14}{count} 行')
    print(f'  留在原文件：{line_count - claimed} 行（源文件共 {line_count} 行）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
