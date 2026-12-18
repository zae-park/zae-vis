"""Declarative view, lifecycle and relationship catalogs."""

from dataclasses import dataclass
from enum import StrEnum


class View(StrEnum):
    SEMANTIC = "semantic"
    EPISODIC = "episodic"
    PROCEDURAL = "procedural"
    PROJECT = "project"
    KNOWLEDGE_BASE = "knowledge_base"
    WORKING = "working"


class ViewSource(StrEnum):
    ASSET = "asset"
    ARTIFACT = "artifact"
    TASK_STATE = "task_state"


@dataclass(frozen=True, slots=True)
class ViewDefinition:
    id: str
    label: str
    sources: tuple[ViewSource, ...]


@dataclass(frozen=True, slots=True)
class LifecyclePolicy:
    id: str
    review_required: bool = True
    retention_days: int | None = None

    def __post_init__(self) -> None:
        if not self.id.strip() or self.review_required is not True:
            raise ValueError("Phase 1 asset policies require review")
        if self.retention_days is not None and self.retention_days < 1:
            raise ValueError("retention must be positive")


class ReferenceKind(StrEnum):
    CONCEPT = "concept"
    ASSET = "asset"
    ARTIFACT_VERSION = "artifact_version"


@dataclass(frozen=True, slots=True)
class RelationshipDefinition:
    id: str
    description: str
    source: ReferenceKind
    target: ReferenceKind


BUILTIN_POLICIES = (LifecyclePolicy("review_required"),)

BUILTIN_VIEWS = (
    ViewDefinition(View.SEMANTIC, "Semantic", (ViewSource.ASSET,)),
    ViewDefinition(View.EPISODIC, "Episodic", (ViewSource.ASSET,)),
    ViewDefinition(View.PROCEDURAL, "Procedural", (ViewSource.ASSET,)),
    ViewDefinition(View.PROJECT, "Project", (ViewSource.ASSET,)),
    ViewDefinition(View.KNOWLEDGE_BASE, "Knowledge Base", (ViewSource.ARTIFACT, ViewSource.ASSET)),
    ViewDefinition(View.WORKING, "Working", (ViewSource.TASK_STATE,)),
)

BUILTIN_RELATIONSHIPS = (
    RelationshipDefinition("supersedes", "Replaces a prior concept", ReferenceKind.CONCEPT,
                           ReferenceKind.CONCEPT),
    RelationshipDefinition("split_from", "Originated by splitting a concept", ReferenceKind.CONCEPT,
                           ReferenceKind.CONCEPT),
    RelationshipDefinition("merged_from", "Includes a prior concept", ReferenceKind.CONCEPT,
                           ReferenceKind.CONCEPT),
    RelationshipDefinition("derived_from", "Uses an artifact version as evidence", ReferenceKind.ASSET,
                           ReferenceKind.ARTIFACT_VERSION),
)
