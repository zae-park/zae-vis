"""Versioned declarative registry; no external validation SDK in domain."""
import json
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from zaevis.domain.core import Scope, require_revision


class View(StrEnum):
    SEMANTIC = "semantic"
    EPISODIC = "episodic"
    PROCEDURAL = "procedural"
    PROJECT = "project"
    KNOWLEDGE_BASE = "knowledge_base"
    WORKING = "working"


@dataclass(frozen=True, slots=True)
class TypeDefinition:
    type_id: str
    schema_version: int
    label: str
    facets: tuple[View, ...]
    schema_json: str
    lifecycle_policy: str = "review_required"
    scope: Scope | None = None

    def __post_init__(self) -> None:
        require_revision(self.schema_version)
        if not re.fullmatch(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+", self.type_id):
            raise ValueError("invalid type ID")
        if not self.label.strip() or not self.facets or View.WORKING in self.facets:
            raise ValueError("invalid asset facets")
        if self.lifecycle_policy != "review_required":
            raise ValueError("unsupported policy")
        if self.scope is not None and self.scope.project_id is not None:
            raise ValueError("custom types are workspace scoped")


class SchemaValidator(Protocol):
    def check_schema(self, schema_json: str) -> None: ...
    def validate(self, schema_json: str, payload_json: str) -> None: ...


class Registry:
    """Code-managed catalog; custom activation belongs to a later service."""

    def __init__(self, validator: SchemaValidator,
                 definitions: tuple[TypeDefinition, ...]) -> None:
        self._validator = validator
        self._definitions: dict[tuple[str, int], TypeDefinition] = {}
        for definition in definitions:
            if definition.scope is not None:
                raise ValueError("custom activation not implemented")
            key = (definition.type_id, definition.schema_version)
            if key in self._definitions:
                raise ValueError("duplicate type version")
            validator.check_schema(definition.schema_json)
            self._definitions[key] = definition

    def resolve(self, type_id: str, version: int) -> TypeDefinition:
        require_revision(version)
        try:
            return self._definitions[(type_id, version)]
        except KeyError as error:
            raise ValueError("unknown type or schema version") from error

    def validate(self, type_id: str, version: int, payload_json: str) -> None:
        definition = self.resolve(type_id, version)
        self._validator.validate(definition.schema_json, payload_json)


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
)
