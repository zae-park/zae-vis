"""Local USER commands only. No wire dispatch or credential delegation."""

import sqlite3
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from uuid import UUID

from zaevis.domain.command import (
    CommandEnvelope,
    CommandResult,
    Outcome,
    Receipt,
    canonical_hash,
)
from zaevis.domain.core import Action, Actor, Scope, authorize, new_id
from zaevis.domain.knowledge import utc
from zaevis.domain.task_access import Permissions, RecoveryOperation, TaskOperation
from zaevis.domain.work import (
    AcceptanceCriterion,
    Result,
    TaskState,
    TaskStatus,
    lease_expiration,
)
from zaevis.infrastructure.command import _lookup, _record  # pyright: ignore[reportPrivateUsage]
from zaevis.infrastructure.current_evidence import require_invalid_version
from zaevis.infrastructure.evidence import SQLiteEvidenceRepository, check_scope_parent
from zaevis.infrastructure.settings import require_runtime_database
from zaevis.infrastructure.sqlite import transaction
from zaevis.infrastructure.work import (
    SQLiteWorkRepository,
    _required_task,  # pyright: ignore[reportPrivateUsage]
    _validate_evidence,  # pyright: ignore[reportPrivateUsage]
    _write_revision,  # pyright: ignore[reportPrivateUsage]
)
from zaevis.interfaces.agent_contract import MAX_INTEGER
from zaevis.interfaces.agent_identity import AgentIdentities
from zaevis.interfaces.agent_secrets import IdentityDenied, Secret
from zaevis.ports.work import WorkAccess


@dataclass(frozen=True, slots=True)
class Recover:
    expected_revision: int
    expected_fence: int
    reason: str
    target_profile_id: UUID
    lease_seconds: int


@dataclass(frozen=True, slots=True)
class Repair:
    expected_revision: int
    expected_fence: int
    reason: str
    removals: tuple[tuple[str, UUID], ...]


class Failure(StrEnum):
    UNAVAILABLE = "UNAVAILABLE"
    CONFLICT = "IDEMPOTENCY_CONFLICT"


def _now() -> datetime:
    return datetime.now(UTC)


def _validate(request: Recover | Repair) -> RecoveryOperation:
    if (
        type(request.expected_revision) is not int
        or not 1 <= request.expected_revision <= MAX_INTEGER
        or type(request.expected_fence) is not int
        or not 1 <= request.expected_fence <= MAX_INTEGER
        or type(request.reason) is not str
        or not request.reason.strip()
        or len(request.reason.encode()) > 4096
    ):
        raise PermissionError
    if isinstance(request, Recover):
        if (
            type(request.target_profile_id) is not UUID
            or type(request.lease_seconds) is not int
            or not 1 <= request.lease_seconds <= 86400
        ):
            raise PermissionError
        return RecoveryOperation.RECOVER
    if type(request.removals) is not tuple or not request.removals:
        raise PermissionError
    for pair in request.removals:
        if (
            type(pair) is not tuple
            or len(pair) != 2
            or type(pair[0]) is not str
            or not pair[0].strip()
            or type(pair[1]) is not UUID
        ):
            raise PermissionError
    if len(set(request.removals)) != len(request.removals):
        raise PermissionError
    return RecoveryOperation.REPAIR


class TaskRecovery:
    def __init__(
        self,
        path: Path,
        identities: AgentIdentities,
        clock: Callable[[], datetime] = _now,
    ):
        self.path = path
        self.identities = identities
        self.clock = clock

    def _repair(
        self,
        db: sqlite3.Connection,
        task: TaskState,
        request: Repair,
        access: WorkAccess,
    ) -> TaskState:
        repo = SQLiteEvidenceRepository(self.path, connection=db)
        original = task.details.criteria
        if len({c.id for c in original}) != len(original):
            raise PermissionError
        remaining = set(request.removals)
        criteria: list[AcceptanceCriterion] = []
        for criterion in original:
            remove = {v for name, v in remaining if name == criterion.id}
            if not remove:
                criteria.append(criterion)
                continue
            for version in remove:
                if criterion.evidence.count(version) != 1:
                    raise PermissionError
                require_invalid_version(
                    repo, self.path.parent, task.scope, version, access
                )
                remaining.remove((criterion.id, version))
            criteria.append(
                replace(
                    criterion,
                    result=Result.NOT_RUN,
                    evidence=tuple(v for v in criterion.evidence if v not in remove),
                )
            )
        if remaining:
            raise PermissionError
        details = replace(
            task.details,
            criteria=tuple(criteria),
            blockers=(
                *task.details.blockers,
                "Invalid evidence removed. Review criteria before restart.",
            ),
        )
        _validate_evidence(self.path, db, task.scope, details, access)
        return replace(
            task,
            status=TaskStatus.BLOCKED,
            details=details,
            owner_id=None,
            lease_until=None,
        )

    def _change(
        self,
        db: sqlite3.Connection,
        scope: Scope,
        request: Recover | Repair,
        access: WorkAccess,
        destination: tuple[Actor, Permissions] | None,
    ) -> CommandResult:
        task = _required_task(db, scope)
        task.require_current(request.expected_revision)
        if (
            task.status is not TaskStatus.IN_PROGRESS
            or task.lease_until is None
            or access.now < task.lease_until
            or task.fence != request.expected_fence
            or max(task.revision, task.fence) >= MAX_INTEGER
            or scope.task_id is None
        ):
            raise PermissionError
        if isinstance(request, Recover):
            if destination is None:
                raise PermissionError
            actor, permissions = destination
            if actor.id == task.owner_id:
                raise PermissionError
            permissions.require(actor, scope, TaskOperation.CLAIM, access.now)
            _validate_evidence(self.path, db, scope, task.details, access)
            _validate_evidence(
                self.path,
                db,
                scope,
                task.details,
                WorkAccess(actor, permissions.legacy, access.now),
            )
            updated = replace(
                task,
                owner_id=actor.id,
                lease_until=lease_expiration(
                    access.now, timedelta(seconds=request.lease_seconds)
                ),
            )
        else:
            updated = self._repair(db, task, request, access)
        updated = replace(updated, revision=task.revision + 1, fence=task.fence + 1)
        _write_revision(db, updated)
        db.execute(
            "UPDATE task_handoff SET status='revoked' WHERE task_id=? AND status='offered'",
            (str(scope.task_id),),
        )
        return CommandResult(
            scope.task_id,
            before_revision=task.revision,
            after_revision=updated.revision,
            aggregate_id=scope.task_id,
        )

    def _visible(
        self, db: sqlite3.Connection, receipt: Receipt, access: WorkAccess
    ) -> None:
        scope = receipt.envelope.scope
        item = receipt.result
        if (
            item.outcome is not Outcome.APPLIED
            or item.target_id != scope.task_id
            or item.aggregate_id != scope.task_id
            or item.result_ref is not None
            or item.before_revision is None
            or item.after_revision != item.before_revision + 1
        ):
            raise PermissionError
        repo = SQLiteWorkRepository(self.path, connection=db)
        before = repo.get_task(scope, item.before_revision)
        after = repo.get_task(scope, item.after_revision)
        if before is None or after is None or after.fence != before.fence + 1:
            raise PermissionError
        if receipt.envelope.operation is RecoveryOperation.RECOVER:
            _validate_evidence(self.path, db, scope, before.details, access)
        _validate_evidence(self.path, db, scope, after.details, access)

    def execute(
        self, user: Secret, scope: Scope, key: str, request: Recover | Repair
    ) -> Receipt | Failure:
        if type(request) not in (Recover, Repair):
            return Failure.UNAVAILABLE
        try:
            op = _validate(request)
        except (ValueError, TypeError, PermissionError):
            return Failure.UNAVAILABLE
        return self._run(user, scope, key, op, request)

    def lookup(
        self, user: Secret, scope: Scope, key: str, operation: RecoveryOperation
    ) -> Receipt | Failure:
        return self._run(user, scope, key, operation, None)

    def _run(
        self,
        user: Secret,
        scope: Scope,
        key: str,
        op: RecoveryOperation,
        request: Recover | Repair | None,
    ) -> Receipt | Failure:
        try:
            if (
                type(op) is not RecoveryOperation
                or type(user) is not Secret
                or type(key) is not str
                or type(scope) is not Scope
                or type(scope.task_id) is not UUID
                or type(scope.project_id) is not UUID
                or type(scope.workspace_id) is not UUID
            ):
                raise PermissionError
            require_runtime_database(self.path)
            target = request.target_profile_id if isinstance(request, Recover) else None
            with ExitStack() as locks, transaction(self.path) as db:
                actor, grants, destination = locks.enter_context(
                    self.identities.recovery_access(
                        self.path, scope.workspace_id, user, target
                    )
                )
                now = utc(self.clock())
                access = WorkAccess(actor, grants, now)
                for action in (Action.READ, Action.WRITE):
                    authorize(actor, grants, action, scope, now)
                for parent in (
                    Scope(scope.workspace_id),
                    Scope(scope.workspace_id, scope.project_id),
                    scope,
                ):
                    check_scope_parent(db, parent)
                digest = canonical_hash((op, scope, request))
                envelope = CommandEnvelope(key, scope, op, digest)
                prior = _lookup(db, actor, scope, op, key)
                if prior is not None:
                    self._visible(db, prior, access)
                    if request is not None and prior.envelope.request_hash != digest:
                        return Failure.CONFLICT
                    return prior
                if request is None:
                    raise PermissionError
                item = self._change(db, scope, request, access, destination)
                receipt = Receipt(new_id(), actor.id, envelope, item, now)
                self._visible(db, receipt, access)
                _record(db, receipt)
                return receipt
        except (
            IdentityDenied,
            OSError,
            ValueError,
            sqlite3.Error,
            LookupError,
            OverflowError,
            TypeError,
        ):
            return Failure.UNAVAILABLE
