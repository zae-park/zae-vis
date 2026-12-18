"""Approval primitives only: approval never activates a registry definition."""
import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from zaevis.domain.concept import ConceptRef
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
    DRAFT = "draft"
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
class ImpactPreview:
    affected_count: int
    ambiguous_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.affected_count < len(self.ambiguous_refs):
            raise ValueError("invalid impact count")


@dataclass(frozen=True, slots=True)
class EvolutionProposal:
    id: UUID
    scope: Scope
    kind: ChangeKind
    expected_registry_revision: int
    plan: str
    evidence_refs: tuple[str, ...]
    status: ProposalStatus = ProposalStatus.PENDING
    old_definitions: tuple[ConceptRef, ...] = ()
    new_definitions: tuple[ConceptRef, ...] = ()
    confidence: float | None = None
    impact: ImpactPreview | None = None

    def __post_init__(self) -> None:
        require_revision(self.expected_registry_revision)
        if self.scope.project_id is not None:
            raise ValueError("concept evolution is workspace scoped")
        if self.confidence is not None and not 0 <= self.confidence <= 1:
            raise ValueError("invalid confidence")
        if not self.plan.strip() or not self.evidence_refs:
            raise ValueError("plan and evidence required")

    @property
    def plan_hash(self) -> str:
        payload = {
            "proposal": str(self.id),
            "workspace": str(self.scope.workspace_id),
            "kind": self.kind,
            "revision": self.expected_registry_revision,
            "plan": self.plan,
            "old": [(str(ref.id), ref.revision) for ref in self.old_definitions],
            "new": [(str(ref.id), ref.revision) for ref in self.new_definitions],
            "evidence": self.evidence_refs,
            "impact": (
                None if self.impact is None
                else (self.impact.affected_count, self.impact.ambiguous_refs)
            ),
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()

    def check_reviewable(self) -> None:
        old_ids = {ref.id for ref in self.old_definitions}
        new_ids = {ref.id for ref in self.new_definitions}
        if len(old_ids) != len(self.old_definitions) or len(new_ids) != len(self.new_definitions):
            raise ValueError("duplicate concept reference")
        if (
            self.kind in {ChangeKind.REDEFINE, ChangeKind.SPLIT, ChangeKind.MERGE}
            and (not old_ids or not new_ids or old_ids & new_ids)
        ):
            raise ValueError("incompatible changes require new concept IDs")
        if self.kind in {ChangeKind.SPLIT, ChangeKind.MERGE} and self.impact is None:
            raise ValueError("split or merge requires impact preview")
        if self.kind is ChangeKind.SPLIT and (len(old_ids) != 1 or len(new_ids) < 2):
            raise ValueError("split requires one source and multiple destinations")
        if self.kind is ChangeKind.MERGE and (len(old_ids) < 2 or len(new_ids) != 1):
            raise ValueError("merge requires multiple sources and one destination")
        if self.kind is ChangeKind.ADD and (old_ids or not new_ids):
            raise ValueError("add requires new concepts only")
        if self.kind is ChangeKind.RETIRE and (not old_ids or new_ids):
            raise ValueError("retire requires existing concepts only")
        if self.kind in {ChangeKind.SCHEMA, ChangeKind.RELATIONSHIP}:
            revisions = {ref.id: ref.revision + 1 for ref in self.old_definitions}
            if not revisions or revisions != {ref.id: ref.revision for ref in self.new_definitions}:
                raise ValueError("schema or relationship change requires next concept revisions")
        elif any(ref.revision != 1 for ref in self.new_definitions):
            raise ValueError("new concept IDs must start at revision one")


def submit(proposal: EvolutionProposal, actor: Actor, grants: tuple[Grant, ...],
           now: datetime) -> EvolutionProposal:
    authorize(actor, grants, Action.PROPOSE, proposal.scope, now)
    if proposal.status is not ProposalStatus.DRAFT:
        raise ValueError("proposal is not a draft")
    proposal.check_reviewable()
    return replace(proposal, status=ProposalStatus.PENDING)


@dataclass(frozen=True, slots=True)
class EvolutionDecision:
    proposal_id: UUID
    actor_id: UUID
    plan_hash: str
    choice: Choice
    decided_at: datetime
    explanation: str | None = None


def decide(proposal: EvolutionProposal, actor: Actor, grants: tuple[Grant, ...],
           choice: Choice, expected_plan_hash: str, registry_revision: int,
           now: datetime, *, current_revisions: Mapping[UUID, int] | None = None,
           explanation: str | None = None) -> tuple[EvolutionProposal, EvolutionDecision | None]:
    authorize(actor, grants, Action.APPROVE_EVOLUTION, proposal.scope, now)
    require_revision(registry_revision)
    if proposal.status != ProposalStatus.PENDING:
        raise ValueError("proposal is not pending")
    revisions: Mapping[UUID, int] = current_revisions if current_revisions is not None else {}
    if (registry_revision != proposal.expected_registry_revision
            or expected_plan_hash != proposal.plan_hash
            or any(revisions.get(ref.id) != ref.revision for ref in proposal.old_definitions)):
        return replace(proposal, status=ProposalStatus.STALE), None
    if choice == Choice.APPROVE:
        proposal.check_reviewable()
    status = {
        Choice.APPROVE: ProposalStatus.APPROVED,
        Choice.KEEP: ProposalStatus.REJECTED,
        Choice.DEFER: ProposalStatus.DEFERRED,
    }[choice]
    return replace(proposal, status=status), EvolutionDecision(
        proposal.id, actor.id, proposal.plan_hash, choice, now, explanation
    )
