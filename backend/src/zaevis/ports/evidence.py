"""Scoped evidence storage for trusted application callers."""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from zaevis.domain.core import Actor, Grant, Scope
from zaevis.domain.evidence import (
    Artifact,
    ArtifactVersion,
    Event,
    SourceDecision,
    SourceDisposition,
    SourceRef,
    SourceStatus,
    SourceTarget,
)
from zaevis.ports.work import WorkAccess


class EventConflict(ValueError):
    """An existing external event identity has different content."""


class ProvenanceLimit(ValueError):
    """A stored version exceeds a caller-specified traversal bound."""


class EvidenceRepository(Protocol):
    def ingest_event(self, event: Event) -> Event:
        """Return the canonical event, including on a replay."""
        ...

    def event_identity_outside_scope(self, event_id: UUID, scope: Scope) -> bool: ...
    def get_event(self, event_id: UUID, consumer_scope: Scope) -> Event | None: ...
    def create_artifact(self, artifact: Artifact) -> None: ...
    def get_artifact(self, artifact_id: UUID, consumer_scope: Scope) -> Artifact | None: ...
    def append_version(self, version: ArtifactVersion, scope: Scope) -> None: ...

    def get_version(self, version_id: UUID, consumer_scope: Scope, *, provenance_limit: int | None = None) -> ArtifactVersion | None: ...
    def verify_current(self, scope: Scope, sources: tuple[SourceRef | SourceTarget, ...], access: WorkAccess) -> None: ...

    def validate_source(self, source: SourceRef | SourceTarget, consumer_scope: Scope) -> Scope:
        """Check target existence and scope only. Bytes and claims are reviewed separately."""
        ...


    def current_status(self, target: SourceTarget, scope: Scope) -> SourceStatus: ...
    def source_decision(self, target: SourceTarget, scope: Scope) -> SourceDecision | None: ...
    def change_source(
        self, scope: Scope, disposition: SourceDisposition, actor: Actor, grants: tuple[Grant, ...], now: datetime,
    ) -> SourceDecision: ...
