# Current handoff: P2-05 Durable Concept Evolution Repository

Status: READY after P2-04 scoped PASS. Baseline implementation: 5256b06f1a398f04afbf76c7260ef971550f453a. Documentation-only commits may follow; inspect latest dev and stop if P2-05 implementation already exists or the scope changed. No authorization to start P2-06.

## P2-04 follow-up
Verify legacy managed semantic.fact non-whole locator and observed-hash policy against ADR-0014; test explicitly provenance-linked derived artifacts for extraction batch bypass. Fix only confirmed gaps or document supported behavior; preserve valid manual input.

## P2-05
- Reuse existing Concept Evolution domain and Registry contracts; persist immutable Concept revisions and Schema snapshots, Proposal, Decision, Migration Run, Registry Revision and active pointer in SQLite.
- Stable IDs and namespace/version identity; same key/different content conflicts; prohibit overwrites and cross-workspace references; built-in types cannot be overridden. Old Knowledge schema remains interpretable.
- Resolve actual before/after snapshots. Version deterministic plan hash binding scope, change kind, target IDs/revisions, actual snapshot digests, expected registry revision, plan, impact/ambiguous targets and provenance. Never trust arbitrary supplied hash; preserve prior primitive compatibility explicitly.
- Persist proposal and review history; replay same request, reject changed payload; current authenticated USER/grants, scope privacy. Separate approvals from activation. No approval may change active pointer or runtime registry; bootstrap existing baseline explicitly. Migration Run records only; no actual activation or data migration.
- Reuse existing command boundary, receipt/audit/outbox and atomicity for reachable writes; no new authorization bypass. Preserve existing source validity/provenance rules.
- Preserve v1–v9 SQL/checksums; add v10 if needed. Verify v9 upgrade, restart, backup/restore and inactive restore restrictions.
- Test immutable versions, identity conflicts, workspace isolation, core override, missing refs, altered plan/snapshots, stale registry revision, grant revocation, concurrent submit/review, rollback, replay, restart, backups and unchanged runtime after approval.
- Run locked Ruff, Pyright Strict, pytest on Python 3.12/3.13, Chromium and legacy Node; update ADR-0015, concept contract, progress and backlog as appropriate. Push only dev, check exact CI and record completion via handoff skill.
- Exclude activation CAS, data conversion/reclassification, auto approval/merge, UI, LLM/MCP/RAG and public deployment. Stop for review before P2-06.
