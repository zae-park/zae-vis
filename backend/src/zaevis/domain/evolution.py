"""Approval primitives only: approval never activates a registry definition."""
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
import hashlib
from uuid import UUID

from zaevis.domain.core import Action, Actor, Grant, Scope, authorize, require_revision


class ChangeKind(StrEnum):
    ADD = "add"
    REDEFINE = "redefine"
    SPLIT = "split"
    MERGE = "merge"
    RETIRE = "retire"
    RELATIONSHIP = "relationship"
    SCHEMA = "schema"


class ProposalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    DEFERRED = "deferred"
    STALE = "stale"


class Choice(StrEnum):
    APPROVE = "approve"
    KEEP = "keep"
    DEFER = "defer"


@dataclass(frozen=True, slots=True)
class EvolutionProposal:
    id: UUID
    scope: Scope
    kind: ChangeKind
    expected_registry_revision: int
    plan: str
    evidence_refs: tuple[str, ...]
    status: ProposalStatus = ProposalStatus.PENDING

    def __post_init__(self) -> None:
        require_revision(self.expected_registry_revision)
        if not self.plan.strip() or not self.evidence_refs:
            raise ValueError("plan and evidence required")

    @property
    def plan_hash(self) -> str:
        return hashlib.sha256(self.plan.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class EvolutionDecision:
    proposal_id: UUID
    actor_id: UUID
    plan_hash: str
    choice: Choice
    decided_at: datetime


def decide(proposal: EvolutionProposal, actor: Actor, grants: tuple[Grant, ...],
           choice: Choice, expected_plan_hash: str, registry_revision: int,
           now: datetime) -> tuple[EvolutionProposal, EvolutionDecision | None]:
    authorize(actor, grants, Action.APPROVE_EVOLUTION, proposal.scope, now)
    require_revision(registry_revision)
    if proposal.status != ProposalStatus.PENDING:
        raise ValueError("proposal is not pending")
    if (registry_revision != proposal.expected_registry_revision
            or expected_plan_hash != proposal.plan_hash):
        return replace(proposal, status=ProposalStatus.STALE), None
    status = {
        Choice.APPROVE: ProposalStatus.APPROVED,
        Choice.KEEP: ProposalStatus.REJECTED,
        Choice.DEFER: ProposalStatus.DEFERRED,
    }[choice]
    return replace(proposal, status=status), EvolutionDecision(
        proposal.id, actor.id, proposal.plan_hash, choice, now
    )
