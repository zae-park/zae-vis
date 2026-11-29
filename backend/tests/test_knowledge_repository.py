import sqlite3
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from jsonschema import ValidationError

from zaevis.domain.core import Action, Actor, ActorKind, Grant, Scope, new_id
from zaevis.domain.evidence import Event, SourceRef
from zaevis.domain.knowledge import (
    Candidate,
    EpistemicState,
    FactComparison,
    LifecycleState,
    Proposal,
    ProposalOperation,
    ProposalStatus,
    ReviewChoice,
    TypedContent,
    ValidityPeriod,
    compare_facts,
)
from zaevis.domain.registry import BUILTIN_TYPES, Registry
from zaevis.infrastructure.evidence import SQLiteEvidenceRepository
from zaevis.infrastructure.knowledge import SQLiteKnowledgeRepository
from zaevis.infrastructure.schema import JsonSchemaValidator
from zaevis.infrastructure.sqlite import MIGRATIONS, migrate, transaction
from zaevis.ports.knowledge import KnowledgeRepository

_NOW = datetime(2026, 11, 30, tzinfo=UTC)
_HASH = "a" * 64


@dataclass(frozen=True)
class Scenario:
    path: Path
    repo: KnowledgeRepository
    scope: Scope
    project: Scope
    author: Actor
    reviewer: Actor
    grants: tuple[Grant, ...]
    candidate: Candidate

    def submit(self, proposal: Proposal) -> None:
        self.repo.submit(proposal, self.author, self.grants, _NOW)

    def create(self, candidate: Candidate | None = None, scope: Scope | None = None) -> UUID:
        proposal = Proposal(new_id(), scope or self.scope, ProposalOperation.CREATE,
                            candidate or self.candidate)
        self.submit(proposal)
        record = self.repo.decide(proposal.id, ReviewChoice.APPROVE, self.reviewer, self.grants, _NOW)
        assert record.status == ProposalStatus.APPROVED and record.approved_asset_id is not None
        return record.approved_asset_id


@pytest.fixture
def scenario(tmp_path: Path) -> Scenario:
    path = tmp_path / "knowledge.db"
    assert migrate(path, MIGRATIONS[:3]) == 3
    scope = Scope(new_id())
    project = Scope(scope.workspace_id, new_id())
    outside = Scope(new_id())
    with transaction(path) as connection:
        connection.executemany("INSERT INTO workspace VALUES (?, ?, 1)", (
            (str(scope.workspace_id), "Synthetic workspace"),
            (str(outside.workspace_id), "Other workspace"),
        ))
        connection.execute("INSERT INTO project VALUES (?, ?, ?)", (
            str(scope.workspace_id), str(project.project_id), "Synthetic project",
        ))
        old_ledger = connection.execute(
            "SELECT version, checksum, applied_at FROM schema_migration ORDER BY version"
        ).fetchall()
    evidence = SQLiteEvidenceRepository(path)
    source = evidence.ingest_event(Event(
        new_id(), scope, "synthetic", "sample", "note", _NOW, _NOW, "sample", _HASH,
    ))
    assert migrate(path) == migrate(path) == 4
    with transaction(path) as connection:
        assert connection.execute(
            "SELECT version, checksum, applied_at FROM schema_migration WHERE version <= 3 ORDER BY version"
        ).fetchall() == old_ledger
    assert evidence.get_event(source.id, scope) == source
    author = Actor(new_id(), scope.workspace_id, ActorKind.AGENT)
    reviewer = Actor(new_id(), scope.workspace_id, ActorKind.USER)
    grants = (
        Grant(author.id, scope, Action.PROPOSE),
        Grant(author.id, scope, Action.READ),
        Grant(reviewer.id, scope, Action.APPROVE_KNOWLEDGE),
        Grant(reviewer.id, scope, Action.READ),
    )
    candidate = Candidate(
        TypedContent("semantic.fact", 1, '{"subject":"room","predicate":"status","value":"cold"}'),
        (SourceRef("line:1", _HASH, event_id=source.id),),
        EpistemicState.INFERRED, extraction_confidence=0.99,
    )
    repo = SQLiteKnowledgeRepository(path, Registry(JsonSchemaValidator(), BUILTIN_TYPES))
    return Scenario(path, repo, scope, project, author, reviewer, grants, candidate)


def test_review_and_revision_history(scenario: Scenario) -> None:
    s = scenario
    draft = Proposal(new_id(), s.scope, ProposalOperation.CREATE, s.candidate)
    s.submit(draft)
    pending = s.repo.get_proposal(draft.id, s.scope)
    assert pending is not None and pending.status == ProposalStatus.PENDING
    assert pending.approved_asset_id is None
    with pytest.raises(PermissionError):
        s.repo.decide(
            draft.id, ReviewChoice.APPROVE, s.author,
            (*s.grants, Grant(s.author.id, s.scope, Action.APPROVE_KNOWLEDGE)), _NOW,
        )
    with pytest.raises(ValueError, match="explicit evidence review"):
        replace(s.candidate, epistemic_state=EpistemicState.VERIFIED)
    approved = s.repo.decide(draft.id, ReviewChoice.APPROVE, s.reviewer, s.grants, _NOW)
    assert approved.status == ProposalStatus.APPROVED and approved.approved_asset_id is not None
    asset = approved.approved_asset_id
    first = s.repo.get_current(asset, s.scope, _NOW)
    assert first is not None and first.epistemic_state == EpistemicState.INFERRED
    assert first.author_id == s.author.id and first.review.actor_id == s.reviewer.id
    with pytest.raises(ValueError, match="no longer pending"):
        s.repo.decide(draft.id, ReviewChoice.APPROVE, s.reviewer, s.grants, _NOW)

    more_sources = (*s.candidate.sources, replace(s.candidate.sources[0], locator="line:2"))
    candidate = replace(s.candidate, content=replace(s.candidate.content, schema_version=2),
                        sources=more_sources)
    assert compare_facts(s.scope, s.candidate, s.scope, candidate) == FactComparison.ADDITIONAL_EVIDENCE
    update = Proposal(new_id(), s.scope, ProposalOperation.UPDATE, candidate, asset, 1)
    s.submit(update)
    s.repo.decide(
        update.id, ReviewChoice.APPROVE, s.reviewer, s.grants, _NOW,
        evidence_support_confirmed=True, explanation="Synthetic support reviewed",
    )
    second = s.repo.get_current(asset, s.scope, _NOW)
    assert second and second.revision == 2 and second.epistemic_state == EpistemicState.VERIFIED
    assert second.candidate.sources == more_sources
    assert s.repo.get_revision(asset, 1, s.scope) == first
    third = Proposal(new_id(), s.scope, ProposalOperation.UPDATE, candidate, asset, 2)
    s.submit(third)
    s.repo.decide(third.id, ReviewChoice.APPROVE, s.reviewer, s.grants, _NOW)
    current = s.repo.get_current(asset, s.scope, _NOW)
    assert current is not None and current.revision == 3 and current.candidate.content.schema_version == 2
    assert current.epistemic_state == EpistemicState.INFERRED


def test_conflict_period_scope_and_archive(scenario: Scenario) -> None:
    s = scenario
    validity = ValidityPeriod(_NOW, _NOW + timedelta(days=1))
    first_candidate = replace(s.candidate, validity=validity)
    asset = s.create(first_candidate)
    changed = replace(first_candidate, content=TypedContent(
        "semantic.fact", 2, '{"subject":"room","predicate":"status","value":true,"unit":"flag"}',
    ))
    conflict = Proposal(new_id(), s.scope, ProposalOperation.CREATE, changed)
    duplicate = replace(conflict, id=new_id(), candidate=first_candidate)
    for proposal, expected in ((conflict, "conflict"), (duplicate, "additional_evidence")):
        s.submit(proposal)
        result = s.repo.decide(proposal.id, ReviewChoice.APPROVE, s.reviewer, s.grants, _NOW)
        assert result.status == ProposalStatus.CONFLICT and result.approved_asset_id is None
        assert result.review and result.review.explanation == expected
    later = replace(changed, validity=ValidityPeriod(validity.valid_until))
    assert compare_facts(s.scope, first_candidate, s.scope, later) == FactComparison.DIFFERENT_PERIOD
    later_id = s.create(later)
    assert s.repo.get_current(later_id, s.scope, _NOW) is None
    assert s.repo.get_current(asset, s.scope, _NOW + timedelta(days=1)) is None
    assert compare_facts(s.scope, first_candidate, s.project, changed) == FactComparison.DIFFERENT_SCOPE
    assert s.repo.get_current(s.create(changed, s.project), s.scope, _NOW) is None

    before = s.repo.get_current(asset, s.scope, _NOW)
    archive = Proposal(new_id(), s.scope, ProposalOperation.ARCHIVE, target_id=asset, expected_revision=1)
    s.submit(archive)
    s.repo.decide(archive.id, ReviewChoice.APPROVE, s.reviewer, s.grants, _NOW)
    assert s.repo.get_current(asset, s.scope, _NOW) is None
    archived = s.repo.get_asset(asset, s.scope)
    assert archived is not None and archived.lifecycle == LifecycleState.ARCHIVED
    assert s.repo.get_revision(asset, 1, s.scope) == before


def test_schema_and_source_rejections(scenario: Scenario) -> None:
    s = scenario
    content = s.candidate.content
    for invalid in (replace(content, type_id="working.state"), replace(content, schema_version=99)):
        with pytest.raises(ValueError, match="unknown type or schema"):
            s.submit(Proposal(new_id(), s.scope, ProposalOperation.CREATE, replace(s.candidate, content=invalid)))
    invalid_payload = replace(content, payload_json='{"subject":"x","predicate":"y","value":2}')
    with pytest.raises(ValidationError):
        s.submit(Proposal(new_id(), s.scope, ProposalOperation.CREATE, replace(s.candidate, content=invalid_payload)))
    v2 = TypedContent("semantic.fact", 2, '{"subject":"x","predicate":"y","value":2,"unit":"m","qualifiers":{"sensor":2}}')
    assert s.create(replace(s.candidate, content=v2))
    bad = replace(s.candidate.sources[0], event_id=new_id())
    with pytest.raises(ValueError, match="source target does not exist"):
        s.submit(Proposal(new_id(), s.scope, ProposalOperation.CREATE, replace(s.candidate, sources=(bad,))))
    evidence = SQLiteEvidenceRepository(s.path)
    project_event = evidence.ingest_event(Event(
        new_id(), s.project, "synthetic", "project", "note", _NOW, _NOW, "sample", _HASH,
    ))
    scoped_ref = replace(s.candidate.sources[0], event_id=project_event.id)
    with pytest.raises(PermissionError, match="source target outside consumer scope"):
        s.submit(Proposal(new_id(), s.scope, ProposalOperation.CREATE,
                          replace(s.candidate, sources=(scoped_ref,))))
    proposal = Proposal(new_id(), s.project, ProposalOperation.CREATE, s.candidate)
    grants = (Grant(s.author.id, s.project, Action.PROPOSE), Grant(s.author.id, s.project, Action.READ))
    with pytest.raises(PermissionError):
        s.repo.submit(proposal, s.author, grants, _NOW)
    s.submit(proposal)
    with pytest.raises(PermissionError):
        s.repo.decide(proposal.id, ReviewChoice.APPROVE, s.reviewer, (
            Grant(s.reviewer.id, s.project, Action.APPROVE_KNOWLEDGE),
        ), _NOW)
    pending = s.repo.get_proposal(proposal.id, s.project)
    assert pending is not None and pending.status == ProposalStatus.PENDING


def test_stale_and_failed_atomic_approval(scenario: Scenario) -> None:
    s = scenario
    asset = s.create()
    update = Proposal(new_id(), s.scope, ProposalOperation.UPDATE, s.candidate, asset, 1)
    stale = replace(update, id=new_id())
    for proposal in (update, stale):
        s.submit(proposal)
    with transaction(s.path) as connection:
        connection.execute("""
            CREATE TRIGGER synthetic_pointer_failure BEFORE UPDATE ON knowledge_asset
            BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END
        """)
    with pytest.raises(sqlite3.IntegrityError, match="synthetic failure"):
        s.repo.decide(update.id, ReviewChoice.APPROVE, s.reviewer, s.grants, _NOW)
    pending = s.repo.get_proposal(update.id, s.scope)
    assert pending is not None and pending.status == ProposalStatus.PENDING
    assert s.repo.get_revision(asset, 2, s.scope) is None
    current = s.repo.get_current(asset, s.scope, _NOW)
    assert current is not None and current.revision == 1
    with transaction(s.path) as connection:
        connection.execute("DROP TRIGGER synthetic_pointer_failure")
    s.repo.decide(update.id, ReviewChoice.APPROVE, s.reviewer, s.grants, _NOW)
    result = s.repo.decide(stale.id, ReviewChoice.APPROVE, s.reviewer, s.grants, _NOW)
    assert result.status == ProposalStatus.CONFLICT
    with transaction(s.path) as connection:
        for sql in (
            "UPDATE knowledge_revision SET revision = 9",
            "UPDATE knowledge_source SET locator = 'modified'",
            "DELETE FROM knowledge_source",
            "UPDATE knowledge_proposal SET payload = '{}'",
            "INSERT OR REPLACE INTO knowledge_revision SELECT * FROM knowledge_revision",
            "UPDATE knowledge_asset SET lifecycle = 'archived'",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(sql)
    assert s.repo.get_revision(asset, 1, s.scope) == current


def test_withdraw_and_reject_leave_assets_untouched(scenario: Scenario) -> None:
    s = scenario
    proposal = Proposal(new_id(), s.scope, ProposalOperation.CREATE, s.candidate)
    s.submit(proposal)
    with pytest.raises(PermissionError):
        s.repo.decide(proposal.id, ReviewChoice.WITHDRAW, s.reviewer, (
            Grant(s.reviewer.id, s.scope, Action.PROPOSE),
        ), _NOW)
    assert s.repo.decide(proposal.id, ReviewChoice.WITHDRAW, s.author, s.grants, _NOW).status == ProposalStatus.WITHDRAWN
    rejected = replace(proposal, id=new_id())
    s.submit(rejected)
    assert s.repo.decide(rejected.id, ReviewChoice.REJECT, s.reviewer, s.grants, _NOW).status == ProposalStatus.REJECTED
    with transaction(s.path) as connection:
        assert connection.execute("SELECT count(*) FROM knowledge_asset").fetchone() == (0,)
