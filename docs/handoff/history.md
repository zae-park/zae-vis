# Design journey and review context

Reconstructed from project discussion and implementation reports, not a raw transcript. For exact acceptance criteria and tests consult [progress](../v2/progress.md), [roadmap](../v2/roadmap.md), [Phase 1 exit](../v2/phase1-exit.md), and [Phase 2 backlog](../v2/phase2-backlog.md).

## Why zae-vis
An agent can exhaust its session quota mid-task and another agent may not know which experiments failed, why decisions were made, current work state or durable user instructions. A summary alone discards context; recent context and long-lived guidance have different lifetimes. Centralize knowledge and state rather than bind them to a model provider. Six logical knowledge views are distinct from physical storage. Search, graphs and RAG are replaceable tools, not the authoritative store.

Design choices: Python backend for extensibility and ecosystem; SQLite local-first with transactional commands; stable core and typed registry instead of arbitrary JSON or schema rewrites for every new concept. New Experiment-like types could capture datasets, hyperparameters and metrics without replacing core entities. Meaning changes require a human-readable proposal and explicit user approval. Entity promotion is separate. Architecture Explorer uses semantic zoom and a browser MVP because local Flutter SDK download failed; native integration remains future work.

## Implementation history (reported commits)
| Task | Commit | Result and rationale |
|---|---|---|
| Phase 0 | see progress | design, taxonomy, Python decision and user-approved evolution |
| P1-01–04 | see progress | skeleton, registry, SQLite migrations, immutable events/artifacts |
| P1-05 | 10c0e78 | stable knowledge identity, revisions, evidence and user review |
| P1-06 | 514eec4 | fact identity, valid time, lease/fence and atomic handoff |
| P1-07 | b21f955 | command receipt, audit and outbox transaction; retry and concurrent claim |
| P1-08 | 535c807 | verified snapshot, isolated restore, dry-run and idempotent legacy import |
| P1-09 | 945131e | local HTTP API and approved scoped manual package |
| P1-10 | 3fae316 | architecture explorer with semantic zoom, inspector and scope checks |
| Phase 1 exit | 2dab074 | integrated local runtime PASS; restore remains inactive |
| P2-01 | 617e19c | correction/retraction affects current validity, not immutable history |
| P2-02 | 155ab1f | provider-independent extraction and deterministic manual adapter; no writes |
| P2-03 | 470fffa | read-only validation, canonical and batch conflicts, abstention |
| P2-04 | 5256b06 | validation bound to existing proposal/decision, transactional write-time rechecks |
 
P2-04 independent review: source code and exact commit CI reviewed; Python/Architecture [success](https://github.com/zae-park/zae-vis/actions/runs/47499367553) and legacy [success](https://github.com/zae-park/zae-vis/actions/runs/47499367571). Local 131 pytest per Python version and 199 legacy tests were developer-reported, not independently rerun. Scoped PASS; follow-up tests recommended for non-whole locator hash boundary and explicit-provenance derived artifact. See CURRENT.md.

## Next architecture
P2-05 persists concept/schema/decision/plan/run snapshots without changing active registry; P2-06 validates and atomically activates; P2-07 exposes manual review UI; P2-08 introduces LLM extraction evaluation; P2-09 exit gate. Later MCP and Context Assembly are planned, not available.

## Blog angle
The project is building a system for agent context transfer while its own Chat reviewer and Codex implementer currently need manual handoff. GitHub is a temporary shared context layer. Explain this distinction and use synthetic examples. Do not imply the product already synchronizes private chats or automatically launches agents. Use the diagram as a starting point; follow the blog repository submit-post skill for actual publication.
