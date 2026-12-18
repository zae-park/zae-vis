"""Permission-filtered indexes for the two manual review screens."""

import sqlite3
from pathlib import Path
from uuid import UUID

from zaevis.domain.concept import ConceptRef, ConceptStatus
from zaevis.domain.core import Action, ActorKind, Scope, authorize
from zaevis.domain.evidence import SourceRef, SourceStatus
from zaevis.domain.evolution import ChangeKind, ProposalStatus
from zaevis.infrastructure.extraction import inspect_source, read_managed_source
from zaevis.ports.activation import ActivationWorkflow, WorkflowState
from zaevis.ports.command import CommandSession
from zaevis.ports.extraction import ExtractionSourceError

type Row = dict[str, object]


def allowed(s: CommandSession, scope: Scope, action: Action) -> bool:
    a = s.access
    if a.principal.kind != ActorKind.USER:
        return False
    try:
        authorize(a.principal, a.grants, action, scope, a.now)
        return True
    except PermissionError:
        return False


def evidence(s: CommandSession, scope: Scope, ref: SourceRef, root: Path) -> Row:
    path, digest, status = inspect_source(s, scope, ref)
    excerpt = None
    if status == SourceStatus.ACTIVE:
        try:
            data = read_managed_source(root, ref, path, digest, 256 * 1024)
            excerpt = data[:480].decode("utf-8", errors="replace")
        except ExtractionSourceError:
            pass
    return {"ref": ref, "status": status, "excerpt": excerpt}


def workflows(s: CommandSession, db: sqlite3.Connection, scope: Scope, id_: UUID) -> list[ActivationWorkflow]:
    plans: list[ActivationWorkflow] = []
    for row in db.execute(
        "SELECT id FROM evolution_executable WHERE workspace_id=? AND proposal_id=? ORDER BY rowid DESC",
        (str(scope.workspace_id), str(id_)),
    ):
        workflow = s.activation.workflow(s, scope, UUID(row[0]))
        if workflow:
            plans.append(workflow)
    return plans


def primary_state(plans: list[ActivationWorkflow], status: ProposalStatus, fresh: bool) -> str:
    for state in (WorkflowState.APPLIED, WorkflowState.READY_TO_APPLY):
        if any(w.state == state for w in plans):
            return state.value
    if plans:
        return plans[0].state.value
    if not fresh and status in (ProposalStatus.PENDING, ProposalStatus.APPROVED):
        return WorkflowState.STALE.value
    return status.value


def evolution_detail(s: CommandSession, db: sqlite3.Connection, scope: Scope, id_: UUID, root: Path) -> Row | None:
    record = s.evolution.proposal(s, scope, id_)
    if record is None:
        return None
    proposal = record.proposal
    plans = workflows(s, db, scope, id_)
    applied = any(w.state == WorkflowState.APPLIED for w in plans)
    current = s.evolution.baseline(scope)
    fresh = current is not None and proposal.expected_registry_revision == current.revision
    actions: list[str] = []
    if (
        not applied
        and fresh
        and proposal.kind == ChangeKind.ADD
        and proposal.status in (ProposalStatus.PENDING, ProposalStatus.APPROVED)
    ):
        actions.append("preview")
        if allowed(s, scope, Action.PROPOSE):
            actions.append("prepare")
        if allowed(s, scope, Action.APPROVE_EVOLUTION):
            if proposal.status == ProposalStatus.PENDING:
                actions.extend(["keep", "defer"])
            actions.extend(["approve", "apply"])
    return {
        "record": record,
        "plans": plans,
        "actions": actions,
        "applied": applied,
        "status": primary_state(plans, proposal.status, fresh),
        "fresh": fresh,
        "baseline": current,
        "definitions": [s.evolution.concept(scope, ref) for ref in proposal.new_definitions],
        "evidence": [evidence(s, scope, ref, root) for ref in record.provenance[:8]],
    }


def index(
    s: CommandSession, db: sqlite3.Connection, scope: Scope, kind: str, after: str, limit: int, root: Path
) -> Row:
    workspace = str(scope.workspace_id)
    project = str(scope.project_id) if scope.project_id else None
    baseline = s.evolution.baseline(scope) if kind != "sources" else None
    if kind == "sources":
        rows = db.execute(
            """
            SELECT id || '.0' AS cursor,payload_hash,0,id FROM event WHERE workspace_id=? AND project_id IS ? AND cursor>?
            UNION ALL SELECT v.id || '.1' AS cursor,v.digest,1,v.id FROM artifact_version v JOIN artifact a ON a.id=v.artifact_id
            WHERE a.workspace_id=? AND a.project_id IS ? AND cursor>? ORDER BY 1
        """,
            (workspace, project, after, workspace, project, after),
        )
    elif kind == "definitions":
        rows = db.execute(
            """SELECT id || '.' || printf('%020d', revision) AS cursor,id,revision
                             FROM evolution_concept WHERE workspace_id=? AND cursor>? ORDER BY cursor""",
            (workspace, after),
        )
    else:
        rows = db.execute(
            "SELECT id FROM evolution_proposal WHERE workspace_id=? AND id>? ORDER BY id", (workspace, after)
        )
    items: list[Row] = []
    cursor = None
    more = False
    for row in rows:
        item: Row
        try:
            if kind == "sources":
                ref = SourceRef(
                    "whole", row[1], None if row[2] else UUID(row[3]), UUID(row[3]) if row[2] else None
                )
                item = evidence(s, scope, ref, root)
                if item["excerpt"] is None:
                    continue
            elif kind == "definitions":
                concept = s.evolution.concept(scope, ConceptRef(UUID(row[1]), row[2]))
                if (
                    not baseline
                    or not concept
                    or concept.status != ConceptStatus.ACTIVE
                    or any(active.id == concept.ref.id for active in baseline.active)
                ):
                    continue
                item = {"concept": concept}
            else:
                record = s.evolution.proposal(s, scope, UUID(row[0]))
                if not record:
                    continue
                plans = workflows(s, db, scope, record.proposal.id)
                fresh = baseline is not None and record.proposal.expected_registry_revision == baseline.revision
                item = {
                    "id": record.proposal.id,
                    "title": record.proposal.plan,
                    "status": primary_state(plans, record.proposal.status, fresh),
                }
        except (PermissionError, ValueError, ExtractionSourceError):
            continue
        if len(items) == limit:
            more = True
            break
        items.append(item)
        cursor = str(row[0])
    return {
        "items": items,
        "next": cursor if more else None,
        "revision": baseline.revision if baseline else None,
        "can_submit": allowed(s, scope, Action.PROPOSE),
    }
