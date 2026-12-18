"""Provider-neutral, read-only extraction contracts."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from zaevis.domain.core import Actor, Scope, require_revision
from zaevis.domain.evidence import SourceRef, SourceStatus
from zaevis.domain.knowledge import Candidate


@dataclass(frozen=True, order=True, slots=True)
class KnowledgeSchema:
    type_id: str
    version: int

    def __post_init__(self) -> None:
        require_revision(self.version)
        if not self.type_id.strip():
            raise ValueError("extraction type ID required")


@dataclass(frozen=True, slots=True)
class ExtractionRequest:
    id: UUID
    scope: Scope
    source: SourceRef
    allowed: tuple[KnowledgeSchema, ...]
    contract_version: int = 1
    max_bytes: int = 256 * 1024
    max_candidates: int = 32

    def __post_init__(self) -> None:
        require_revision(self.contract_version)
        if not 1 <= len(self.allowed) <= 32 or len(set(self.allowed)) != len(self.allowed):
            raise ValueError("supply 1–32 distinct extraction schemas")
        if type(self.max_bytes) is not int or not 1 <= self.max_bytes <= 1024 * 1024:
            raise ValueError("invalid extraction byte limit")
        if type(self.max_candidates) is not int or not 1 <= self.max_candidates <= 100:
            raise ValueError("invalid extraction candidate limit")
        object.__setattr__(self, "allowed", tuple(sorted(self.allowed)))


@dataclass(frozen=True, slots=True)
class ExtractionInput:
    request: ExtractionRequest
    content: bytes  # Only the authorized, digest-checked selection.


class IssueCode(StrEnum):
    UNSUPPORTED_CONTRACT = "unsupported_contract"
    UNSUPPORTED_SCHEMA = "unsupported_schema"
    NO_EVIDENCE = "no_evidence"
    AMBIGUOUS = "ambiguous"
    SOURCE_UNAVAILABLE = "source_unavailable"
    SOURCE_INACTIVE = "source_inactive"
    UNMANAGED_SOURCE = "unmanaged_source"
    PROTECTED_SOURCE = "protected_source"
    INVALID_LOCATOR = "invalid_locator"
    INTEGRITY_MISMATCH = "integrity_mismatch"
    LIMIT_EXCEEDED = "limit_exceeded"
    CANCELLED = "cancelled"
    ADAPTER_FAILURE = "adapter_failure"
    INVALID_OUTPUT = "invalid_output"


@dataclass(frozen=True, slots=True)
class ExtractionIssue:
    code: IssueCode
    schema: KnowledgeSchema | None = None


class Uncertainty(StrEnum):
    UNREVIEWED_ASSERTION = "unreviewed_assertion"
    INFERRED = "inferred"


@dataclass(frozen=True, slots=True)
class ExtractedCandidate:
    candidate: Candidate
    uncertainty: Uncertainty


@dataclass(frozen=True, slots=True)
class AdapterResult:
    candidates: tuple[ExtractedCandidate, ...] = ()
    issues: tuple[ExtractionIssue, ...] = ()


@dataclass(frozen=True, slots=True)
class ExtractionMethod:
    name: str
    version: int


@dataclass(frozen=True, slots=True)
class FingerprintedCandidate:
    value: ExtractedCandidate
    fingerprint: str


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    request_id: UUID
    contract_version: int
    method: ExtractionMethod
    candidates: tuple[FingerprintedCandidate, ...] = ()
    issues: tuple[ExtractionIssue, ...] = ()


class ExtractionStopped(Exception):
    """Cancellation checkpoint observed."""


class ExtractionSourceError(Exception):
    def __init__(self, code: IssueCode, status: SourceStatus | None = None) -> None:
        self.code = code
        self.status = status


type CheckCancellation = Callable[[], None]


class ExtractionPort(Protocol):
    @property
    def method(self) -> ExtractionMethod: ...

    def extract(self, input_: ExtractionInput, check_cancelled: CheckCancellation) -> AdapterResult: ...


class ExtractionSource(Protocol):
    def load(self, actor: Actor, request: ExtractionRequest) -> bytes: ...
    def recheck(self, actor: Actor, request: ExtractionRequest) -> None: ...
