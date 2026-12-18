"""Durable, workspace-scoped Concept Evolution records."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol
from uuid import UUID

from zaevis.domain.concept import ConceptDefinition, ConceptRef, SchemaRef
from zaevis.domain.core import Scope
from zaevis.domain.evidence import SourceRef
from zaevis.domain.evolution import Choice, EvolutionDecision, EvolutionProposal
from zaevis.domain.registry import TypeDefinition

if TYPE_CHECKING:
    from zaevis.ports.command import CommandSession

PLAN_HASH_VERSION = 2


@dataclass(frozen=True, slots=True)
class Snapshots:
    schemas: tuple[TypeDefinition, ...] = ()
    concepts: tuple[ConceptDefinition, ...] = ()


@dataclass(frozen=True, slots=True)
class RegistryBaseline:
    revision: int
    active: tuple[ConceptRef, ...]
    schemas: tuple[SchemaRef, ...]


@dataclass(frozen=True, slots=True)
class EvolutionRecord:
    proposal: EvolutionProposal
    provenance: tuple[SourceRef, ...]
    plan_hash: str
    author_id: UUID
    submitted_at: datetime
    hash_version: int = PLAN_HASH_VERSION
    decision: EvolutionDecision | None = None


@dataclass(frozen=True, slots=True)
class MigrationRun:
    id: UUID
    proposal_id: UUID
    plan_hash: str
    registry_revision: int
    recorded_at: datetime
    stage: str = "planned"


class SchemaOrigin(StrEnum):
    BOOTSTRAP = "bootstrap"
    EXECUTION_APPROVAL = "execution_approval"


class EvolutionStore(Protocol):
    def baseline(self, scope: Scope) -> RegistryBaseline | None: ...
    def schema(self, scope: Scope, ref: SchemaRef) -> TypeDefinition | None: ...
    def active_schema_origin(self, scope: Scope, ref: SchemaRef) -> SchemaOrigin | None: ...
    def active_schema(self, scope: Scope, ref: SchemaRef) -> TypeDefinition | None: ...
    def concept(self, scope: Scope, ref: ConceptRef) -> ConceptDefinition | None: ...
    def proposal(self, session: CommandSession, scope: Scope, id_: UUID) -> EvolutionRecord | None: ...
    def run(self, session: CommandSession, scope: Scope, id_: UUID) -> MigrationRun | None: ...
    def bootstrap(self, scope: Scope, snapshots: Snapshots, active: tuple[ConceptRef, ...]) -> bool: ...
    def stage(self, scope: Scope, snapshots: Snapshots) -> bool: ...
    def submit(self, session: CommandSession, proposal: EvolutionProposal, evidence: tuple[SourceRef, ...]) -> bool: ...
    def review(
        self, session: CommandSession, scope: Scope, id_: UUID, choice: Choice, hash_: str, explanation: str | None,
    ) -> EvolutionRecord: ...
    def plan_run(self, session: CommandSession, scope: Scope, proposal: UUID, run: UUID) -> bool: ...
