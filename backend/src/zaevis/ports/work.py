"""Work storage contract. Actor and Grant values come from the trusted application."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol
from uuid import UUID

from zaevis.domain.core import Actor, Grant, Scope
from zaevis.domain.work import (
    Checkpoint,
    CheckpointNotes,
    Handoff,
    HandoffStatus,
    ProjectState,
    TaskDetails,
    TaskState,
    TaskStatus,
)


@dataclass(frozen=True, slots=True)
class WorkAccess:
    principal: Actor
    grants: tuple[Grant, ...]
    now: datetime


@dataclass(frozen=True, slots=True)
class TaskChange:
    revision: int
    fence: int
    status: TaskStatus
    details: TaskDetails
    lease_duration: timedelta | None = None


class WorkRepository(Protocol):
    def create_project(self, state: ProjectState, access: WorkAccess) -> ProjectState: ...
    def update_project(self, state: ProjectState, access: WorkAccess) -> ProjectState: ...
    def list_projects(self, workspace_id: UUID, after: UUID | None, limit: int) -> tuple[ProjectState, ...]: ...
    def get_project(self, scope: Scope) -> ProjectState | None: ...
    def create_task(self, scope: Scope, details: TaskDetails, access: WorkAccess) -> TaskState: ...
    def change_task(self, scope: Scope, change: TaskChange, access: WorkAccess) -> TaskState: ...
    def get_task(self, scope: Scope, revision: int | None = None) -> TaskState | None: ...
    def checkpoint(
        self, scope: Scope, revision: int, fence: int, notes: CheckpointNotes, access: WorkAccess,
    ) -> Checkpoint: ...
    def get_checkpoint(self, scope: Scope, checkpoint_id: UUID) -> Checkpoint | None: ...
    def offer(
        self, scope: Scope, checkpoint_id: UUID, revision: int, fence: int,
        target: Actor, expires_at: datetime, access: WorkAccess,
    ) -> Handoff: ...
    def accept(
        self, scope: Scope, offer_id: UUID, duration: timedelta, access: WorkAccess, *,
        replay_accepted: bool = True,
    ) -> Handoff: ...
    def close_offer(
        self, scope: Scope, offer_id: UUID, outcome: HandoffStatus, access: WorkAccess,
    ) -> Handoff: ...
    def get_handoff(self, scope: Scope, offer_id: UUID) -> Handoff | None: ...
