"""Knowledge proposals and immutable revisions, independent of storage."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import cast
from uuid import UUID

from zaevis.domain.core import Scope, require_revision
from zaevis.domain.evidence import SourceRef


def utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("knowledge timestamp requires timezone")
    return value.astimezone(UTC)


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON property")
    return result


@dataclass(frozen=True, slots=True)
class TypedContent:
    type_id: str
    schema_version: int
    payload_json: str

    def __post_init__(self) -> None:
        require_revision(self.schema_version)
        payload = json.loads(self.payload_json, object_pairs_hook=_unique_object)
        if not isinstance(payload, dict):
            raise TypeError("knowledge payload must be an object")
        object.__setattr__(self, "payload_json", json.dumps(payload, sort_keys=True, allow_nan=False))


@dataclass(frozen=True, slots=True)
class ValidityPeriod:
    valid_from: datetime | None = None
    valid_until: datetime | None = None

    def __post_init__(self) -> None:
        if self.valid_from is not None:
            object.__setattr__(self, "valid_from", utc(self.valid_from))
        if self.valid_until is not None:
            object.__setattr__(self, "valid_until", utc(self.valid_until))
        if self.valid_from and self.valid_until and self.valid_from >= self.valid_until:
            raise ValueError("invalid knowledge validity period")

    def contains(self, at: datetime) -> bool:
        at = utc(at)
        return (self.valid_from is None or self.valid_from <= at) and (
            self.valid_until is None or at < self.valid_until
        )

    def overlaps(self, other: ValidityPeriod) -> bool:
        return not (
            (self.valid_until and other.valid_from and self.valid_until <= other.valid_from)
            or (other.valid_until and self.valid_from and other.valid_until <= self.valid_from)
        )


class EpistemicState(StrEnum):
    ASSERTED = "asserted"
    INFERRED = "inferred"
    VERIFIED = "verified"
    DISPUTED = "disputed"


class LifecycleState(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class ProposalOperation(StrEnum):
    CREATE = "create"
    UPDATE = "update"
    ARCHIVE = "archive"


class ProposalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CONFLICT = "conflict"
    WITHDRAWN = "withdrawn"


class ReviewChoice(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"
    WITHDRAW = "withdraw"


@dataclass(frozen=True, slots=True)
class ReviewMetadata:
    actor_id: UUID
    reviewed_at: datetime
    evidence_support_confirmed: bool = False
    explanation: str | None = None


@dataclass(frozen=True, slots=True)
class Candidate:
    content: TypedContent
    sources: tuple[SourceRef, ...]
    epistemic_state: EpistemicState = EpistemicState.ASSERTED
    validity: ValidityPeriod = ValidityPeriod()
    source_reliability: str | None = None
    extraction_confidence: float | None = None

    def __post_init__(self) -> None:
        if not self.sources:
            raise ValueError("knowledge candidate requires sources")
        if self.epistemic_state == EpistemicState.VERIFIED:
            raise ValueError("verified state requires explicit evidence review")
        if self.extraction_confidence is not None and not 0 <= self.extraction_confidence <= 1:
            raise ValueError("invalid extraction confidence")


@dataclass(frozen=True, slots=True)
class KnowledgeAsset:
    id: UUID
    scope: Scope
    type_id: str
    current_revision: int
    lifecycle: LifecycleState


@dataclass(frozen=True, slots=True)
class AssetRevision:
    asset_id: UUID
    revision: int
    candidate: Candidate
    author_id: UUID
    review: ReviewMetadata

    @property
    def epistemic_state(self) -> EpistemicState:
        if self.review.evidence_support_confirmed:
            return EpistemicState.VERIFIED
        return self.candidate.epistemic_state


class EvidenceChange(StrEnum):
    PRESERVE = "preserve"
    CORRECT = "correct"
    WITHDRAW = "withdraw"


@dataclass(frozen=True, slots=True)
class Proposal:
    id: UUID
    scope: Scope
    operation: ProposalOperation
    candidate: Candidate | None = None
    target_id: UUID | None = None
    expected_revision: int | None = None
    reason: str | None = None
    evidence_change: EvidenceChange = EvidenceChange.PRESERVE

    def __post_init__(self) -> None:
        if self.evidence_change != EvidenceChange.PRESERVE and (
            self.operation != ProposalOperation.UPDATE or not (self.reason and self.reason.strip())
        ):
            raise ValueError("evidence correction or withdrawal requires an update reason")
        if self.operation == ProposalOperation.CREATE:
            if self.target_id is not None or self.expected_revision is not None:
                raise ValueError("create must not reference an existing asset")
        else:
            if self.target_id is None or self.expected_revision is None:
                raise ValueError("update and archive require target and expected revision")
            require_revision(self.expected_revision)
        if (self.operation == ProposalOperation.ARCHIVE) != (self.candidate is None):
            raise ValueError("only archive omits candidate content")


@dataclass(frozen=True, slots=True)
class ProposalRecord:
    proposal: Proposal
    author_id: UUID
    status: ProposalStatus = ProposalStatus.PENDING
    review: ReviewMetadata | None = None
    approved_asset_id: UUID | None = None
    conflict: ConflictMetadata | None = None


class FactComparison(StrEnum):
    DIFFERENT_SCOPE = "different_scope"
    DIFFERENT_FACT = "different_fact"
    DIFFERENT_PERIOD = "different_period"
    ADDITIONAL_EVIDENCE = "additional_evidence"
    CONFLICT = "conflict"


def compare_facts(
    left_scope: Scope, left: Candidate, right_scope: Scope, right: Candidate,
) -> FactComparison:
    """Compare explicit semantic keys. No inference, fuzzy matching or unit conversion."""
    if left_scope != right_scope:
        return FactComparison.DIFFERENT_SCOPE
    if left.content.type_id != "semantic.fact" or right.content.type_id != "semantic.fact":
        return FactComparison.DIFFERENT_FACT
    a = cast(dict[str, object], json.loads(left.content.payload_json))
    b = cast(dict[str, object], json.loads(right.content.payload_json))
    if fact_identity(left.content) != fact_identity(right.content):
        return FactComparison.DIFFERENT_FACT
    if not left.validity.overlaps(right.validity):
        return FactComparison.DIFFERENT_PERIOD
    left_value, right_value = a["value"], b["value"]
    if (a.get("unit") == b.get("unit") and left_value == right_value
            and isinstance(left_value, bool) == isinstance(right_value, bool)):
        return FactComparison.ADDITIONAL_EVIDENCE
    return FactComparison.CONFLICT


@dataclass(frozen=True, slots=True)
class ConflictMetadata:
    kind: str
    asset_id: UUID
    revision: int
    proposal_id: UUID
    existing_validity: ValidityPeriod
    proposed_validity: ValidityPeriod | None


def fact_identity(content: TypedContent) -> tuple[str, str, str]:
    data = cast(dict[str, object], json.loads(content.payload_json))
    return str(data["subject"]), str(data["predicate"]), json.dumps(
        data.get("qualifiers", {}), sort_keys=True,
    )
