"""Internal task commands and bounded evidence reads. No transport registration."""

import base64
import sqlite3
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal
from uuid import UUID

from zaevis.domain.command import CommandEnvelope, CommandResult, Outcome, Receipt
from zaevis.domain.core import Action, Scope, authorize, new_id
from zaevis.domain.knowledge import utc
from zaevis.domain.task_access import TaskOperation
from zaevis.domain.work import (
    AcceptanceCriterion,
    CheckpointNotes,
    DecisionRef,
    HandoffStatus,
    Result,
    TaskState,
    TaskStatus,
    TestOutcome,
    advance,
    lease_expiration,
)
from zaevis.infrastructure.command import _lookup, _record  # pyright: ignore[reportPrivateUsage]
from zaevis.infrastructure.current_evidence import Selection, observe_version
from zaevis.infrastructure.evidence import SQLiteEvidenceRepository, check_scope_parent
from zaevis.infrastructure.settings import require_runtime_database
from zaevis.infrastructure.sqlite import transaction
from zaevis.infrastructure.work import (
    SQLiteWorkRepository,
    _required_task,  # pyright: ignore[reportPrivateUsage]
    _validate_evidence,  # pyright: ignore[reportPrivateUsage]
    _write_checkpoint,  # pyright: ignore[reportPrivateUsage]
    _write_revision,  # pyright: ignore[reportPrivateUsage]
)
from zaevis.interfaces import agent_contract_v12 as draft
from zaevis.interfaces import agent_result_v12 as result
from zaevis.interfaces.agent_contract import MAX_INTEGER
from zaevis.interfaces.agent_identity import AgentIdentities, RegistryBusy
from zaevis.interfaces.agent_secrets import IdentityDenied, Secret
from zaevis.interfaces.handoff_v12 import Handoffs, close
from zaevis.ports.work import WorkAccess


def _now() -> datetime:
    return datetime.now(UTC)


def _apply(
    db: sqlite3.Connection, request: draft.Mutation, access: WorkAccess
) -> CommandResult:
    if isinstance(request, draft.End):
        return close(
            db,
            Scope(request.workspace_id, request.project_id, request.task_id),
            request,
            access,
        )
    if not isinstance(request, (draft.Claim, draft.Renew)):
        raise PermissionError
    scope = Scope(request.workspace_id, request.project_id, request.task_id)
    current = _required_task(db, scope)
    current.require_current(request.expected_revision)
    if current.fence != request.expected_fence or current.revision >= MAX_INTEGER:
        raise PermissionError
    actor = access.principal.id
    fence = current.fence
    if isinstance(request, draft.Claim):
        if current.status is not TaskStatus.READY or current.owner_id is not None:
            raise PermissionError
        fence += 1
    else:
        if (
            current.status is not TaskStatus.IN_PROGRESS
            or current.owner_id != actor
            or current.lease_until is None
        ):
            raise PermissionError
        if request.operation == "renew_task":
            current.require_owner(actor, fence, access.now)
        elif (
            request.operation == "reacquire_task" and access.now >= current.lease_until
        ):
            fence += 1
        else:
            raise PermissionError
    if fence > MAX_INTEGER:
        raise PermissionError
    updated = replace(
        current,
        revision=current.revision + 1,
        status=TaskStatus.IN_PROGRESS,
        owner_id=actor,
        fence=fence,
        lease_until=lease_expiration(
            access.now, timedelta(seconds=request.lease_seconds)
        ),
    )
    _write_revision(db, updated)
    return CommandResult(
        request.task_id,
        before_revision=current.revision,
        after_revision=updated.revision,
        aggregate_id=request.task_id,
    )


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


def _evidence(
    path: Path,
    db: sqlite3.Connection,
    scope: Scope,
    request: draft.Evidence,
    access: WorkAccess,
) -> result.Evidence | result.Failure:
    for parent in (
        Scope(scope.workspace_id),
        Scope(scope.workspace_id, scope.project_id),
        scope,
    ):
        authorize(access.principal, access.grants, Action.READ, parent, access.now)
    version, observed = observe_version(
        SQLiteEvidenceRepository(path, connection=db),
        path.parent,
        scope,
        request.artifact_version_id,
        access,
        Selection(request.locator, request.observed_hash, request.mode == "content"),
    )
    too_large = result.Failure(
        version="1.2", code="RESPONSE_TOO_LARGE", retryable=False
    )
    if (request.mode == "content" and observed.content is None) or len(
        version.media_type
    ) > 1024 * 1024:
        return too_large
    dto = result.Evidence.model_validate(
        {
            "artifact_version_id": str(version.id),
            "media_type": version.media_type,
            "digest": version.digest,
            "locator": request.locator,
            "observed_hash": observed.digest,
            "byte_length": observed.length,
            "content_base64": base64.b64encode(observed.content).decode("ascii")
            if observed.content is not None
            else None,
        }
    )
    response = result.Success[Literal["get_evidence"], result.Evidence](
        version="1.2", operation="get_evidence", result=dto
    )
    if len(response.model_dump_json().encode()) > 1024 * 1024:
        return too_large
    result.check_pair(request, response)
    return dto


def _notes(notes: draft.Notes) -> CheckpointNotes:
    return CheckpointNotes(
        notes.summary,
        notes.completed,
        notes.remaining,
        tuple(DecisionRef(d.asset_id, d.revision) for d in notes.decisions),
        notes.artifacts,
        tuple(TestOutcome(t.name, Result(t.result)) for t in notes.tests),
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
    ) -> TaskState | CheckpointNotes | None:
        """Compute the complete permitted write only for a fresh request."""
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

        if isinstance(request, (draft.Offer, draft.Accept)):
            return None  # Handoffs checks the linked snapshot for both actors.
        details = current.details
        if isinstance(request, (draft.Update, draft.Finish, draft.Checkpoint)):
            current.require_current(request.expected_revision)
            current.require_owner(
                access.principal.id, request.expected_fence, access.now
            )
            if isinstance(request, draft.Checkpoint):
                # _write_checkpoint validates the snapshot and notes together before INSERT.
                return _notes(request.notes)
            if current.revision >= MAX_INTEGER:
                raise PermissionError
        if isinstance(request, draft.Update):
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
            details = replace(
                details,
                criteria=tuple(criteria),
                next_action=request.next_action,
                blockers=request.blockers,
            )
        _validate_evidence(self.path, db, scope, details, access)
        if isinstance(request, (draft.Update, draft.Finish)):
            status = (
                TaskStatus(request.status)
                if isinstance(request, draft.Update)
                else TaskStatus.COMPLETED
            )
            return advance(
                current,
                status,
                details,
                access.principal.id,
                access.now,
                request.expected_fence,
                None,
            )
        return None

    def _persist(
        self,
        db: sqlite3.Connection,
        work: SQLiteWorkRepository,
        scope: Scope,
        request: draft.Mutation,
        access: WorkAccess,
        proposed: TaskState | CheckpointNotes | None,
    ) -> CommandResult:
        if isinstance(proposed, TaskState):
            _write_revision(db, proposed)
            if work.get_task(scope) != proposed:
                raise PermissionError
            return CommandResult(
                request.task_id,
                before_revision=request.expected_revision,
                after_revision=proposed.revision,
                aggregate_id=request.task_id,
            )
        if isinstance(proposed, CheckpointNotes):
            task = _required_task(db, scope)
            cp = _write_checkpoint(self.path, db, task, proposed, access)
            if (
                cp.task != task
                or cp.notes != proposed
                or cp.created_by != access.principal.id
                or work.get_checkpoint(scope, cp.id) != cp
                or work.get_task(scope) != task
            ):
                raise PermissionError
            return CommandResult(
                cp.id, after_revision=task.revision, aggregate_id=request.task_id
            )
        return _apply(db, request, access)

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
                # Checkpoint validation below includes the complete pinned Task.
                if op is not TaskOperation.CHECKPOINT and (
                    op is not TaskOperation.UPDATE or revision == item.after_revision
                ):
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
            if op in (TaskOperation.END, TaskOperation.ACCEPT) and (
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
    ) -> (
        result.TaskReceipt
        | result.Lease
        | result.Evidence
        | result.Handoff
        | result.Offers
        | result.Failure
    ):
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
            elif isinstance(
                request,
                (draft.OwnLease, draft.Evidence, draft.ListOffers, draft.GetOffer),
            ):
                command = None
            elif isinstance(request, draft.Mutation):
                command = request.operation
            else:
                raise PermissionError
            scope = Scope(request.workspace_id, request.project_id, request.task_id)
            require_runtime_database(self.path)
            # ExitStack outlives domain commit (including rollback on failure).
            with ExitStack() as locks, transaction(self.path) as db:
                actor, permissions, peer = locks.enter_context(
                    self.identities.task_access(
                        self.path,
                        scope.workspace_id,
                        profile,
                        generation,
                        secret,
                        read_only=isinstance(request, draft.Evidence),
                    )
                )
                now = utc(self.clock())
                access = WorkAccess(actor, permissions.legacy, now)
                check_scope_parent(db, Scope(scope.workspace_id))
                work = SQLiteWorkRepository(self.path, connection=db)
                if (
                    work.get_project(Scope(scope.workspace_id, scope.project_id))
                    is None
                ):
                    raise PermissionError
                check_scope_parent(db, scope)
                if isinstance(request, (draft.GetOffer, draft.ListOffers)):
                    return Handoffs(self.path, db, scope, access, peer).read(
                        request, permissions
                    )
                if isinstance(request, draft.Evidence):
                    return _evidence(self.path, db, scope, request, access)
                if isinstance(request, draft.OwnLease):
                    permissions.require_own_lease(actor, scope, now)
                    current = _required_task(db, scope)
                    if (
                        current.status is not TaskStatus.IN_PROGRESS
                        or current.owner_id != actor.id
                        or current.lease_until is None
                    ):
                        raise PermissionError
                    return result.Lease.model_validate(
                        {
                            "task_id": str(scope.task_id),
                            "revision": current.revision,
                            "status": current.status.value,
                            "fence": current.fence,
                            "lease_until": current.lease_until.isoformat(),
                            "lease_active": now < current.lease_until,
                        }
                    )
                if command is None:
                    raise PermissionError
                op = TaskOperation(draft.COMMANDS[command])
                permissions.require(actor, scope, op, now)
                receipt = _lookup(db, actor, scope, op, request.request_key)
                fresh = receipt is None
                if receipt is None:
                    if isinstance(request, draft.Receipt):
                        raise PermissionError
                    proposed = self._admit(db, work, request, access)
                    envelope = CommandEnvelope(
                        request.request_key, scope, op, draft.request_hash(request)
                    )
                    if isinstance(request, draft.Offer):
                        item = Handoffs(self.path, db, scope, access, peer).offer(
                            request
                        )
                    elif isinstance(request, draft.Accept):
                        item = Handoffs(self.path, db, scope, access, peer).accept(
                            request
                        )
                    else:
                        item = self._persist(db, work, scope, request, access, proposed)
                    receipt = Receipt(new_id(), actor.id, envelope, item, now)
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
        except RegistryBusy:
            raise
        except sqlite3.OperationalError as exc:
            if getattr(exc,"sqlite_errorcode",0) & 255 in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED):
                raise
            return result.Failure(version="1.2", code="UNAVAILABLE", retryable=False)
        except (
            IdentityDenied,
            OSError,
            ValueError,
            sqlite3.Error,
            LookupError,
            OverflowError,
        ):
            return result.Failure(version="1.2", code="UNAVAILABLE", retryable=False)
