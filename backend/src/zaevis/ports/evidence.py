"""Scoped evidence storage for trusted application callers."""

from typing import Protocol
from uuid import UUID

from zaevis.domain.core import Scope
from zaevis.domain.evidence import Artifact, ArtifactVersion, Event, SourceRef


class EventConflict(ValueError):
    """An existing external event identity has different content."""


class EvidenceRepository(Protocol):
    def ingest_event(self, event: Event) -> Event:
        """Return the canonical event, including on a replay."""
        ...

    def event_identity_outside_scope(self, event_id: UUID, scope: Scope) -> bool: ...
    def get_event(self, event_id: UUID, consumer_scope: Scope) -> Event | None: ...
    def create_artifact(self, artifact: Artifact) -> None: ...
    def get_artifact(self, artifact_id: UUID, consumer_scope: Scope) -> Artifact | None: ...
    def append_version(self, version: ArtifactVersion, scope: Scope) -> None: ...

    def get_version(self, version_id: UUID, consumer_scope: Scope) -> ArtifactVersion | None: ...
    def validate_source(self, source: SourceRef, consumer_scope: Scope) -> Scope:
        """Check target existence and scope only. Bytes and claims are reviewed separately."""
        ...
