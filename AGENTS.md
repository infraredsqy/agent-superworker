# agent-superworker — sw: tools and skills for an agent execution pipeline

> This file (AGENTS.md / CLAUDE.md) must not exceed 100 lines.

Read before working: [`tools/conduct/AGENTS.md`](tools/conduct/AGENTS.md) — the conduct tool's
development discipline (the dispatch path is live ammunition).

- docs/ — the contracts' one source: state and advancing, dispatch and authentication, how a line
  owns its work (explicit subgraph coloring; read before changing conduct's behaviour)
- fixtures/ — the cross-harness contract for the `.superworker/` records and the public word list
  (`cross-harness/`: self-contained, read-only, vendored as-is from dsh-superworker; read when
  aligning the disk format with another implementation)
- skills/ — one skill tree per language, `skills/<lang>/`: the `sw-*` skills plus one copy of the
  `shared/superworker/` common cards each; `install.ps1 -SkillsFor zcode` picks a tree and links it
  into `~/.zcode/skills` by junction (a run without `-SkillsFor` links nothing). A skill bound to a
  plugin is not here: it lives in that plugin's own folder
  (`plugins/<name>/skills/<lang>/<method>/`) and is linked too, so it is installed and removed with
  the plugin.
  Common cards are named after themselves (`philosophy.md`, `subagents.md`, `talking.md`, …) —
  `AGENTS.md` / `CLAUDE.md` are host-reserved names, case-insensitive: whichever directory one
  falls into, the host injects it as instructions into every session that starts work there
- tools/ — the `sw` command and its implementation: the `bin/` entry, the `conduct/` pipeline, the
  `dag/` graph, `shared/` for the pieces used across tools (libraries only, no entries). A tool a
  plugin ships is not here either: it lives in that plugin's own folder (`plugins/<name>/tools/`)
- install.ps1 — install and self-check: link the skills into the host you name with `-SkillsFor`,
  put `sw` on PATH; idempotent, re-running repairs it
- .gitignore — the blocklist for workspace litter

## This checkout is the running tool

- `sw` is on PATH, and on a ZCode install `~/.zcode/skills` holds junctions into here: saving a
  file under `tools/` or `skills/` changes what every other project's session reads, at that moment.
  Do that work in a worktree instead (`git worktree add`), run the suite there, and merge back; the
  main tree stays a version that works. A pipeline node already forks (`worktree_mode` defaults to
  `fork`) — this is about a session that works here outside a node.
- Inside a worktree, run this checkout's own entry by path (`python <worktree>\tools\bin\sw.py`):
  the `sw` on PATH still runs the main tree's copy.

## Documentation discipline

- Docs state what is, and their wording follows the code and the tests (where a mode's human
  confirmation point sits, what a call line looks like, which kinds of `ask_user` there are —
  `tools/conduct`'s behaviour is the authority). Change the behaviour, change the docs in the same
  commit.
- No history, no "this used to be called X"; counts, timings and other readings are run and filled
  in on the spot, never copied into prose.
- At the 100-line cap, abstract or prune — never cram several clauses onto one line to game the
  limit.
- **Docs do not copy code**: field names, commands and flags, constants, file lists, word lists
  live in exactly one place, the code (or `--help`); a doc carries the design intent, the criteria
  and the "why it is set this way". The same thing is not stated twice in one doc either.
- A call line a doc or skill quotes is taken from the tool's own mouth — `--help` or the code — at
  writing time, never from memory; a line the tool would reject does not go in.
- References name the file and the section, never a section number or a line number — and not one
  code comment points at a doc.
- **A skill's docs and its anti-patterns connect through one door only**: the docs under `skills/`
  (`SKILL.md` and the role cards) must not cite any anti-pattern entry. A criterion they need
  belongs in their own file: an entry being pointed at either moves into that doc and out of the
  anti-patterns, or the pointer goes. The anti-patterns are found only through the one sentence
  "check yourself against this before starting", which sits in the Anti-patterns section at the end
  of the doc that carries them — written once, in one place.
- **One criterion, one home**: the anti-patterns keep the symptom, the instance and the correction
  signal; "why it is dangerous" is criteria text and stays out the same way. Criteria live in the
  skill's docs — wherever a criterion is already written, the anti-patterns do not write it a
  second time. When two skills share one criterion, it lives in one of them and the other points at
  it without copying the text.
- **An anti-pattern entry carries a stable id**: `<skill dir name minus the sw- prefix>-<english
  slug>`; the subagent branch is bound by role, the executor's role and the fixer's role sharing
  one book, named `conduct-execute-…` (Execute / Fix) and `conduct-review-…`. The id opens the
  heading line; adding or removing entries never renumbers and never reuses an id; entries
  reference each other by id only.
