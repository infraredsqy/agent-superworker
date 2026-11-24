# subagent-prompts — Copies (Originals in `skills/en/sw-conduct/`)

> This directory mirrors `skills/en/sw-conduct/subagent-prompts/` (`execute.md`, `fix.md`, and `review.md`), paired with `../subagent-anti-patterns/` (`execute.md` and `review.md`).

**Why copies exist**: plugins are installed and removed independently by folder. When `issue` is installed without `sw-conduct`, every Fix / Review batch in `sw-issue-repair` still needs these role cards (and `fix.md` references `execute.md` for the Stop-and-Report contract) under `~/.agents/skills/sw-issue-repair/`.

**Maintenance rule**: always edit the **originals** in `skills/en/sw-conduct/subagent-prompts/` (and `skills/en/sw-conduct/subagent-anti-patterns/`) and copy them here verbatim so the two never drift.
