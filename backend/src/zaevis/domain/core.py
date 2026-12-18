"""Stable identities and deny-by-default scope rules."""
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4


def new_id() -> UUID:
    return uuid4()


def require_revision(value: int) -> None:
    if type(value) is not int or value < 1:
        raise ValueError("invalid revision")


@dataclass(frozen=True, slots=True)
class Scope:
    workspace_id: UUID
    project_id: UUID | None = None
    task_id: UUID | None = None

    def __post_init__(self) -> None:
        if self.task_id is not None and self.project_id is None:
            raise ValueError("task requires project")

    def contains(self, other: "Scope") -> bool:
        """Check the scope hierarchy structurally; storage verifies parent existence."""
        return (
            self.workspace_id == other.workspace_id
            and (self.project_id is None or self.project_id == other.project_id)
            and (self.task_id is None or self.task_id == other.task_id)
        )


class ActorKind(StrEnum):
    USER = "user"
    AGENT = "agent"
    SYSTEM = "system"


class Action(StrEnum):
    READ = "read"
    PROPOSE = "propose"
    IMPORT_PACKAGE = "import_package"
    IMPORT_LEGACY = "import_legacy"
    APPROVE_KNOWLEDGE = "approve_knowledge"
    MANAGE_EVIDENCE = "manage_evidence"
    APPROVE_EVOLUTION = "approve_evolution"
    WRITE = "write"


@dataclass(frozen=True, slots=True)
class Actor:
    id: UUID
    workspace_id: UUID
    kind: ActorKind


@dataclass(frozen=True, slots=True)
class Grant:
    actor_id: UUID
    scope: Scope
    action: Action
    expires_at: datetime | None = None
    revoked_at: datetime | None = None


def authorize(actor: Actor, grants: tuple[Grant, ...], action: Action,
              scope: Scope, now: datetime) -> None:
    """Evaluate an authenticated actor and grants loaded by the application."""
    if now.utcoffset() is None:
        raise ValueError("timezone required")
    if actor.workspace_id != scope.workspace_id:
        raise PermissionError("denied")
    if action in {Action.APPROVE_EVOLUTION, Action.APPROVE_KNOWLEDGE, Action.MANAGE_EVIDENCE, Action.IMPORT_LEGACY, Action.IMPORT_PACKAGE} and actor.kind != ActorKind.USER:
        raise PermissionError("user approval required")
    for grant in grants:
        if (grant.actor_id == actor.id and grant.scope.contains(scope)
                and grant.action == action and grant.revoked_at is None
                and (grant.expires_at is None or now < grant.expires_at)):
            return
    raise PermissionError("denied")


class ReferenceUnavailable(PermissionError):
    """The caller may not determine whether a reference exists."""


def require_source_read(actor: Actor, grants: tuple[Grant, ...], scope: Scope, now: datetime) -> None:
    try:
        authorize(actor, grants, Action.READ, scope, now)
    except PermissionError:
        raise ReferenceUnavailable("source unavailable") from None
