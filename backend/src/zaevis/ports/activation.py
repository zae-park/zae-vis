"""Typed plans for the additive, zero-conversion activation policy."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol
from uuid import UUID

from zaevis.domain.core import Scope
from zaevis.domain.evolution import ProposalStatus
from zaevis.ports.evolution import RegistryBaseline

if TYPE_CHECKING:
    from zaevis.ports.command import CommandSession


class Stage(StrEnum):
    PLANNED = "planned"
    RUNNING = "running"
    VALIDATED = "validated"
    APPLIED = "applied"


@dataclass(frozen=True, slots=True)
class ActivationPlan:
    id: UUID
    scope: Scope
    proposal_id: UUID
    proposal_hash: str
    before_revision: int
    after: RegistryBaseline
    targets: tuple[tuple[UUID, int], ...]
    ambiguous: tuple[str, ...]
    hash: str
    policy_version: int = 1


@dataclass(frozen=True, slots=True)
class ActivationApproval:
    hash: str
    actor_id: UUID
    at: datetime


@dataclass(frozen=True, slots=True)
class RunEvent:
    stage: Stage
    actor_id: UUID
    at: datetime


class WorkflowState(StrEnum):
    AWAITING_EXECUTION_APPROVAL = "awaiting_execution_approval"
    READY_TO_APPLY = "ready_to_apply"
    APPLIED = "applied"
    REJECTED = "rejected"
    DEFERRED = "deferred"
    STALE = "stale"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class ActivationWorkflow:
    plan: ActivationPlan
    proposal_status: ProposalStatus
    approval: ActivationApproval | None
    events: tuple[RunEvent, ...]
    state: WorkflowState


class ActivationStore(Protocol):
    def draft(self, session: CommandSession, scope: Scope, proposal: UUID, plan: UUID) -> ActivationPlan: ...
    def get(self, session: CommandSession, scope: Scope, plan: UUID) -> ActivationPlan | None: ...
    def workflow(self, session: CommandSession, scope: Scope, plan: UUID) -> ActivationWorkflow | None: ...
    def events(self, session: CommandSession, scope: Scope, plan: UUID) -> tuple[RunEvent, ...]: ...
    def prepare(self, session: CommandSession, scope: Scope, proposal: UUID, plan: UUID) -> None: ...
    def approve(self, session: CommandSession, scope: Scope, plan: UUID, digest: str) -> None: ...
    def apply(self, session: CommandSession, scope: Scope, plan: UUID, digest: str) -> ActivationPlan: ...
