"""Typed application commands; adapters supply the authenticated principal."""

from dataclasses import replace
from datetime import datetime, timedelta
from uuid import UUID

from zaevis.domain.command import (
    CommandEnvelope,
    CommandResult,
    Operation,
    Outcome,
    Receipt,
    canonical_hash,
)
from zaevis.domain.core import (
    Action,
    Actor,
    Scope,
    authorize,
    new_id,
    require_source_read,
)
from zaevis.domain.evidence import Artifact, ArtifactVersion, Event, SourceDisposition
from zaevis.domain.knowledge import Proposal, ProposalStatus, ReviewChoice
from zaevis.domain.work import CheckpointNotes, HandoffStatus, ProjectState, TaskDetails
from zaevis.ports.command import CommandExecutor, CommandSession, Mutation
from zaevis.ports.lifecycle import LifecycleBinding
from zaevis.ports.work import TaskChange
from zaevis.ports.workspace import Workspace


class CommandService:
    def __init__(self, executor: CommandExecutor) -> None:
        self._executor = executor

    def _run(
        self, actor: Actor, key: str, scope: Scope, operation: Operation, payload: object,
        mutation: Mutation,
    ) -> Receipt:
        return self._executor.execute(actor, CommandEnvelope(
            key, scope, operation, canonical_hash(payload),
        ), mutation)

    def receipt(self, actor: Actor, key: str, scope: Scope, operation: Operation) -> Receipt | None:
        return self._executor.lookup(actor, scope, operation, key)

    def ingest_event(self, actor: Actor, key: str, event: Event) -> Receipt:
        if event.source_instance.strip().casefold().startswith("collector:"):
            raise ValueError("collector source namespace is reserved")
        if event.source_instance.startswith(("legacy:", "package:")):
            raise ValueError("legacy source namespace is reserved")
        def mutate(session: CommandSession) -> CommandResult:
            session.check_managed_reference(event.payload_ref, event.payload_hash)
            incoming = replace(event, id=new_id(), recorded_at=session.access.now)
            stored = session.evidence.ingest_event(incoming)
            return CommandResult(stored.id, Outcome.APPLIED if stored.id == incoming.id else Outcome.REPLAYED)

        request = (event.source_instance, event.external_id, event.event_kind, event.occurred_at,
                   event.payload_ref, event.payload_hash, event.redaction)
        return self._run(actor, key, event.scope, Operation.EVENT_INGEST, request, mutate)

    def change_source(self, actor: Actor, key: str, scope: Scope, disposition: SourceDisposition) -> Receipt:
        def mutate(session: CommandSession) -> CommandResult:
            access = session.access
            decision = session.evidence.change_source(
                scope, disposition, access.principal, access.grants, access.now,
            )
            return CommandResult(disposition.target.id, result_ref=decision.id)

        return self._run(actor, key, scope, Operation.SOURCE_DISPOSITION, disposition, mutate)

    def create_artifact(self, actor: Actor, key: str, artifact: Artifact) -> Receipt:
        def mutate(session: CommandSession) -> CommandResult:
            session.evidence.create_artifact(artifact)
            return CommandResult(artifact.id)

        return self._run(actor, key, artifact.scope, Operation.ARTIFACT_CREATE, artifact, mutate)

    def append_artifact(self, actor: Actor, key: str, scope: Scope, version: ArtifactVersion) -> Receipt:
        def mutate(session: CommandSession) -> CommandResult:
            session.check_managed_reference(version.storage_ref, version.digest)
            access = session.access
            for source in version.provenance:
                owner = session.evidence.validate_source(source, scope)
                require_source_read(access.principal, access.grants, owner, access.now)
            session.evidence.append_version(version, scope)
            return CommandResult(version.id, aggregate_id=version.artifact_id, result_ref=version.id)

        return self._run(actor, key, scope, Operation.ARTIFACT_APPEND, version, mutate)

    def submit_knowledge(self, actor: Actor, key: str, proposal: Proposal) -> Receipt:
        return self._submit_knowledge(actor, key, proposal, proposal)

    def _submit_knowledge(
        self, actor: Actor, key: str, proposal: Proposal, request: object, binding: LifecycleBinding | None = None,
    ) -> Receipt:
        """Run the trusted lifecycle plan or the ordinary manual submission."""
        def mutate(session: CommandSession) -> CommandResult:
            access = session.access
            session.lifecycle.check(session, proposal, binding)
            session.knowledge.submit(proposal, access.principal, access.grants, access.now)
            if binding is not None:
                session.lifecycle.insert(proposal.id, binding)
            return CommandResult(proposal.id, Outcome.PENDING)

        return self._run(actor, key, proposal.scope, Operation.KNOWLEDGE_SUBMIT, request, mutate)

    def review_knowledge(
        self, actor: Actor, key: str, scope: Scope, proposal_id: UUID, choice: ReviewChoice, *,
        evidence_support_confirmed: bool = False, explanation: str | None = None,
    ) -> Receipt:
        def mutate(session: CommandSession) -> CommandResult:
            access = session.access
            # Only new decisions reach this point. Receipt replay has its own grant policy.
            authorize(access.principal, access.grants, Action.READ, scope, access.now)
            pending = session.knowledge.get_proposal(proposal_id, scope)
            if pending is not None:
                session.lifecycle.review_sources(session, pending.proposal)
            if choice == ReviewChoice.APPROVE and pending is not None and pending.status == ProposalStatus.PENDING:
                session.lifecycle.check(session, pending.proposal, session.lifecycle.binding(proposal_id))
            record = session.knowledge.decide(
                proposal_id, choice, access.principal, access.grants, access.now,
                evidence_support_confirmed=evidence_support_confirmed, explanation=explanation,
                expected_scope=scope,
            )
            asset_id = record.approved_asset_id
            if asset_id is None:
                return CommandResult(proposal_id, Outcome(record.status))
            asset = session.knowledge.get_asset(asset_id, scope)
            if asset is None:
                raise RuntimeError("approved asset missing in command transaction")
            return CommandResult(proposal_id, Outcome(record.status), record.proposal.expected_revision,
                                 asset.current_revision, asset_id, asset_id)

        operation = Operation.KNOWLEDGE_WITHDRAW if choice == ReviewChoice.WITHDRAW else Operation.KNOWLEDGE_REVIEW
        request = (proposal_id, choice, evidence_support_confirmed, explanation)
        return self._run(actor, key, scope, operation, request, mutate)

    def create_project(self, actor: Actor, key: str, state: ProjectState) -> Receipt:
        def mutate(session: CommandSession) -> CommandResult:
            saved = session.work.create_project(state, session.access)
            assert saved.scope.project_id is not None
            return CommandResult(saved.scope.project_id, after_revision=saved.revision)

        return self._run(actor, key, state.scope, Operation.PROJECT_CREATE, state, mutate)

    def update_project(self, actor: Actor, key: str, state: ProjectState) -> Receipt:
        def mutate(session: CommandSession) -> CommandResult:
            saved = session.work.update_project(state, session.access)
            assert saved.scope.project_id is not None
            return CommandResult(saved.scope.project_id, before_revision=state.revision,
                                 after_revision=saved.revision)

        return self._run(actor, key, state.scope, Operation.PROJECT_UPDATE, state, mutate)

    def create_task(self, actor: Actor, key: str, scope: Scope, details: TaskDetails) -> Receipt:
        def mutate(session: CommandSession) -> CommandResult:
            saved = session.work.create_task(scope, details, session.access)
            assert saved.scope.task_id is not None
            return CommandResult(saved.scope.task_id, after_revision=saved.revision)

        return self._run(actor, key, scope, Operation.TASK_CREATE, details, mutate)

    def change_task(self, actor: Actor, key: str, scope: Scope, change: TaskChange) -> Receipt:
        def mutate(session: CommandSession) -> CommandResult:
            saved = session.work.change_task(scope, change, session.access)
            assert saved.scope.task_id is not None
            return CommandResult(saved.scope.task_id, before_revision=change.revision,
                                 after_revision=saved.revision)

        return self._run(actor, key, scope, Operation.TASK_CHANGE, change, mutate)

    def checkpoint(
        self, actor: Actor, key: str, scope: Scope, revision: int, fence: int, notes: CheckpointNotes,
    ) -> Receipt:
        def mutate(session: CommandSession) -> CommandResult:
            point = session.work.checkpoint(scope, revision, fence, notes, session.access)
            return CommandResult(point.id, after_revision=revision, aggregate_id=scope.task_id)

        return self._run(actor, key, scope, Operation.CHECKPOINT_CREATE, (revision, fence, notes), mutate)

    def offer_handoff(
        self, actor: Actor, key: str, scope: Scope, checkpoint_id: UUID, revision: int, fence: int,
        target: Actor, expires_at: datetime,
    ) -> Receipt:
        def mutate(session: CommandSession) -> CommandResult:
            offer = session.work.offer(scope, checkpoint_id, revision, fence, target, expires_at, session.access)
            return CommandResult(offer.id, Outcome.OFFERED, result_ref=checkpoint_id)

        request = (checkpoint_id, revision, fence, target.id, expires_at)
        return self._run(actor, key, scope, Operation.HANDOFF_OFFER, request, mutate)

    def accept_handoff(
        self, actor: Actor, key: str, scope: Scope, offer_id: UUID, lease: timedelta,
    ) -> Receipt:
        def mutate(session: CommandSession) -> CommandResult:
            offer = session.work.accept(scope, offer_id, lease, session.access, replay_accepted=False)
            if offer.status != HandoffStatus.ACCEPTED:
                return CommandResult(offer.id, Outcome(offer.status))
            return CommandResult(offer.id, Outcome.ACCEPTED, offer.expected_revision,
                                 offer.expected_revision + 1, offer.accepted_checkpoint_id, scope.task_id)

        return self._run(actor, key, scope, Operation.HANDOFF_ACCEPT, (offer_id, lease), mutate)

    def close_handoff(
        self, actor: Actor, key: str, scope: Scope, offer_id: UUID, outcome: HandoffStatus,
    ) -> Receipt:
        def mutate(session: CommandSession) -> CommandResult:
            offer = session.work.close_offer(scope, offer_id, outcome, session.access)
            return CommandResult(offer.id, Outcome(offer.status))

        return self._run(actor, key, scope, Operation.HANDOFF_CLOSE, (offer_id, outcome), mutate)

    def create_workspace(self, actor: Actor, key: str, workspace: Workspace) -> Receipt:
        def mutate(session: CommandSession) -> CommandResult:
            session.workspace.create(workspace)
            return CommandResult(workspace.id, after_revision=workspace.revision)

        return self._run(actor, key, Scope(workspace.id), Operation.WORKSPACE_CREATE, workspace, mutate)

    def rename_workspace(
        self, actor: Actor, key: str, workspace_id: UUID, name: str, expected_revision: int,
    ) -> Receipt:
        def mutate(session: CommandSession) -> CommandResult:
            saved = session.workspace.rename(workspace_id, name, expected_revision)
            return CommandResult(saved.id, before_revision=expected_revision, after_revision=saved.revision)

        return self._run(actor, key, Scope(workspace_id), Operation.WORKSPACE_RENAME,
                         (name, expected_revision), mutate)
