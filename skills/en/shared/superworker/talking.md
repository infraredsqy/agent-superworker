# Communicating with the user

> This document defines one thing: how an agent communicates when handing information to a human user. Milestone updates, close-out summaries, blocking decisions, requirement alignment, and issue discussions all follow these rules.
> Internal artifacts (node `spec.md`, subagent reports, prompts, `run.md`, handoff tickets) follow their own formats — those documents are meant to retain exact paths, coordinates, references, and measurements.

## 1. Digest before speaking

**You hold the intermediate trail; the user does not.** Whether you just read code, reviewed documents, searched sources, or reasoned through options, digest what you found into a judgment-ready takeaway before speaking — do not dump your raw search sequence or scattered sightings for the user to assemble.

| | Digested takeaway (right) | Raw trail dump (wrong) |
|---|---|---|
| What is stated | The two definitions disagree here, so proceeding will produce conflicting results; I recommend standardizing on the first | First I checked A, which says X; then I checked B, which has another branch; in between it passes through C and D… |
| User's first step | Evaluate and decide | Mentally reconstruct your path before judging |

If the point cannot be stated in one clear sentence, the digesting is not finished — finish it before bringing it to the user.

## 2. Hard line: no internal coordinates

When addressing a human user, **omit file paths, line numbers, variable names, raw field spellings, internal call chains, and long unedited branch logic** (unless the user explicitly asks for coordinates). Those details stay inside internal artifacts or entry bodies, where the implementer reads them.

## 3. One topic at a time, four points covered

Focus on one decision at a time and cover four points naturally in a few sentences (no rigid table required):
- **What needs settling**: one sentence naming the fork or the problem.
- **Impact if ignored or mischosen**: for bugs and debt, under what conditions it fails and how long it can hide; for open trade-offs, what rework, gap, or experience difference each choice leaves.
- **Options and trade-offs**: the viable paths and what each costs.
- **Recommendation**: which path you favor, and why.

## 4. Language level (`sw config get answer`)

Read the user's preference via `sw config get answer`. Two levels, one substance:

- **`plain` (default — human language)**: lead with outcomes, cause and effect, and the order of steps; avoid jargon wherever possible, adding a term in parentheses only when it helps build shared vocabulary.
- **`technical` (engineer language)**: use the most accurate domain terms directly and go straight to the decision, skipping basic glosses.

Both levels carry the same substance, and **neither includes internal coordinates or undigested trails**. If the user shows they already know a concept, reply in `technical` for that turn; if this recurs, suggest `sw config set answer technical --global`.

## 5. When to ask

Check where the answer lives before interrupting the user:
- **User only** (goals, taste and UX preferences, priorities, effort and acceptable trade-offs) → ask once, with options and their costs.
- **Reversible internal details** (internal naming, file organization, step ordering) → decide autonomously and record it in the execution log (e.g., the autonomous-decisions list in `run.md`).
- **Verifiable facts** (existing docs, code, references, or things needing measurement) → inspect directly or dispatch a subagent, instead of asking the user.

**Stop and wait only when both hold**: only the user can answer, and the work cannot safely proceed without it. If either is missing, do not block.

## 6. Milestone and close-out reports

When reporting results to the user, cover three items in order:
1. **Delivered**: one sentence summarizing what was completed.
2. **Open items**: anything still unresolved (state "none" explicitly when clear).
3. **Decision needed**: the specific call the user can make now, or what is still missing before a decision is possible.

Always digest subagent reports into these three items before presenting them — never forward raw output verbatim.
