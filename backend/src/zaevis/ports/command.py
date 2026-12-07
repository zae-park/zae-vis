"""Ports for one authenticated command transaction and local event delivery."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol
from uuid import UUID

from zaevis.domain.command import (
    CommandEnvelope,
    CommandResult,
    Delivery,
    Operation,
    Receipt,
)
from zaevis.domain.core import Actor, Scope
from zaevis.ports.activation import ActivationStore
from zaevis.ports.evidence import EvidenceRepository
from zaevis.ports.evolution import EvolutionStore
from zaevis.ports.knowledge import KnowledgeRepository
from zaevis.ports.lifecycle import LifecycleStore
from zaevis.ports.work import WorkAccess, WorkRepository
from zaevis.ports.workspace import WorkspaceRepository


@dataclass(frozen=True, slots=True)
class CommandSession:
    access: WorkAccess
    evidence: EvidenceRepository
    knowledge: KnowledgeRepository
    work: WorkRepository
    workspace: WorkspaceRepository
    lifecycle: LifecycleStore
    evolution: EvolutionStore
    activation: ActivationStore
    check_managed_reference: Callable[[str, str], None]


type Mutation = Callable[[CommandSession], CommandResult]


class CommandExecutor(Protocol):
    def execute(self, actor: Actor, envelope: CommandEnvelope, mutation: Mutation) -> Receipt: ...
    def lookup(self, actor: Actor, scope: Scope, operation: Operation, key: str) -> Receipt | None: ...


class Outbox(Protocol):
    """Internal delivery port for a trusted worker."""

    def claim(self, limit: int, lease: timedelta) -> tuple[Delivery, ...]: ...
    def acknowledge(self, event_id: UUID, token: UUID) -> bool: ...
    def retry(self, event_id: UUID, token: UUID) -> bool: ...
