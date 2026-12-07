"""Versioned declarative registry; no external validation SDK in domain."""
import json
import re
from dataclasses import dataclass
from typing import Protocol

from zaevis.domain.catalog import (
    BUILTIN_POLICIES,
    BUILTIN_RELATIONSHIPS,
    BUILTIN_VIEWS,
    LifecyclePolicy,
    ReferenceKind,
    RelationshipDefinition,
    ViewDefinition,
    ViewSource,
)
from zaevis.domain.catalog import (
    View as TaxonomyView,
)
from zaevis.domain.core import Scope, require_revision

View = TaxonomyView


@dataclass(frozen=True, slots=True)
class TypeDefinition:
    type_id: str
    schema_version: int
    label: str
    facets: tuple[str, ...]
    schema_json: str
    lifecycle_policy: str = "review_required"
    scope: Scope | None = None

    def __post_init__(self) -> None:
        require_revision(self.schema_version)
        if not re.fullmatch(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+", self.type_id):
            raise ValueError("invalid type ID")
        if not self.label.strip() or not self.facets or View.WORKING in self.facets:
            raise ValueError("invalid asset facets")
        if self.scope is not None and self.scope.project_id is not None:
            raise ValueError("custom types are workspace scoped")


class SchemaValidator(Protocol):
    def check_schema(self, schema_json: str) -> None: ...
    def validate(self, schema_json: str, payload_json: str) -> None: ...


class Registry:
    """Code-managed catalog; custom activation belongs to a later service."""

    def __init__(
        self,
        validator: SchemaValidator,
        definitions: tuple[TypeDefinition, ...],
        *,
        views: tuple[ViewDefinition, ...] = BUILTIN_VIEWS,
        policies: tuple[LifecyclePolicy, ...] = BUILTIN_POLICIES,
        relationships: tuple[RelationshipDefinition, ...] = BUILTIN_RELATIONSHIPS,
        revision: int = 1,
    ) -> None:
        require_revision(revision)
        self._revision = revision
        self._views = {view.id: view for view in views}
        self._policies = {policy.id: policy for policy in policies}
        self._relationships = {relation.id: relation for relation in relationships}
        if len(self._views) != len(views) or len(self._policies) != len(policies):
            raise ValueError("duplicate view or policy")
        if len(self._relationships) != len(relationships):
            raise ValueError("duplicate relationship")
        for view in views:
            if not view.id.strip() or not view.label.strip() or not view.sources:
                raise ValueError("invalid view")
        for relation in relationships:
            if not relation.id.strip() or not relation.description.strip():
                raise ValueError("invalid relationship")
        self._validator = validator
        self._definitions: dict[tuple[str, int], TypeDefinition] = {}
        for definition in definitions:
            if definition.scope is not None:
                raise ValueError("custom activation not implemented")
            key = (definition.type_id, definition.schema_version)
            if key in self._definitions:
                raise ValueError("duplicate type version")
            self.check_definition(definition)
            self._definitions[key] = definition

    def check_definition(self, definition: TypeDefinition) -> None:
        self.resolve_policy(definition.lifecycle_policy)
        for facet in definition.facets:
            if ViewSource.ASSET not in self.resolve_view(facet).sources:
                raise ValueError("asset facet requires an asset view")
        self._validator.check_schema(definition.schema_json)

    @property
    def revision(self) -> int:
        return self._revision

    @property
    def views(self) -> tuple[ViewDefinition, ...]:
        return tuple(self._views.values())

    @property
    def definitions(self) -> tuple[TypeDefinition, ...]:
        return tuple(self._definitions.values())

    @property
    def policies(self) -> tuple[LifecyclePolicy, ...]:
        return tuple(self._policies.values())

    @property
    def relationships(self) -> tuple[RelationshipDefinition, ...]:
        return tuple(self._relationships.values())

    def resolve_view(self, view_id: str) -> ViewDefinition:
        return _lookup(self._views, view_id, "view")

    def resolve_policy(self, policy_id: str) -> LifecyclePolicy:
        return _lookup(self._policies, policy_id, "lifecycle policy")

    def resolve_relationship(self, relationship_id: str) -> RelationshipDefinition:
        return _lookup(self._relationships, relationship_id, "relationship")

    def validate_relationship(
        self, relationship_id: str, source_kind: ReferenceKind, source_scope: Scope,
        target_kind: ReferenceKind, target_scope: Scope,
    ) -> None:
        relation = self.resolve_relationship(relationship_id)
        if (source_kind, target_kind) != (relation.source, relation.target):
            raise ValueError("relationship endpoint type mismatch")
        if not target_scope.contains(source_scope):
            raise PermissionError("relationship target outside source scope")

    def resolve(self, type_id: str, version: int) -> TypeDefinition:
        require_revision(version)
        try:
            return self._definitions[(type_id, version)]
        except KeyError as error:
            raise ValueError("unknown type or schema version") from error

    def validate(self, type_id: str, version: int, payload_json: str) -> None:
        definition = self.resolve(type_id, version)
        self.validate_payload(definition, payload_json)

    def validate_payload(self, definition: TypeDefinition, payload_json: str) -> None:
        self._validator.validate(definition.schema_json, payload_json)


def _lookup[T](catalog: dict[str, T], key: str, label: str) -> T:
    try:
        return catalog[key]
    except KeyError as error:
        raise ValueError(f"unknown {label}") from error


def _definition(type_id: str, label: str, view: View,
                fields: dict[str, str]) -> TypeDefinition:
    schema = {
        "type": "object",
        "properties": {name: {"type": kind} for name, kind in fields.items()},
        "required": list(fields),
        "additionalProperties": False,
    }
    return TypeDefinition(type_id, 1, label, (view,), json.dumps(schema))


BUILTIN_TYPES = (
    _definition("semantic.fact", "Fact", View.SEMANTIC,
                {"subject": "string", "predicate": "string", "value": "string"}),
    _definition("episodic.experience", "Experience", View.EPISODIC,
                {"summary": "string", "occurred_from": "string", "outcome": "string"}),
    _definition("procedural.instruction", "Instruction", View.PROCEDURAL,
                {"instruction": "string", "applicability": "string", "priority": "integer"}),
    _definition("project.decision", "Decision", View.PROJECT,
                {"topic": "string", "decision": "string", "rationale": "string",
                 "decision_status": "string"}),
    _definition("reference.document", "Document", View.KNOWLEDGE_BASE,
                {"artifact_version_id": "string", "title": "string"}),
    TypeDefinition("semantic.fact", 2, "Fact", (View.SEMANTIC,), json.dumps({
        "type": "object",
        "properties": {
            "subject": {"type": "string"},
            "predicate": {"type": "string"},
            "value": {"type": ["string", "number", "boolean"]},
            "unit": {"type": "string", "minLength": 1},
            "qualifiers": {"type": "object"},
        },
        "required": ["subject", "predicate", "value"],
        "additionalProperties": False,
    })),
)
