"""Task permissions are exact and never participate in legacy Grant inheritance."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from zaevis.domain.core import Action, Actor, ActorKind, Grant, Scope, authorize


class TaskAction(StrEnum):
    CLAIM = "task_claim"
    UPDATE = "task_update"
    CHECKPOINT = "task_checkpoint"
    OFFER = "task_offer"
    ACCEPT = "task_accept"
    END = "task_end"


class RecoveryOperation(StrEnum):
    RECOVER = "task.recover"
    REPAIR = "task.repair"


class TaskOperation(StrEnum):
    CLAIM = "task.claim"
    RENEW = "task.renew"
    REACQUIRE = "task.reacquire"
    UPDATE = "task.progress"
    FINISH = "task.finish"
    CHECKPOINT = "task.checkpoint"
    OFFER = "task.offer"
    ACCEPT = "task.accept"
    END = "task.end"


_REQUIRED = {
    TaskOperation.CLAIM: TaskAction.CLAIM,
    TaskOperation.RENEW: TaskAction.CLAIM,
    TaskOperation.REACQUIRE: TaskAction.CLAIM,
    TaskOperation.UPDATE: TaskAction.UPDATE,
    TaskOperation.FINISH: TaskAction.UPDATE,
    TaskOperation.CHECKPOINT: TaskAction.CHECKPOINT,
    TaskOperation.OFFER: TaskAction.OFFER,
    TaskOperation.ACCEPT: TaskAction.ACCEPT,
    TaskOperation.END: TaskAction.END,
}


@dataclass(frozen=True, slots=True)
class TaskGrant:
    actor_id: UUID
    scope: Scope
    action: TaskAction
    expires_at: datetime | None = None

    def __post_init__(self) -> None:
        if (
            type(self.action) is not TaskAction
            or not self.scope.project_id
            or not self.scope.task_id
            or (self.expires_at is not None and self.expires_at.utcoffset() is None)
        ):
            raise ValueError("invalid task permission")


@dataclass(frozen=True, slots=True)
class Permissions:
    legacy: tuple[Grant, ...] = ()
    tasks: tuple[TaskGrant, ...] = ()

    def require(
        self, actor: Actor, scope: Scope, operation: TaskOperation, now: datetime
    ) -> None:
        if type(operation) is not TaskOperation:
            raise PermissionError
        self._require_action(actor, scope, now, _REQUIRED[operation])

    def require_own_lease(self, actor: Actor, scope: Scope, now: datetime) -> None:
        self._require_action(actor, scope, now, None)

    def _require_action(
        self, actor: Actor, scope: Scope, now: datetime, action: TaskAction | None
    ) -> None:
        if (
            actor.kind is not ActorKind.AGENT
            or not scope.project_id
            or not scope.task_id
        ):
            raise PermissionError
        for parent in (
            Scope(scope.workspace_id),
            Scope(scope.workspace_id, scope.project_id),
            scope,
        ):
            authorize(actor, self.legacy, Action.READ, parent, now)
        if not any(
            g.actor_id == actor.id
            and g.scope == scope
            and (action is None or g.action is action)
            and (g.expires_at is None or now < g.expires_at)
            for g in self.tasks
        ):
            raise PermissionError
