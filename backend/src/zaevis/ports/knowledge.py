"""Knowledge storage commands accept a trusted principal and grants from the application."""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from zaevis.domain.core import Actor, Grant, Scope
from zaevis.domain.knowledge import (
    AssetRevision,
    KnowledgeAsset,
    Proposal,
    ProposalRecord,
    ReviewChoice,
    ValidityPeriod,
)


class KnowledgeRepository(Protocol):
    def submit(
        self, proposal: Proposal, actor: Actor, grants: tuple[Grant, ...], now: datetime,
    ) -> ProposalRecord: ...

    def decide(
        self, proposal_id: UUID, choice: ReviewChoice, actor: Actor,
        grants: tuple[Grant, ...], now: datetime, *,
        evidence_support_confirmed: bool = False, explanation: str | None = None,
        expected_scope: Scope | None = None,
    ) -> ProposalRecord: ...

    def get_proposal(self, proposal_id: UUID, scope: Scope) -> ProposalRecord | None: ...
    def list_assets(self, scope: Scope, after: UUID | None, limit: int) -> tuple[KnowledgeAsset, ...]: ...
    def get_asset(self, asset_id: UUID, scope: Scope) -> KnowledgeAsset | None: ...
    def get_revision(self, asset_id: UUID, revision: int, scope: Scope) -> AssetRevision | None: ...
    def get_latest(self, asset_id: UUID, scope: Scope) -> AssetRevision | None: ...
    def get_current(self, asset_id: UUID, scope: Scope, at: datetime) -> AssetRevision | None: ...
    def fact_revisions(self, scope: Scope, validity: ValidityPeriod) -> tuple[tuple[int, AssetRevision], ...]: ...
