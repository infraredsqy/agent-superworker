# Cross-harness contract fixture

The shared, platform-neutral contract for the `.superworker/` disk records and the public word
list. It exists so that several harnesses — this repo's plugin, a future `antigravity-superworker`
plugin, and the platform-agnostic Python `sw` command-line tool — can each read and write the same
record tree without the shapes or the vocabulary drifting apart.

Everything in this folder is a **read-only contract sample**: consume it (copy, read, validate
against it), never treat it as writable state. This folder is self-contained — it references
nothing outside itself — so an external repository can vendor it as it is.

## What is here

| Path | Meaning |
|---|---|
| `schemas/node-record.schema.json` | One node record: the value under `ideas.json` → `nodes.<id>` |
| `schemas/cycle-record.schema.json` | One work line: an entry of the `cycles` list in `state.json` |
| `schemas/issue-record.schema.json` | One issue record: the value under `issues/issues.json` → `issues.<id>` |
| `schemas/issue-ledger.schema.json` | The whole `issues/issues.json` document |
| `schemas/handoff-record.schema.json` | One handoff ticket: the whole file `signals/<cycle>/<node>.json` |
| `schemas/session-note.schema.json` | One session file: the whole file `meta/sessions/<node>.json` |
| `records/*.json` | One synthetic sample per record, valid against its schema |
| `words.json` | The public word list: the program name, the verbs, the groups' verbs, the words about the process itself, and the help words |
| `check.mjs` | A zero-dependency validator for these schemas (`node check.mjs <schema> <value>`; `validate(schema, value)` returns `[]` when valid) |

## The record tree these schemas describe

```
<project>/.superworker/
  state.json                 { "cycles": [ cycle-record, ... ] }
  ideas.json                 { "nodes": { "<id>": node-record } }
  issues/issues.json         issue-ledger (one issue per table key, the id repeated in the record)
  signals/<cycle>/<node>.json  handoff-record (one whole file per ticket)
  meta/sessions/<node>.json    session-note (one whole file per node)
  config.json                project-layer settings (not covered here)
  nodes/<node>/              node directory: spec.md, run doc, temp/ (not covered here)
```

A node record's id is its key in the `nodes` table, not a field of the record; a cycle record
carries its id as a field inside the `cycles` list. Optional keys land only when their condition
holds (for example `weight` is written only for `light`, `completed_at` only once completed); by
default no optional key is written.

## Vocabulary notes

- Statuses: node `todo | shelved | completed`; line-step and handoff `completed | failed |
  stopped` (a handoff ticket never carries another word); issue `open → acknowledged → resolving →
  resolved`, or `rejected`.
- Severities `P0 P1 P2 P3` (P0 the heaviest); decisions `autofix | external | unknown`; sources
  `scan | manual | conduct`.
- Timestamps: the **seconds** shape `2026-01-01T00:00:00Z` (lines, handoff tickets, session files)
  and the **microsecond** shape `2026-01-01T00:00:00.000000Z` (node records, issue records). Both
  are UTC with a literal `Z`. Nullable moments use `null`, never a made-up timestamp.
- Session-note entries carry the `host` word of the implementation that opened the session
  (today's engine writes `dsh`). A reader treats any other spelled word as legacy data, never an
  error; writers write their own host.
- A cycle's `policies` object is the one place plugin-declared knobs may add their own keys.

## Byte rules of a record

Two-space indent, UTF-8, LF line endings on every platform, no trailing newline. The `ideas.json`
and `issues.json` documents write their keys deeply sorted; `state.json` keeps construction order.
These byte habits are informational here — the schemas lock the shapes, this repo's suite locks the
bytes its own writer produces.

## Validating

```sh
node check.mjs schemas/node-record.schema.json records/node-record.json
```

The validator understands a small JSON-Schema subset (`type`, `enum`, `const`, `properties`,
`required`, `additionalProperties`, `items`, `pattern`, `minimum`, `minLength`, `minItems`); every
schema in `schemas/` stays inside that subset, so any standard JSON-Schema validator can also read
them. Keep new schema work inside the same subset.
