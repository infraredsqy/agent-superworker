#!/usr/bin/env python3
"""The contract checker of the cross-harness fixture, in the Python face of `check.mjs`: the same
validator for the record schemas in `schemas/`, zero dependencies beyond the standard library, so a
consumer with no Node (`sw`, this tree) can run the same checks.

    import check
    check.validate(schema, value)  # -> [] when valid, otherwise one string per problem

    python check.py <schema.json> <value.json>   # exit 0 valid / 1 invalid / 2 usage

This file is the harness's own addition to the vendored folder -- the folder's own files are the
read-only contract as the upstream repo ships them, and nothing of theirs is edited here. The
semantics are the port of `check.mjs`'s, over the same schema subset (type (a name or an array of
names), enum, const, properties, required, additionalProperties (false or a schema), items (a
schema), pattern (strings only, unanchored: `re.search`, matching ECMAScript's test), minimum
(numbers), minLength (strings), minItems (arrays)); unknown keywords ($id, description, $comment,
...) are ignored. Three places where the two languages could part ways, and what is done:

  * `enum` / `const` deep equality is structural, the way `check.mjs` reads it: JSON objects are
    unordered, so key order is nothing (arrays stay positional), and a boolean never equals a
    number (`True == 1` in Python, `true !== 1` in ECMAScript).
  * `integer` takes a whole-number float (`2.0`) as an integer, the way `Number.isInteger` does.
  * `pattern` hands the regex to `re` unchanged: every pattern the vendored schemas carry is
    written in the ASCII core both engines agree on (fully anchored `\\d{...}` shapes), and a
    pattern `re` cannot compile raises, the way an invalid ECMAScript regex would.
"""

from __future__ import annotations

import json
import re
import sys

__all__ = ['validate']

_PATTERNS: dict = {}


def _regex(pattern: str):
    """One compiled regex, kept for the process: the fixtures anchor their own patterns."""
    compiled = _PATTERNS.get(pattern)
    if compiled is None:
        compiled = re.compile(pattern)
        _PATTERNS[pattern] = compiled
    return compiled


def validate(schema, value, path='$') -> list:
    """`[]` when `value` is valid against `schema`, otherwise one string per problem."""
    errors = []
    _walk(schema, value, path, errors)
    return errors


def _walk(schema, value, path, errors) -> None:
    if not isinstance(schema, dict):
        return
    if 'type' in schema:
        names = schema['type'] if isinstance(schema['type'], list) else [schema['type']]
        if not any(_type_matches(name, value) for name in names):
            errors.append(f'{path}: expected type {" | ".join(names)}, got {_type_name(value)}')
            return                    # a wrong type makes the other checks noise
    if 'enum' in schema and not any(_same(choice, value) for choice in schema['enum']):
        errors.append(f'{path}: {_json_of(value)} is not one of {_json_of(schema["enum"])}')
    if 'const' in schema and not _same(schema['const'], value):
        errors.append(f'{path}: expected the constant {_json_of(schema["const"])}, '
                      f'got {_json_of(value)}')
    if _is_number(value) and 'minimum' in schema and value < schema['minimum']:
        errors.append(f'{path}: {value} is below the minimum {schema["minimum"]}')
    if isinstance(value, str) and 'minLength' in schema and len(value) < schema['minLength']:
        errors.append(f'{path}: shorter than the minimum length {schema["minLength"]}')
    if isinstance(value, str) and isinstance(schema.get('pattern'), str):
        # JSON Schema semantics: `pattern` is not anchored; fixture schemas anchor themselves.
        if _regex(schema['pattern']).search(value) is None:
            errors.append(f'{path}: {_json_of(value)} does not match {schema["pattern"]}')
    # `minItems` is its own keyword: it asks the array's length whether or not the schema also
    # declares `items` (the subset's header documents them as independent, so a schema may bound
    # an array of anything without spelling an item schema).
    if isinstance(value, list) and 'minItems' in schema and len(value) < schema['minItems']:
        errors.append(f'{path}: fewer than {schema["minItems"]} items')
    if isinstance(value, list) and isinstance(schema.get('items'), dict):
        for index, item in enumerate(value):
            _walk(schema['items'], item, f'{path}[{index}]', errors)
    if _is_plain_object(value):
        properties = schema.get('properties') or {}
        for name in schema.get('required') or []:
            if name not in value:
                errors.append(f'{path}: missing required key {_json_of(name)}')
        for name, item in value.items():
            if name in properties:
                _walk(properties[name], item, f'{path}.{name}', errors)
            elif schema.get('additionalProperties') is False:
                errors.append(f'{path}: unexpected key {_json_of(name)}')
            elif isinstance(schema.get('additionalProperties'), dict):
                _walk(schema['additionalProperties'], item, f'{path}.{name}', errors)


def _type_matches(name, value) -> bool:
    if name == 'object':
        return _is_plain_object(value)
    if name == 'array':
        return isinstance(value, list)
    if name == 'null':
        return value is None
    if name == 'string':
        return isinstance(value, str)
    if name == 'number':
        return _is_number(value)
    if name == 'integer':
        # A whole-number float counts: `Number.isInteger(2.0)` is true, and `json.load` hands a
        # literal like `2.0` over as a float.
        return (isinstance(value, int) and not isinstance(value, bool)) \
            or (isinstance(value, float) and value.is_integer())
    if name == 'boolean':
        return isinstance(value, bool)
    return False


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_plain_object(value) -> bool:
    return isinstance(value, dict)


def _type_name(value) -> str:
    if value is None:
        return 'null'
    if isinstance(value, bool):
        return 'boolean'
    if isinstance(value, str):
        return 'string'
    if _is_number(value):
        return 'number'
    if isinstance(value, list):
        return 'array'
    if isinstance(value, dict):
        return 'object'
    return type(value).__name__


def _same(left, right) -> bool:
    # A boolean never equals a number, whatever Python's `==` says about `True == 1`.
    if isinstance(left, bool) != isinstance(right, bool):
        return False
    # Structural equality, not textual: JSON objects are unordered, so key order is nothing --
    # two objects are the same value when they carry the same key set and pairwise-equal cells
    # (arrays stay positional). A full-text comparison would call a reordered object unequal and
    # report a false INVALID.
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_same(a, b) for a, b in zip(left, right))
    if isinstance(left, dict) and isinstance(right, dict):
        return set(left) == set(right) and all(_same(left[key], right[key]) for key in left)
    return left == right


def _json_of(value) -> str:
    """The ECMAScript `JSON.stringify` face of a JSON value: compact, unsorted, text as it is."""
    text = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    return text if len(text) <= 80 else f'{text[:77]}...'


# The CLI face: `python check.py <schema.json> <value.json>`.
if __name__ == '__main__':
    schema_path, value_path = sys.argv[1:3]
    if not schema_path or not value_path:
        print('usage: python check.py <schema.json> <value.json>', file=sys.stderr)
        sys.exit(2)
    with open(schema_path, 'r', encoding='utf-8') as handle:
        schema = json.load(handle)
    with open(value_path, 'r', encoding='utf-8') as handle:
        value = json.load(handle)
    problems = validate(schema, value)
    if not problems:
        print(f'{value_path}: valid against {schema_path}')
    else:
        for line in problems:
            print(f'{value_path}: INVALID — {line}', file=sys.stderr)
        sys.exit(1)
