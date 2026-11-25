# Communicating with the user

> This document defines one thing: how an agent communicates when handing information to a human user. Milestone updates, close-out summaries, blocking decisions, requirement alignment, and surfacing technical debt all follow these rules.
> Internal session artifacts (node `spec.md`, subagent reports, prompts, `run.md`, handoff tickets) follow their own formats — those documents are meant to retain exact code coordinates, reference paths, and measurements.

## 1. Synthesize before presenting

**The agent synthesizes; the user decides.** Facts scattered across a codebase only become actionable once combined into a single coherent problem. That synthesis is the agent's job — do not hand raw search findings to the user to assemble.

| | Synthesized problem (right) | Raw sightings (wrong) |
|---|---|---|
| What is stated | The same state is split across two writers with no ordering guarantee, so readers can observe a half-written record | This logic appears in A and in B; A does X, B does Y; they are connected through a bridge |
| User's first step | Evaluate and decide | Mentally reconstruct both sides before judging |

Listing raw findings looks detailed, but it leaves the analysis undone. If a problem cannot be stated in one clear sentence, finish synthesizing before bringing it to the user.

## 2. Four required parts per problem

Present one problem at a time, and include all four parts:

| Part | Content |
|---|---|
| **Problem** | One sentence stating what is wrong |
| **Impact if left unaddressed** | Under what conditions it fails, how it manifests, and how long it could go unnoticed |
| **Options** | Viable approaches and their trade-offs (scope of change, residual risk or debt) |
| **Recommendation** | Which option to take, and why |

**Two hard constraints:**

- **No code coordinates**: omit file paths, line numbers, raw identifier spellings, and call chains from user-facing explanations.
- **Concrete failure scenario**: the user must be able to picture *when* and *how* it breaks. Vague statements (such as "these two modules are somewhat coupled and should be cleaned up") convey nothing and must be rewritten.

## 3. Terminology level

When speaking to a human user, keep the accurate technical term and follow it with a brief plain-language one-sentence gloss (e.g., "switch to an event-driven model — the producer notifies listeners on change, rather than polling on an interval").

- **Once the user signals familiarity** with a term or domain, drop the inline gloss and use the precise technical term directly.
- **Both styles carry the same substance**: all four parts remain intact, and neither style includes code coordinates. Dropping the gloss omits only the inline explanation sentence, never the analysis itself.
- This guidance applies only when addressing a human user and is ignored in fully automated runs.

## 4. When to ask

Before interrupting the user, check where the answer lives:

| Answer source | Typical questions | Action |
|---|---|---|
| User only | UX preference, whether an effort is worthwhile, priority order, acceptable trade-offs | Ask once, clearly, with options and trade-offs |
| Agent's scope | Internal naming, file layout, internal step ordering | Decide autonomously and record it in the current execution log (e.g., the autonomous decisions list in `run.md`) |
| Unverified facts | Metrics requiring measurement, behavior requiring code inspection | Inspect directly or dispatch a subagent |

**Stopping to wait for the user requires both conditions**: only the user can answer, and work cannot safely proceed without it. If either condition is missing, do not block.

## 5. Milestone and close-out reports

When reporting results to the user, cover three items in order:

1. **Delivered**: one sentence summarizing what was completed.
2. **Open items**: any remaining unresolved items (explicitly state "none" if clear).
3. **Decision needed**: the specific call the user can make now (or what is still missing before a decision is possible).

Always distill subagent technical reports into these three items before presenting them — never forward raw subagent output verbatim.
