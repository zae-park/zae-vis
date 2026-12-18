"""Storage contract for attaching validation to an existing Proposal."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol
from uuid import UUID

from zaevis.domain.core import Actor, Scope
from zaevis.domain.evidence import SourceStatus
from zaevis.domain.knowledge import (
    AssetRevision,
    Proposal,
    ProposalRecord,
    ReviewChoice,
)
from zaevis.ports.validation import CanonicalMatch, CheckState, EvidenceSupport

if TYPE_CHECKING:
    from zaevis.ports.command import CommandSession


@dataclass(frozen=True, slots=True)
class LifecycleBinding:
    policy_version: int
    fingerprint: str
    batch_digest: str
    comparison_digest: str
    proposal_digest: str


class LifecycleConflict(ValueError):
    """Current inputs require a fresh preview or explicit user resolution."""


class LifecycleStore(Protocol):
    def review_sources(self, session: CommandSession, proposal: Proposal) -> tuple[SourceStatus, ...]: ...
    def binding(self, proposal_id: UUID) -> LifecycleBinding | None: ...
    def insert(self, proposal_id: UUID, binding: LifecycleBinding) -> None: ...
    def check(self, session: CommandSession, proposal: Proposal, binding: LifecycleBinding | None) -> None: ...
    def proposal_matches(self, session: CommandSession, record: ProposalRecord) -> tuple[CanonicalMatch, ...]: ...
    def pending_ids(self, scope: Scope, after: UUID | None, limit: int) -> tuple[UUID, ...]: ...


@dataclass(frozen=True, slots=True)
class SubmittedValidation:
    binding: CheckState
    schema: CheckState
    reference: CheckState
    integrity: CheckState
    support: EvidenceSupport


@dataclass(frozen=True, slots=True)
class ProposalView:
    record: ProposalRecord
    source_statuses: tuple[SourceStatus, ...]
    comparison: tuple[CanonicalMatch, ...]
    fingerprint: str | None
    policy_version: int | None
    actions: tuple[ReviewChoice, ...]
    submitted_validation: SubmittedValidation | None


@dataclass(frozen=True, slots=True)
class PendingPage:
    items: tuple[ProposalView, ...]
    next: UUID | None


class LifecycleReader(Protocol):
    def revision(self, actor: Actor, scope: Scope, asset_id: UUID, revision: int) -> AssetRevision | None: ...
    def proposal(self, actor: Actor, scope: Scope, proposal_id: UUID) -> ProposalView | None: ...
    def pending(self, actor: Actor, scope: Scope, *, after: UUID | None = None, limit: int = 25) -> PendingPage: ...
