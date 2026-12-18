"""Project and task state and the handoff contracts."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID

from zaevis.domain.core import Scope, require_revision
from zaevis.domain.knowledge import utc


class ProjectStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class TaskStatus(StrEnum):
    PROPOSED = "proposed"
    READY = "ready"
    IN_PROGRESS = "in_progress"
    BLOCKED = "blocked"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class Result(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    NOT_RUN = "not_run"


class HandoffStatus(StrEnum):
    OFFERED = "offered"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    EXPIRED = "expired"
    REVOKED = "revoked"


@dataclass(frozen=True, slots=True)
class DecisionRef:
    asset_id: UUID
    revision: int

    def __post_init__(self) -> None:
        require_revision(self.revision)


@dataclass(frozen=True, slots=True)
class ProjectState:
    scope: Scope
    objective: str
    status: ProjectStatus = ProjectStatus.ACTIVE
    revision: int = 1
    decisions: tuple[DecisionRef, ...] = ()

    def __post_init__(self) -> None:
        if self.scope.project_id is None or self.scope.task_id is not None:
            raise ValueError("project scope required")
        if not self.objective.strip():
            raise ValueError("project objective required")
        require_revision(self.revision)


@dataclass(frozen=True, slots=True)
class AcceptanceCriterion:
    id: str
    description: str
    result: Result = Result.NOT_RUN
    evidence: tuple[UUID, ...] = ()

    def __post_init__(self) -> None:
        if not self.id.strip() or not self.description.strip():
            raise ValueError("criterion requires ID and description")
        if self.result == Result.PASSED and not self.evidence:
            raise ValueError("passed criterion requires artifact evidence")


@dataclass(frozen=True, slots=True)
class TaskDetails:
    objective: str
    next_action: str = ""
    blockers: tuple[str, ...] = ()
    criteria: tuple[AcceptanceCriterion, ...] = ()

    def __post_init__(self) -> None:
        if not self.objective.strip():
            raise ValueError("task objective required")
        if len({criterion.id for criterion in self.criteria}) != len(self.criteria):
            raise ValueError("duplicate criterion ID")


@dataclass(frozen=True, slots=True)
class TaskState:
    scope: Scope
    details: TaskDetails
    status: TaskStatus = TaskStatus.PROPOSED
    revision: int = 1
    owner_id: UUID | None = None
    lease_until: datetime | None = None
    fence: int = 0

    def __post_init__(self) -> None:
        if self.scope.task_id is None:
            raise ValueError("task scope required")
        require_revision(self.revision)
        if self.lease_until is not None:
            object.__setattr__(self, "lease_until", utc(self.lease_until))
        owned = self.status == TaskStatus.IN_PROGRESS
        if owned != (self.owner_id is not None) or owned != (self.lease_until is not None):
            raise ValueError("in-progress task requires owner and lease")
        if self.fence < (1 if owned else 0):
            raise ValueError("invalid fencing token")

    def require_current(self, revision: int) -> None:
        require_revision(revision)
        if self.revision != revision:
            raise ValueError("stale task revision")

    def require_owner(self, actor_id: UUID, fence: int, now: datetime) -> None:
        if self.owner_id != actor_id:
            raise PermissionError("current task owner required")
        if type(fence) is not int or fence != self.fence:
            raise ValueError("stale fencing token")
        if self.lease_until is None or utc(now) >= self.lease_until:
            raise PermissionError("task lease expired")


_TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    TaskStatus.PROPOSED: {TaskStatus.READY, TaskStatus.CANCELLED},
    TaskStatus.READY: {TaskStatus.IN_PROGRESS, TaskStatus.CANCELLED},
    TaskStatus.IN_PROGRESS: {
        TaskStatus.IN_PROGRESS, TaskStatus.BLOCKED, TaskStatus.COMPLETED, TaskStatus.CANCELLED,
    },
    TaskStatus.BLOCKED: {TaskStatus.READY, TaskStatus.CANCELLED},
    TaskStatus.COMPLETED: set(),
    TaskStatus.CANCELLED: set(),
}


def lease_expiration(now: datetime, duration: timedelta) -> datetime:
    if not timedelta() < duration <= timedelta(days=1):
        raise ValueError("lease duration must be positive and at most one day")
    return utc(now) + duration


def advance(
    task: TaskState, status: TaskStatus, details: TaskDetails, actor_id: UUID,
    now: datetime, fence: int, duration: timedelta | None,
) -> TaskState:
    if status not in _TRANSITIONS[task.status]:
        raise ValueError("invalid task transition")
    if task.status == TaskStatus.IN_PROGRESS:
        task.require_owner(actor_id, fence, now)
    if status == TaskStatus.READY and (not details.criteria or details.blockers):
        raise ValueError("ready task requires criteria and resolved blockers")
    if status == TaskStatus.BLOCKED and not details.blockers:
        raise ValueError("blocked task requires blockers")
    if status == TaskStatus.COMPLETED and (
        not details.criteria or details.blockers
        or any(criterion.result != Result.PASSED for criterion in details.criteria)
    ):
        raise ValueError("completion requires all criteria passed and no blockers")
    if task.status in {TaskStatus.READY, TaskStatus.IN_PROGRESS} and (
        tuple((item.id, item.description) for item in task.details.criteria)
        != tuple((item.id, item.description) for item in details.criteria)
    ):
        raise ValueError("criteria may only be replanned before execution")
    if status != TaskStatus.IN_PROGRESS:
        if duration is not None:
            raise ValueError("lease requires in-progress state")
        return replace(task, status=status, details=details, revision=task.revision + 1,
                       owner_id=None, lease_until=None)
    if task.status == TaskStatus.READY:
        if duration is None:
            raise ValueError("acquisition requires a lease duration")
        if type(fence) is not int or fence != task.fence:
            raise ValueError("stale fencing token")
        return replace(task, status=status, details=details, revision=task.revision + 1,
                       owner_id=actor_id, lease_until=lease_expiration(now, duration),
                       fence=task.fence + 1)
    return replace(task, details=details, revision=task.revision + 1,
                   lease_until=task.lease_until if duration is None else lease_expiration(now, duration))


@dataclass(frozen=True, slots=True)
class TestOutcome:
    name: str
    result: Result


@dataclass(frozen=True, slots=True)
class CheckpointNotes:
    summary: str
    completed: tuple[str, ...] = ()
    remaining: tuple[str, ...] = ()
    decisions: tuple[DecisionRef, ...] = ()
    artifacts: tuple[UUID, ...] = ()
    tests: tuple[TestOutcome, ...] = ()

    def __post_init__(self) -> None:
        if not self.summary.strip():
            raise ValueError("checkpoint summary required")


@dataclass(frozen=True, slots=True)
class Checkpoint:
    id: UUID
    task: TaskState
    notes: CheckpointNotes
    created_by: UUID


@dataclass(frozen=True, slots=True)
class Handoff:
    id: UUID
    scope: Scope
    checkpoint_id: UUID
    expected_revision: int
    source_id: UUID
    target_id: UUID
    fence: int
    expires_at: datetime
    status: HandoffStatus = HandoffStatus.OFFERED
    accepted_checkpoint_id: UUID | None = None
