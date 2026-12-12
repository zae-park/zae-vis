"""Execute the additive policy without rewriting any Knowledge revision."""

import sqlite3
from dataclasses import replace
from pathlib import Path
from typing import cast
from uuid import UUID

from pydantic import TypeAdapter

from zaevis.domain.command import canonical_hash
from zaevis.domain.concept import ConceptStatus, SchemaRef
from zaevis.domain.core import ReferenceUnavailable, Scope
from zaevis.domain.evolution import ChangeKind, ProposalStatus
from zaevis.infrastructure.activation_evidence import verify_activation_evidence
from zaevis.infrastructure.evolution import SQLiteEvolutionStore
from zaevis.ports.activation import (
    ActivationApproval,
    ActivationPlan,
    ActivationWorkflow,
    RunEvent,
    Stage,
    WorkflowState,
)
from zaevis.ports.command import CommandSession
from zaevis.ports.evolution import RegistryBaseline
from zaevis.ports.extraction import ExtractionSourceError

_PLAN = TypeAdapter(ActivationPlan)
_APPROVAL = TypeAdapter(ActivationApproval)
_EVENT = TypeAdapter(RunEvent)


class SQLiteActivationStore:
    def __init__(self, db: sqlite3.Connection, evolution: SQLiteEvolutionStore, root: Path) -> None:
        self._db = db
        self._evolution = evolution
        self._root = root

    def draft(self, session: CommandSession, scope: Scope, proposal: UUID, plan: UUID) -> ActivationPlan:
        record = self._evolution.proposal(session, scope, proposal)
        if record is None:
            raise ReferenceUnavailable("activation proposal unavailable")
        if record.proposal.status not in (ProposalStatus.PENDING, ProposalStatus.APPROVED):
            raise ValueError("activation proposal cannot be reviewed")
        baseline = self._evolution.verify_snapshot(record)
        body = record.proposal
        if body.kind != ChangeKind.ADD or body.old_definitions or not body.new_definitions:
            raise ValueError("only additive custom concepts can be executed")
        verify_activation_evidence(session, scope, record.provenance, self._root)
        active = (*baseline.active, *body.new_definitions)
        new_schemas: set[SchemaRef] = set()
        for ref in body.new_definitions:
            concept = self._evolution.concept(scope, ref)
            if concept is None or concept.status != ConceptStatus.ACTIVE:
                raise ValueError("missing active candidate concept")
            if any(link.target not in active for link in concept.relations):
                raise ValueError("activation references a staged concept outside the plan")
            for schema in concept.schemas:
                definition = self._evolution.schema(scope, schema)
                if definition is None or definition.scope != scope:
                    raise ValueError("activation requires a new workspace schema")
                new_schemas.add(schema)
        names = sorted({ref.type_id for ref in new_schemas})
        if len(names) != len(new_schemas) or {schema.type_id for schema in baseline.schemas} & set(names):
            raise ValueError("activation requires one version per new custom type")
        if len(names) > 32:
            raise ValueError("activation type count exceeds limit")
        placeholders = ",".join("?" for _ in names)
        rows = cast(list[tuple[str, int]], self._db.execute(f"""
            SELECT id,current_revision FROM knowledge_asset WHERE workspace_id=?
            AND type_id IN ({placeholders}) ORDER BY id LIMIT 257
        """, (str(scope.workspace_id), *names)).fetchall())
        if len(rows) > 256:
            raise ValueError("activation impact exceeds preview limit")
        targets = tuple((UUID(id_), revision) for id_, revision in rows)
        # Only the boolean presence of asserted ambiguities matters; claimed counts never select targets.
        ambiguous = tuple(label for condition, label in (
            (bool(targets), "existing_assets_require_conversion"),
            (bool(body.impact and body.impact.ambiguous_refs), "unresolved_proposal_ambiguity"),
        ) if condition)
        after = RegistryBaseline(
            baseline.revision + 1, tuple(sorted(active, key=lambda ref: ref.id)),
            tuple(sorted((*baseline.schemas, *new_schemas), key=lambda ref: (ref.type_id, ref.version))),
        )
        unsigned = ActivationPlan(plan, scope, proposal, record.plan_hash, baseline.revision, after, targets, ambiguous, "", policy_version=2)
        return replace(unsigned, hash=canonical_hash(unsigned))

    def get(self, session: CommandSession, scope: Scope, plan: UUID) -> ActivationPlan | None:
        row = cast(tuple[str] | None, self._db.execute(
            "SELECT body FROM evolution_executable WHERE workspace_id=? AND id=?", (str(scope.workspace_id), str(plan)),
        ).fetchone())
        if row is None:
            return None
        saved = _PLAN.validate_json(row[0])
        if saved.scope != scope or saved.id != plan or self._evolution.proposal(session, scope, saved.proposal_id) is None:
            raise ReferenceUnavailable("activation plan unavailable")
        return saved

    def events(self, session: CommandSession, scope: Scope, plan: UUID) -> tuple[RunEvent, ...]:
        if self.get(session, scope, plan) is None:
            return ()
        rows = cast(list[tuple[str]], self._db.execute(
            "SELECT body FROM evolution_execution_event WHERE workspace_id=? AND id=?",
            (str(scope.workspace_id), str(plan)),
        ).fetchall())
        order = tuple(Stage)
        return tuple(sorted((_EVENT.validate_json(row[0]) for row in rows), key=lambda event: order.index(event.stage)))

    def _approval(self, scope: Scope, plan: UUID) -> ActivationApproval | None:
        row = cast(tuple[str] | None, self._db.execute(
            "SELECT body FROM evolution_execution_approval WHERE workspace_id=? AND id=?",
            (str(scope.workspace_id), str(plan)),
        ).fetchone())
        return _APPROVAL.validate_json(row[0]) if row else None

    def workflow(self, session: CommandSession, scope: Scope, plan: UUID) -> ActivationWorkflow | None:
        saved = self.get(session, scope, plan)
        if saved is None:
            return None
        record = self._evolution.proposal(session, scope, saved.proposal_id)
        assert record is not None
        status = record.proposal.status
        approval = self._approval(scope, plan)
        events = self.events(session, scope, plan)
        if events and events[-1].stage == Stage.APPLIED:
            state = WorkflowState.APPLIED
        elif status in (ProposalStatus.REJECTED, ProposalStatus.DEFERRED):
            state = WorkflowState(status)
        else:
            try:
                current = self.draft(session, scope, saved.proposal_id, plan)
            except (ValueError, ExtractionSourceError):
                state = WorkflowState.STALE
            else:
                if saved != current:
                    state = WorkflowState.STALE
                elif saved.targets or saved.ambiguous:
                    state = WorkflowState.BLOCKED
                elif approval is None:
                    state = WorkflowState.AWAITING_EXECUTION_APPROVAL
                elif approval.hash != saved.hash:
                    state = WorkflowState.STALE
                else:
                    state = WorkflowState.READY_TO_APPLY
        return ActivationWorkflow(saved, status, approval, events, state)

    def _event(self, session: CommandSession, plan: ActivationPlan, stage: Stage) -> None:
        event = RunEvent(stage, session.access.principal.id, session.access.now)
        self._db.execute("INSERT INTO evolution_execution_event VALUES (?,?,?,?,?,?)", (
            str(plan.scope.workspace_id), str(plan.id), stage, plan.before_revision, plan.after.revision,
            _EVENT.dump_json(event).decode(),
        ))

    def prepare(self, session: CommandSession, scope: Scope, proposal: UUID, plan: UUID) -> None:
        draft = self.draft(session, scope, proposal, plan)
        self._db.execute("INSERT INTO evolution_executable VALUES (?,?,?,?)",
                         (str(scope.workspace_id), str(plan), str(proposal), _PLAN.dump_json(draft).decode()))
        self._event(session, draft, Stage.PLANNED)

    def _fresh(self, session: CommandSession, scope: Scope, plan: UUID, digest: str) -> ActivationPlan:
        saved = self.get(session, scope, plan)
        if saved is None or saved.hash != digest:
            raise ValueError("missing or incorrect executable plan hash")
        if saved != self.draft(session, scope, saved.proposal_id, plan):
            raise ValueError("executable plan changed; prepare and review again")
        if saved.ambiguous or saved.targets:
            raise ValueError("activation requires unambiguous zero-conversion impact")
        return saved

    def approve(self, session: CommandSession, scope: Scope, plan: UUID, digest: str) -> None:
        self._fresh(session, scope, plan, digest)
        approval = ActivationApproval(digest, session.access.principal.id, session.access.now)
        self._db.execute("INSERT INTO evolution_execution_approval VALUES (?,?,?)",
                         (str(scope.workspace_id), str(plan), _APPROVAL.dump_json(approval).decode()))

    def apply(self, session: CommandSession, scope: Scope, plan: UUID, digest: str) -> ActivationPlan:
        saved = self._fresh(session, scope, plan, digest)
        workspace = str(scope.workspace_id)
        approval = self._approval(scope, plan)
        if approval is None or approval.hash != digest:
            raise ValueError("fresh executable approval required")
        before = self._evolution.baseline(scope)
        assert before is not None
        self._event(session, saved, Stage.RUNNING)
        self._event(session, saved, Stage.VALIDATED)
        self._evolution.append_registry(scope, saved.after)
        for ref in set(saved.after.schemas) - set(before.schemas):
            self._db.execute("INSERT INTO evolution_enabled_schema VALUES (?,?,?,?,?)",
                             (workspace, ref.type_id, ref.version, str(plan), saved.after.revision))
        self._event(session, saved, Stage.APPLIED)
        updated = self._db.execute(
            "UPDATE evolution_active_registry SET revision=? WHERE workspace_id=? AND revision=?",
            (saved.after.revision, workspace, saved.before_revision),
        )
        if updated.rowcount != 1:
            raise ValueError("registry activation CAS failed")
        return saved
