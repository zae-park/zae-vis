"""Immutable workspace concept definitions and their typed references."""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from zaevis.domain.catalog import ReferenceKind
from zaevis.domain.core import Scope, require_revision
from zaevis.domain.registry import Registry


@dataclass(frozen=True, slots=True)
class ConceptRef:
    id: UUID
    revision: int

    def __post_init__(self) -> None:
        require_revision(self.revision)


@dataclass(frozen=True, slots=True)
class SchemaRef:
    type_id: str
    version: int

    def __post_init__(self) -> None:
        require_revision(self.version)


@dataclass(frozen=True, slots=True)
class ConceptRelation:
    relationship_id: str
    target: ConceptRef


class ConceptStatus(StrEnum):
    ACTIVE = "active"
    RETIRED = "retired"


@dataclass(frozen=True, slots=True)
class ConceptDefinition:
    ref: ConceptRef
    scope: Scope
    definition: str
    schemas: tuple[SchemaRef, ...]
    aliases: tuple[str, ...] = ()
    status: ConceptStatus = ConceptStatus.ACTIVE
    relations: tuple[ConceptRelation, ...] = ()

    def __post_init__(self) -> None:
        if self.scope.project_id is not None:
            raise ValueError("concepts are workspace scoped")
        if not self.definition.strip() or not self.schemas:
            raise ValueError("concept definition and schemas required")
        aliases = {alias.strip().casefold() for alias in self.aliases}
        if "" in aliases or len(aliases) != len(self.aliases):
            raise ValueError("empty or duplicate alias")

    def validate(self, registry: Registry, concepts: tuple["ConceptDefinition", ...]) -> None:
        for schema in self.schemas:
            registry.resolve(schema.type_id, schema.version)
        targets = {concept.ref: concept for concept in concepts}
        for link in self.relations:
            target = targets.get(link.target)
            if target is None or target.ref.id == self.ref.id:
                raise ValueError("missing or self-referential concept relationship")
            registry.validate_relationship(
                link.relationship_id, ReferenceKind.CONCEPT, self.scope,
                ReferenceKind.CONCEPT, target.scope,
            )
