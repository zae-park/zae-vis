"""Command identity and metadata-only outcomes."""

import hashlib
import json
import re
from dataclasses import asdict, dataclass, is_dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID

from zaevis.domain.core import Scope, require_revision
from zaevis.domain.knowledge import utc
from zaevis.domain.task_access import RecoveryOperation, TaskOperation


class CollectorOperation(StrEnum):
    APPLY = "collector.apply.v1"


class Operation(StrEnum):
    LEGACY_PLAN = "legacy.plan"
    PACKAGE_IMPORT = "package.import"
    LEGACY_IMPORT = "legacy.import"
    EVENT_INGEST = "event.ingest"
    SOURCE_DISPOSITION = "evidence.disposition"
    ARTIFACT_CREATE = "artifact.create"
    ARTIFACT_APPEND = "artifact.append"
    KNOWLEDGE_SUBMIT = "knowledge.submit"
    KNOWLEDGE_REVIEW = "knowledge.review"
    KNOWLEDGE_WITHDRAW = "knowledge.withdraw"
    EVOLUTION_BOOTSTRAP = "evolution.bootstrap"
    EVOLUTION_STAGE = "evolution.stage"
    EVOLUTION_SUBMIT = "evolution.submit"
    EVOLUTION_REVIEW = "evolution.review"
    ACTIVATION_PREPARE = "activation.prepare"
    ACTIVATION_APPROVE = "activation.approve"
    ACTIVATION_APPLY = "activation.apply"
    EVOLUTION_RUN = "evolution.run"
    PROJECT_CREATE = "project.create"
    PROJECT_UPDATE = "project.update"
    TASK_CREATE = "task.create"
    TASK_CHANGE = "task.change"
    CHECKPOINT_CREATE = "checkpoint.create"
    HANDOFF_OFFER = "handoff.offer"
    HANDOFF_ACCEPT = "handoff.accept"
    HANDOFF_CLOSE = "handoff.close"
    WORKSPACE_CREATE = "workspace.create"
    WORKSPACE_RENAME = "workspace.rename"


def _json_value(value: object) -> object:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return utc(value).isoformat()
    if isinstance(value, timedelta):
        return value // timedelta(microseconds=1)
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    raise TypeError(f"unsupported command value type: {type(value).__name__}")


def canonical_hash(request: object) -> str:
    encoded = json.dumps(request, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                         allow_nan=False, default=_json_value).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True, slots=True)
class CommandEnvelope:
    request_key: str
    scope: Scope
    operation: Operation | TaskOperation | RecoveryOperation | CollectorOperation
    request_hash: str

    def __post_init__(self) -> None:
        if re.fullmatch(r"[A-Za-z0-9._~-]{1,128}", self.request_key) is None:
            raise ValueError("request key must be an opaque ASCII identifier")
        if re.fullmatch(r"[0-9a-f]{64}", self.request_hash) is None:
            raise ValueError("invalid canonical request hash")


class IdempotencyConflict(ValueError):
    """An existing command identity was used with a different request."""


class Outcome(StrEnum):
    APPLIED = "applied"
    REPLAYED = "replayed"
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CONFLICT = "conflict"
    WITHDRAWN = "withdrawn"
    OFFERED = "offered"
    ACCEPTED = "accepted"
    DEFERRED = "deferred"
    EXPIRED = "expired"
    REVOKED = "revoked"


@dataclass(frozen=True, slots=True)
class CommandResult:
    target_id: UUID
    outcome: Outcome = Outcome.APPLIED
    before_revision: int | None = None
    after_revision: int | None = None
    result_ref: UUID | None = None
    aggregate_id: UUID | None = None

    def __post_init__(self) -> None:
        for revision in (self.before_revision, self.after_revision):
            if revision is not None:
                require_revision(revision)


@dataclass(frozen=True, slots=True)
class Receipt:
    id: UUID
    actor_id: UUID
    envelope: CommandEnvelope
    result: CommandResult
    processed_at: datetime

    @property
    def status(self) -> str:
        return "committed"


@dataclass(frozen=True, slots=True)
class OutboxEvent:
    id: UUID
    event_type: str
    schema_version: int
    scope: Scope
    aggregate_id: UUID
    aggregate_revision: int | None
    receipt_id: UUID
    occurred_at: datetime
    outcome: Outcome
    result_ref: UUID | None


@dataclass(frozen=True, slots=True)
class Delivery:
    event: OutboxEvent
    token: UUID
    attempt: int
    lease_until: datetime
