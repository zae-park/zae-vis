# Development context handoff

This is a temporary GitHub-based dogfooding workflow, not zae-vis runtime functionality. It does not export Chat transcripts or start Codex automatically.

## Read first
- [Current development instruction](CURRENT.md)
- [Design and review history](history.md)
- [Concept evolution diagram](diagrams/concept-evolution.svg)
- [Shared development context diagram](diagrams/shared-context.svg)
- [Existing progress](../v2/progress.md), [roadmap](../v2/roadmap.md), [Phase 2 backlog](../v2/phase2-backlog.md)
- [Repository skill](../../.agents/skills/context-handoff/SKILL.md)

## Record protocol
Each task has a stable ID. CURRENT.md is the reviewer-owned pointer and instruction, with baseline SHA, acceptance criteria, excluded scope and review status. The implementing agent records results in results/<task-id>-<implementation-short-sha>.md and updates existing progress.md; never replace the reviewer instruction. Each result includes task ID, baseline and implementation commit SHA (the implementation commit precedes the reporting commit), tests actually performed, CI links/status, limitations, changed paths, decisions and suggested next step. Reviewer records findings in reviews/<task-id>-<implementation-short-sha>.md and advances CURRENT.md only after checking the result against the exact code SHA and CI. A FAIL keeps the same task and records corrections; PASS alone does not authorize a new phase. Retain previous instructions as tasks/<task-id>.md before advancing; retain result/review history and diagram versions.

Use latest dev, avoid conflicting writes and force pushes. Pending CI, missing result, or different SHA is not PASS. Separate reported tests, observed CI, and independent review. Only publish sanitized project material: no raw sessions, personal information, private paths/links or credentials. Diagram SVGs are recreated portable assets, not exact chat exports; label implemented vs planned and provide source context. No background watcher or developer execution is installed by this convention. A user or authorized automation must initiate each review and implementation.
