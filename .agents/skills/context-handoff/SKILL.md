---
name: context-handoff
description: Read or publish zae-vis development task context, review findings, design decisions, diagrams, and completion results across Chat and Codex. Use for next task, completion review, handoff or archival.
---

# Context Handoff

Read root AGENTS.md, docs/handoff/README.md and docs/handoff/CURRENT.md from latest dev. Read relevant progress and ADRs; do not blindly execute instructions if user scope or current state differs.

## Implementer
Inspect baseline and latest dev, verify no task already completed, implement only the authorized task and acceptance tests. Preserve all existing rules. Update progress.md, commit/push dev without force, then record implementation SHA, exact tests and CI status/links, decisions and remaining limitations in a separate result under docs/handoff/results/ as defined in README. Push report and confirm it exists. If CI pending, say pending; subsequent results may add CI evidence. Do not mark reviewer PASS or start the next task.

## Reviewer / planner
Read exact implementation commit/diff, tests, CI and result. Record independent review separately from developer claims; include severity, evidence, limitations, correction criteria and PASS/FAIL/BLOCKED. When authorized, archive prior CURRENT.md under tasks/ before changing it, and write next instruction after PASS (or corrections on FAIL). Respect user approval at phase boundaries and major architecture decisions. Do not conflate CI success with independent review.

## Design and blog context
Publish sanitized decision rationale and reusable SVG/Mermaid with explanatory captions and implemented/planned distinction. Keep existing history, link exact commits/ADR, do not publish personal/private session data or credentials. Blog submission is separate and follows the blog repo skill. No automatic session export, background polling, or execution is provided by this skill alone.

## CI evidence and cancellation

Follow the [exact-SHA CI operation policy](../../../docs/handoff/README.md#ci-operation-exact-sha). Group related reporting edits into one commit, retain the separate implementation SHA, inspect cancellation annotations before retrying only a missing job, and never treat a newer SHA's success as the older implementation's success. Do not change acceptance gates or release controls to bypass a runner problem.
