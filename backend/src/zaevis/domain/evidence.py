"""Immutable inputs and references used by knowledge revisions."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID

from zaevis.domain.core import Scope


def require_digest(value: str) -> None:
    if re.fullmatch("[0-9a-f]{64}", value) is None:
        raise ValueError("expected lowercase SHA-256 digest")


@dataclass(frozen=True, slots=True)
class Event:
    id: UUID
    scope: Scope
    source_instance: str
    external_id: str
    event_kind: str
    occurred_at: datetime
    recorded_at: datetime
    payload_ref: str
    payload_hash: str
    redaction: str | None = None

    def __post_init__(self) -> None:
        for value in (self.source_instance, self.external_id, self.event_kind, self.payload_ref):
            if not value.strip():
                raise ValueError("event source, kind and payload reference are required")
        require_digest(self.payload_hash)
        for field, value in (("occurred_at", self.occurred_at), ("recorded_at", self.recorded_at)):
            if value.utcoffset() is None:
                raise ValueError("event timestamp requires timezone")
            object.__setattr__(self, field, value.astimezone(UTC))


@dataclass(frozen=True, slots=True)
class SourceRef:
    locator: str
    observed_hash: str
    event_id: UUID | None = None
    artifact_version_id: UUID | None = None

    def __post_init__(self) -> None:
        if (self.event_id is None) == (self.artifact_version_id is None):
            raise ValueError("source reference requires exactly one target")
        if not self.locator.strip():
            raise ValueError("source reference requires a locator")
        require_digest(self.observed_hash)


@dataclass(frozen=True, slots=True)
class Artifact:
    id: UUID
    scope: Scope


@dataclass(frozen=True, slots=True)
class ArtifactVersion:
    id: UUID
    artifact_id: UUID
    digest: str
    media_type: str
    storage_ref: str
    provenance: tuple[SourceRef, ...] = ()

    def __post_init__(self) -> None:
        require_digest(self.digest)
        if not self.media_type.strip() or not self.storage_ref.strip():
            raise ValueError("artifact version requires media type and storage reference")


@dataclass(frozen=True, slots=True)
class SourceTarget:
    event_id: UUID | None = None
    artifact_version_id: UUID | None = None

    def __post_init__(self) -> None:
        if (self.event_id is None) == (self.artifact_version_id is None):
            raise ValueError("source target requires exactly one identity")

    @property
    def id(self) -> UUID:
        if self.event_id is not None:
            return self.event_id
        assert self.artifact_version_id is not None
        return self.artifact_version_id

    @classmethod
    def from_ref(cls, source: SourceRef) -> "SourceTarget":
        return cls(source.event_id, source.artifact_version_id)


class SourceStatus(StrEnum):
    ACTIVE = "active"
    RETRACTED = "retracted"
    CORRECTED = "corrected"
    DEPENDS_ON_INACTIVE = "depends_on_inactive"


@dataclass(frozen=True, slots=True)
class SourceDisposition:
    target: SourceTarget
    replacement: SourceTarget | None = None

    def __post_init__(self) -> None:
        if self.target == self.replacement:
            raise ValueError("source cannot replace itself")


@dataclass(frozen=True, slots=True)
class SourceDecision:
    id: UUID
    disposition: SourceDisposition
    actor_id: UUID
    recorded_at: datetime


class SourceInactive(ValueError):
    """An accessible source is ineligible for new evidence use."""
