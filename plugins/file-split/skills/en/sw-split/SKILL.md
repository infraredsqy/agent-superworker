---
name: sw-split
description: Evaluate and split one oversized file: analyse responsibility boundaries, split to the end and verify when warranted, or take the veto exit when the file is cohesive. Works for any language and project.
disable-model-invocation: true
---

# sw-split

> Owning plugin: `file-split` (installed and removed with the plugin).
> Callers: the user (`/sw-split <file>`) or the conductor (the node spec's `method: ` line names this skill; a split node arrives that way, with the target file and the line threshold already named in the spec).
> Responsibility: judge whether an oversized file is worth splitting — when it is, split it to the end and verify; when it is not, take the veto exit and write the reason down.
> Subagents: the main agent does the work alone by default; one temporary subagent may be dispatched for bulk small edits (rewriting dozens of external references).

> **Hard constraints (breaking any one fails the task)**
> 1. **The line count opens the evaluation, it never closes it**: reaching the threshold is the reason this evaluation exists; whether to split comes out of the responsibility analysis.
> 2. **One target file**: this node handles the file the spec names; refactoring other files along the way is out of scope.
> 3. **Report `completed` only with a finished evaluation**: a split only after verification passes (syntax check + the full test suite green + the test count no lower than before); a veto only with the reason written down. An attempt that ran into trouble reports `failed` with where it stopped.

## Step 1: settle on the target

- Dispatched by a node (the spec names the `target`): take that file into step 2 directly; skip the scan.
- Invoked manually with a source file named: step 2 directly, the same way.
- Invoked manually with no file: scan the session's working directory as the root — sort by line count descending, skipping the usual non-source directories (`node_modules/`, `vendor/`, `venv/`, `__pycache__/`, `.git/`, `dist/`, `build/`, `bin/`, `obj/`, …), and print the top 10 candidates (name + lines; ≥500 worth evaluating, ≥1000 first), then ask which one to take.

## Step 2: analyse

1. Read the target file; detect the project's traits: the language (extension), the import system (import / require / using / #include), the test command (package.json scripts / Makefile / pytest config / dotnet test), and where tests live
2. List every independently extractable unit in the file — cut along the file type's natural boundaries (code: functions / classes / constant groups; stylesheets: rule blocks; config: groups; scripts: functions / sections)
3. Read the project's instruction files (AGENTS.md / CLAUDE.md, if any) for architectural constraints
4. **Record the current test count** (the split is compared against it)
5. **The veto exit**: when the project's constraints (instruction files / build setup) forbid restructuring, or the file is big yet cohesive with no split motive (independent reuse / independent tests / fewer conflicts / faster builds all out of reach) → **do not enter planning**. Report the node's ticket as `completed`, with `-s` saying "evaluated, cohesive, left whole" and one sentence of reason — the veto carries its conclusion on the ticket, the node closes delivered either way, and the line stops for no one. The close writes the file's line snapshot into the veto memory, and the file stays undisturbed until it has grown past that snapshot (by 300 lines or by 30% at the factory — the `split_regrow_lines` / `split_regrow_ratio` keys in `.superworker/config.json` adjust these).

## Step 3: the plan

The plan is the slicing script's input, written as a temporary plan file (a process artefact, deleted after the run; `header` takes a string or an array of strings):

```json
{
  "outDir": "play",
  "parts": [
    { "range": [41, 210], "file": "parser.py", "header": "from token import tok" },
    { "range": [211, 480], "file": "render.py", "header": "from token import tok" }
  ]
}
```

- Every new file goes into one freshly created subdirectory: `outDir` defaults to the source file's stem (`play.py` → `play/`), so the products never mix with existing files
- Each new file follows a responsibility boundary and stays under 1000 lines; never slice mechanically to hit a line count (over-splitting is its own anti-pattern)
- Cut along symbol boundaries: a leading comment or decorator belongs to the symbol after it; lines no range claims stay in the original file
- Say the plan back in one sentence per new file; the details live in the plan. On a dispatched node there is nobody to ask — state each new file's responsibility in the report instead
- The original file takes one of two shapes: a) rewritten as an aggregating re-exporter, external paths unchanged; or b) deleted with every reference updated (by the project's conventions and the import count). In Python a same-named package shadows a same-named module — under a) the aggregating identity moves into the subdirectory's `__init__`
- **No plan mode** — analyse and plan in the same turn, then execute

## Step 4: slice

1. `--dry-run` first to see the assignment table, then drop it and write for real: `python <this skill folder>/tools/slice.py --source <source file> --plan <plan file>`
2. The script reads the source file only, writing each range to `<source dir>/<outDir>/<file>` with its header on top; overlapping or out-of-range ranges and duplicate targets are hard errors — fix the plan and rerun
3. Hand-finish after the slice: the products' imports of each other, the original file's rewrite, the external references — all small edits
4. Any rewrite of the source file comes after the slice — the plan's line numbers describe the untouched original
5. Sections needing content changes are ordinary edits made after the slice — never retype hundreds of lines by hand

## Step 5: verify

The order here cannot be rearranged:

1. **Syntax check file by file**: prefer the project's own checks (lint / typecheck / build / test scripts — read package.json / Makefile / the CI config); fall back to the file type's generic command (JS `node --check`, Python `py_compile`)
2. **Fix imports**: any syntax error is fixed immediately, never skipped
3. **Run the full test suite**: with the detected test command; a project with no suite (common in fast-iteration projects) rests on the syntax check plus its own smoke scripts, skipping the test-count comparison
4. **Compare test counts**: the count before the split ≤ the count after — a failed import silently skips cases, and all green does not mean no regression
5. On failure → fix → rerun, at most 3 rounds; after 3 rounds, report the blockage

**Report no success until all of the above passes.**
