"""Internal only. No transport registration or agent state transitions."""

import sqlite3
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from zaevis.domain.command import CommandEnvelope, CommandResult, Outcome, Receipt
from zaevis.domain.core import Scope, new_id
from zaevis.domain.knowledge import utc
from zaevis.domain.task_access import TaskOperation
from zaevis.domain.work import AcceptanceCriterion, HandoffStatus, Result, TaskDetails
from zaevis.infrastructure.command import _lookup, _record  # pyright: ignore[reportPrivateUsage]
from zaevis.infrastructure.evidence import check_scope_parent
from zaevis.infrastructure.settings import require_runtime_database
from zaevis.infrastructure.sqlite import transaction
from zaevis.infrastructure.work import (
    SQLiteWorkRepository,
    _validate_evidence,  # pyright: ignore[reportPrivateUsage]
)
from zaevis.interfaces import agent_contract_v12 as draft
from zaevis.interfaces import agent_result_v12 as result
from zaevis.interfaces.agent_identity import AgentIdentities
from zaevis.interfaces.agent_secrets import IdentityDenied, Secret
from zaevis.ports.work import WorkAccess


def _now() -> datetime:
    return datetime.now(UTC)


def _apply(
    db: sqlite3.Connection, request: draft.Mutation, access: WorkAccess
) -> CommandResult:
    """Reserved for separately reviewed, command-specific implementations."""
    raise PermissionError


def _project(receipt: Receipt, command: draft.Command) -> result.TaskReceipt:
    item = receipt.result
    return result.TaskReceipt.model_validate(
        {
            "receipt_id": str(receipt.id),
            "command": command,
            "request_key": receipt.envelope.request_key,
            "target_id": str(item.target_id),
            "aggregate_id": str(item.aggregate_id),
            "result_ref": str(item.result_ref) if item.result_ref else None,
            "outcome": item.outcome.value,
            "status": "committed",
            "before_revision": item.before_revision,
            "after_revision": item.after_revision,
            "processed_at": utc(receipt.processed_at).isoformat(),
        }
    )


class TaskAdapter:
    def __init__(
        self,
        path: Path,
        identities: AgentIdentities,
        clock: Callable[[], datetime] = _now,
    ):
        self.path = path
        self.identities = identities
        self.clock = clock

    def _admit(
        self,
        db: sqlite3.Connection,
        work: SQLiteWorkRepository,
        request: draft.Mutation,
        access: WorkAccess,
    ) -> TaskDetails | None:
        """Only for fresh requests. Return the evidence projection to bind to UPDATE."""
        scope = Scope(request.workspace_id, request.project_id, request.task_id)
        current = work.get_task(scope)
        if current is None:
            raise PermissionError
        if isinstance(request, draft.End):
            offer = work.get_handoff(scope, request.offer_id)
            if (
                offer is None
                or offer.status is not HandoffStatus.OFFERED
                or request.expected_revision != offer.expected_revision
                or access.principal.id not in (offer.source_id, offer.target_id)
            ):
                raise PermissionError
            # Expiry may change the recorded outcome, never the caller's role.
            actor = access.principal.id
            if (
                (request.outcome == "rejected" and actor != offer.target_id)
                or (request.outcome == "revoked" and actor != offer.source_id)
                or (request.outcome == "expired" and access.now < offer.expires_at)
            ):
                raise PermissionError
            return None

        details = current.details
        if isinstance(request, draft.Update):
            if current.revision != request.expected_revision:
                raise PermissionError
            criteria: list[AcceptanceCriterion] = []
            for old, supplied in zip(
                details.criteria, request.criterion_results, strict=True
            ):
                if old.id != supplied.criterion_id:
                    raise PermissionError
                criteria.append(
                    replace(
                        old,
                        result=Result(supplied.result),
                        evidence=supplied.evidence_artifact_version_ids,
                    )
                )
            details = replace(details, criteria=tuple(criteria))
        _validate_evidence(self.path, db, scope, details, access)
        if isinstance(request, (draft.Offer, draft.Accept)):
            if isinstance(request, draft.Accept):
                handoff = work.get_handoff(scope, request.offer_id)
                if handoff is None:
                    raise PermissionError
                key = handoff.checkpoint_id
            else:
                key = request.checkpoint_id
            cp = work.get_checkpoint(scope, key)
            if cp is None:
                raise PermissionError
            _validate_evidence(self.path, db, scope, cp.task.details, access, cp.notes)
        return details if isinstance(request, draft.Update) else None

    def _visible(
        self,
        db: sqlite3.Connection,
        work: SQLiteWorkRepository,
        receipt: Receipt,
        access: WorkAccess,
    ) -> None:
        scope, op = receipt.envelope.scope, receipt.envelope.operation
        actor = access.principal.id
        item = receipt.result
        if item.aggregate_id != scope.task_id or receipt.actor_id != actor:
            raise PermissionError
        for revision in (item.before_revision, item.after_revision):
            if revision is not None:
                task = work.get_task(scope, revision)
                if task is None:
                    raise PermissionError
                # UPDATE binds all retained and new evidence to the after revision.
                # The before revision must exist but removed evidence may be invalid.
                if op is not TaskOperation.UPDATE or revision == item.after_revision:
                    _validate_evidence(self.path, db, scope, task.details, access)

        def checkpoint(key: UUID, creator: UUID, revision: int | None) -> None:
            cp = work.get_checkpoint(scope, key)
            if cp is None or cp.created_by != creator or cp.task.revision != revision:
                raise PermissionError
            if op is not TaskOperation.END:
                _validate_evidence(
                    self.path, db, scope, cp.task.details, access, cp.notes
                )

        if op is TaskOperation.CHECKPOINT:
            checkpoint(item.target_id, actor, item.after_revision)
        elif op in (TaskOperation.OFFER, TaskOperation.ACCEPT, TaskOperation.END):
            offer = work.get_handoff(scope, item.target_id)
            if offer is None or actor not in (offer.source_id, offer.target_id):
                raise PermissionError
            checkpoint(offer.checkpoint_id, offer.source_id, offer.expected_revision)
            if op is TaskOperation.OFFER:
                if actor != offer.source_id or item.result_ref != offer.checkpoint_id:
                    raise PermissionError
                return
            if op is TaskOperation.END and (
                (receipt.processed_at >= offer.expires_at)
                != (item.outcome is Outcome.EXPIRED)
            ):
                raise PermissionError
            if item.outcome.value != offer.status.value:
                raise PermissionError
            if (
                op is TaskOperation.ACCEPT or item.outcome is Outcome.REJECTED
            ) and actor != offer.target_id:
                raise PermissionError
            if item.outcome is Outcome.REVOKED and actor != offer.source_id:
                raise PermissionError
            if item.outcome is Outcome.ACCEPTED:
                if (
                    not item.result_ref
                    or item.result_ref != offer.accepted_checkpoint_id
                    or item.before_revision != offer.expected_revision
                ):
                    raise PermissionError
                checkpoint(item.result_ref, actor, item.after_revision)

    def execute(
        self, profile: UUID, generation: int, secret: Secret, raw: bytes
    ) -> result.TaskReceipt | result.Failure:
        try:
            if (
                type(profile) is not UUID
                or type(secret) is not Secret
                or type(raw) is not bytes
            ):
                raise PermissionError
            request = draft.parse_request(raw)
            if isinstance(request, draft.Receipt):
                if not request.command or not request.task_id:
                    raise PermissionError
                command = request.command
            elif isinstance(request, draft.Mutation):
                command = request.operation
            else:
                raise PermissionError
            op = TaskOperation(draft.COMMANDS[command])
            scope = Scope(request.workspace_id, request.project_id, request.task_id)
            require_runtime_database(self.path)
            # ExitStack outlives domain commit (including rollback on failure).
            with ExitStack() as locks, transaction(self.path) as db:
                actor, permissions = locks.enter_context(
                    self.identities.task_access(
                        self.path, scope.workspace_id, profile, generation, secret
                    )
                )
                now = utc(self.clock())
                permissions.require(actor, scope, op, now)
                access = WorkAccess(actor, permissions.legacy, now)
                check_scope_parent(db, Scope(scope.workspace_id))
                work = SQLiteWorkRepository(self.path, connection=db)
                if (
                    work.get_project(Scope(scope.workspace_id, scope.project_id))
                    is None
                ):
                    raise PermissionError
                check_scope_parent(db, scope)
                receipt = _lookup(db, actor, scope, op, request.request_key)
                fresh = receipt is None
                if receipt is None:
                    if isinstance(request, draft.Receipt):
                        raise PermissionError
                    proposed = self._admit(db, work, request, access)
                    envelope = CommandEnvelope(
                        request.request_key, scope, op, draft.request_hash(request)
                    )
                    receipt = Receipt(
                        new_id(), actor.id, envelope, _apply(db, request, access), now
                    )
                    if proposed is not None:
                        after = work.get_task(scope, receipt.result.after_revision)
                        if (
                            after is None
                            or after.details.criteria != proposed.criteria
                            or after.details.objective != proposed.objective
                        ):
                            raise PermissionError
                dto = _project(receipt, command)
                self._visible(db, work, receipt, access)
                if not isinstance(request, draft.Receipt):
                    if receipt.envelope.request_hash != draft.request_hash(request):
                        return result.Failure(
                            version="1.2", code="IDEMPOTENCY_CONFLICT", retryable=False
                        )
                    result.check_pair(
                        request,
                        result.Committed(version="1.2", operation=command, result=dto),
                    )
                if fresh:
                    _record(db, receipt)
                return dto
        except (
            IdentityDenied,
            OSError,
            ValueError,
            sqlite3.Error,
            LookupError,
            OverflowError,
        ):
            return result.Failure(version="1.2", code="UNAVAILABLE", retryable=False)
