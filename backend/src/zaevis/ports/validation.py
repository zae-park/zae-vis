"""Read-only policy results and snapshot contract for knowledge validation."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from zaevis.domain.core import Actor, Scope
from zaevis.domain.evidence import SourceRef, SourceStatus
from zaevis.domain.knowledge import AssetRevision, ValidityPeriod
from zaevis.ports.extraction import IssueCode


class CheckState(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    NOT_CHECKED = "not_checked"


class EvidenceSupport(StrEnum):
    MATCH = "match"
    MISMATCH = "mismatch"
    UNKNOWN = "unknown"
    INSUFFICIENT = "insufficient"
    NOT_CHECKED = "not_checked"


class Relation(StrEnum):
    NEW = "new"
    DUPLICATE = "duplicate"
    ADDITIONAL_EVIDENCE = "additional_evidence"
    CONFLICTING_VALUE = "conflicting_value"
    DIFFERENT_PERIOD = "different_period"
    DIFFERENT_SCOPE = "different_scope"
    DIFFERENT_CONDITIONS = "different_conditions"
    UNCERTAIN = "uncertain_identity_or_equivalence"


class Recommendation(StrEnum):
    CREATE = "create"
    ADD_EVIDENCE = "add_evidence"
    NO_CHANGE = "no_change"
    REVIEW_CONFLICT = "review_conflict"
    HOLD = "hold"
    BLOCK = "block"


class Reason(StrEnum):
    EXTRACTION_CONTRACT = "extraction_contract"
    SOURCE_BINDING = "source_binding"
    FINGERPRINT = "fingerprint"
    TYPE_SCHEMA = "type_schema"
    EXISTING_CHANGED = "existing_changed"
    TASK_SCOPE = "task_scope_has_no_local_knowledge"
    UNREVIEWED = "user_review_required"


@dataclass(frozen=True, slots=True)
class ExistingFact:
    current_revision: int
    revision: AssetRevision
    source_statuses: tuple[SourceStatus, ...]


class ValidationCatalog(Protocol):
    def facts(
        self, actor: Actor, scope: Scope, windows: tuple[ValidityPeriod, ...], *, source: SourceRef | None = None,
    ) -> tuple[tuple[ExistingFact, ...], ...]: ...


@dataclass(frozen=True, slots=True)
class CanonicalMatch:
    relation: Relation
    asset_id: UUID
    revision: int
    current_revision: int
    validity: ValidityPeriod
    source_statuses: tuple[SourceStatus, ...]


@dataclass(frozen=True, slots=True)
class BatchMatch:
    relation: Relation
    fingerprint: str


@dataclass(frozen=True, slots=True)
class CandidateValidation:
    fingerprint: str
    binding: CheckState = CheckState.NOT_CHECKED
    schema: CheckState = CheckState.NOT_CHECKED
    reference: CheckState = CheckState.NOT_CHECKED
    integrity: CheckState = CheckState.NOT_CHECKED
    source_status: SourceStatus | None = None
    support: EvidenceSupport = EvidenceSupport.NOT_CHECKED
    review: CheckState = CheckState.NOT_CHECKED
    reasons: tuple[Reason | IssueCode, ...] = ()
    canonical: tuple[CanonicalMatch, ...] = ()
    batch: tuple[BatchMatch, ...] = ()
    relation: Relation | None = None
    recommendation: Recommendation = Recommendation.BLOCK


@dataclass(frozen=True, slots=True)
class ValidationReport:
    scope: Scope
    policy_version: int
    candidates: tuple[CandidateValidation, ...] = ()
    reasons: tuple[Reason | IssueCode, ...] = ()
