"""SQLite knowledge commands and point-in-time reads."""

import json
import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import cast
from uuid import UUID

from zaevis.domain.core import (
    Action,
    Actor,
    Grant,
    Scope,
    authorize,
    new_id,
    require_revision,
)
from zaevis.domain.evidence import SourceRef
from zaevis.domain.knowledge import (
    AssetRevision,
    Candidate,
    EpistemicState,
    FactComparison,
    KnowledgeAsset,
    LifecycleState,
    Proposal,
    ProposalOperation,
    ProposalRecord,
    ProposalStatus,
    ReviewChoice,
    ReviewMetadata,
    TypedContent,
    ValidityPeriod,
    compare_facts,
    utc,
)
from zaevis.domain.registry import Registry
from zaevis.infrastructure.evidence import (
    check_scope_parent,
    optional_uuid,
    resolve_source_scope,
    scope_values,
    stored_scope,
)
from zaevis.infrastructure.sqlite import transaction

type _ProposalRow = tuple[
    str, str | None, str, str | None, int | None, str, str | None,
    str | None, int | None, str | None, str | None, str | None, str | None,
    str | None, float | None,
]
type _DecisionRow = tuple[str, str, str, int, str | None, str | None]


def _date(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _asset(connection: sqlite3.Connection, asset_id: UUID) -> KnowledgeAsset | None:
    row = cast(tuple[str, str | None, str, int, str] | None, connection.execute("""
        SELECT workspace_id, project_id, type_id, current_revision, lifecycle
        FROM knowledge_asset WHERE id = ?
    """, (str(asset_id),)).fetchone())
    if row is None:
        return None
    workspace, project, type_id, revision, lifecycle = row
    return KnowledgeAsset(asset_id, stored_scope(workspace, project), type_id, revision,
                          LifecycleState(lifecycle))


def _proposal(connection: sqlite3.Connection, proposal_id: UUID) -> ProposalRecord | None:
    row = cast(_ProposalRow | None, connection.execute("""
        SELECT workspace_id, project_id, operation, target_id, expected_revision, author_id, reason,
               type_id, schema_version, payload, epistemic_state, valid_from, valid_until,
               source_reliability, extraction_confidence
        FROM knowledge_proposal WHERE id = ?
    """, (str(proposal_id),)).fetchone())
    if row is None:
        return None
    (workspace, project, operation, target, expected, author, reason, type_id, schema_version,
     payload, epistemic, valid_from, valid_until, reliability, confidence) = row
    candidate = None
    if type_id is not None and schema_version is not None and payload is not None and epistemic is not None:
        sources = cast(list[tuple[str, str, str | None, str | None]], connection.execute("""
            SELECT locator, observed_hash, event_id, artifact_version_id
            FROM knowledge_source WHERE proposal_id = ? ORDER BY position
        """, (str(proposal_id),)).fetchall())
        candidate = Candidate(
            TypedContent(type_id, schema_version, payload),
            tuple(SourceRef(locator, digest, optional_uuid(event), optional_uuid(version))
                  for locator, digest, event, version in sources),
            EpistemicState(epistemic), ValidityPeriod(_date(valid_from), _date(valid_until)),
            reliability, confidence,
        )
    proposal = Proposal(proposal_id, stored_scope(workspace, project), ProposalOperation(operation),
                        candidate, optional_uuid(target), expected, reason)
    decision = cast(_DecisionRow | None, connection.execute("""
        SELECT status, actor_id, reviewed_at, support_confirmed, explanation, approved_asset_id
        FROM knowledge_decision WHERE proposal_id = ?
    """, (str(proposal_id),)).fetchone())
    if decision is None:
        return ProposalRecord(proposal, UUID(author))
    status, actor, reviewed_at, support, explanation, approved_asset = decision
    review = ReviewMetadata(UUID(actor), datetime.fromisoformat(reviewed_at), bool(support), explanation)
    return ProposalRecord(proposal, UUID(author), ProposalStatus(status), review, optional_uuid(approved_asset))


def _revision(connection: sqlite3.Connection, asset_id: UUID, revision: int) -> AssetRevision | None:
    row = cast(tuple[str] | None, connection.execute("""
        SELECT proposal_id FROM knowledge_revision WHERE asset_id = ? AND revision = ?
    """, (str(asset_id), revision)).fetchone())
    if row is None:
        return None
    record = _proposal(connection, UUID(row[0]))
    if record is None or record.proposal.candidate is None or record.review is None:
        raise ValueError("invalid persisted knowledge revision")
    return AssetRevision(asset_id, revision, record.proposal.candidate, record.author_id, record.review)


def _decision(
    connection: sqlite3.Connection, record: ProposalRecord, status: ProposalStatus,
    review: ReviewMetadata, asset_id: UUID | None = None,
) -> ProposalRecord:
    connection.execute("""
        INSERT INTO knowledge_decision (
            proposal_id, status, actor_id, reviewed_at, support_confirmed, explanation, approved_asset_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        str(record.proposal.id), status, str(review.actor_id), review.reviewed_at.isoformat(),
        review.evidence_support_confirmed, review.explanation, str(asset_id) if asset_id else None,
    ))
    return ProposalRecord(record.proposal, record.author_id, status, review, asset_id)


def _semantic_collision(
    connection: sqlite3.Connection, proposal: Proposal, candidate: Candidate,
) -> FactComparison | None:
    if candidate.content.type_id != "semantic.fact":
        return None
    workspace, project = scope_values(proposal.scope)
    rows = cast(list[tuple[str, int]], connection.execute("""
        SELECT id, current_revision FROM knowledge_asset
        WHERE workspace_id = ? AND project_id IS ? AND type_id = 'semantic.fact'
          AND lifecycle = 'active' AND id IS NOT ?
    """, (workspace, project, str(proposal.target_id) if proposal.target_id else None)).fetchall())
    duplicate = None
    for id_, revision in rows:
        other = _revision(connection, UUID(id_), revision)
        if other is None:
            raise ValueError("missing persisted knowledge revision")
        comparison = compare_facts(proposal.scope, candidate, proposal.scope, other.candidate)
        if comparison == FactComparison.CONFLICT:
            return comparison
        if comparison == FactComparison.ADDITIONAL_EVIDENCE:
            duplicate = comparison
    return duplicate


class SQLiteKnowledgeRepository:
    def __init__(self, path: Path, registry: Registry) -> None:
        self._path = path.resolve()
        self._registry = registry

    @contextmanager
    def _reader(self, scope: Scope) -> Generator[sqlite3.Connection]:
        with closing(sqlite3.connect(f"{self._path.as_uri()}?mode=ro", uri=True)) as connection:
            connection.execute("BEGIN")
            check_scope_parent(connection, scope)
            yield connection

    def _validate_candidate(
        self, connection: sqlite3.Connection, candidate: Candidate, scope: Scope,
        actor: Actor, grants: tuple[Grant, ...], now: datetime,
    ) -> None:
        content = candidate.content
        self._registry.validate(content.type_id, content.schema_version, content.payload_json)
        for source in candidate.sources:
            source_scope = resolve_source_scope(connection, source, scope)
            authorize(actor, grants, Action.READ, source_scope, now)
        if content.type_id == "reference.document":
            payload = cast(dict[str, str], json.loads(content.payload_json))
            version = UUID(payload["artifact_version_id"])
            if not any(source.artifact_version_id == version for source in candidate.sources):
                raise ValueError("document artifact version requires a matching source")

    def submit(
        self, proposal: Proposal, actor: Actor, grants: tuple[Grant, ...], now: datetime,
    ) -> ProposalRecord:
        authorize(actor, grants, Action.PROPOSE, proposal.scope, now)
        workspace, project = scope_values(proposal.scope)
        candidate = proposal.candidate
        with transaction(self._path) as connection:
            check_scope_parent(connection, proposal.scope)
            if proposal.target_id is not None:
                target = _asset(connection, proposal.target_id)
                if target is None or target.scope != proposal.scope:
                    raise ValueError("asset target unavailable in proposal scope")
                if candidate is not None and candidate.content.type_id != target.type_id:
                    raise ValueError("asset type cannot change")
            if candidate is not None:
                self._validate_candidate(connection, candidate, proposal.scope, actor, grants, now)
                connection.executemany("INSERT INTO knowledge_source VALUES (?, ?, ?, ?, ?, ?)", (
                    (str(proposal.id), position, source.locator, source.observed_hash,
                     str(source.event_id) if source.event_id else None,
                     str(source.artifact_version_id) if source.artifact_version_id else None)
                    for position, source in enumerate(candidate.sources)
                ))
            connection.execute("""
                INSERT INTO knowledge_proposal (
                    id, workspace_id, project_id, operation, target_id, expected_revision, author_id,
                    reason, type_id, schema_version, payload, epistemic_state, valid_from, valid_until,
                    source_reliability, extraction_confidence
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                str(proposal.id), workspace, project, proposal.operation,
                str(proposal.target_id) if proposal.target_id else None,
                proposal.expected_revision, str(actor.id), proposal.reason,
                candidate.content.type_id if candidate else None,
                candidate.content.schema_version if candidate else None,
                candidate.content.payload_json if candidate else None,
                candidate.epistemic_state if candidate else None,
                _iso(candidate.validity.valid_from) if candidate else None,
                _iso(candidate.validity.valid_until) if candidate else None,
                candidate.source_reliability if candidate else None,
                candidate.extraction_confidence if candidate else None,
            ))
        return ProposalRecord(proposal, actor.id)

    def decide(
        self, proposal_id: UUID, choice: ReviewChoice, actor: Actor,
        grants: tuple[Grant, ...], now: datetime, *,
        evidence_support_confirmed: bool = False, explanation: str | None = None,
    ) -> ProposalRecord:
        choice = ReviewChoice(choice)
        now = utc(now)
        review = ReviewMetadata(actor.id, now, evidence_support_confirmed, explanation)
        with transaction(self._path) as connection:
            record = _proposal(connection, proposal_id)
            if record is None:
                raise ValueError("unknown proposal")
            proposal = record.proposal
            action = Action.PROPOSE if choice == ReviewChoice.WITHDRAW else Action.APPROVE_KNOWLEDGE
            authorize(actor, grants, action, proposal.scope, now)
            if record.status != ProposalStatus.PENDING:
                raise ValueError("proposal is no longer pending")
            if evidence_support_confirmed and (choice != ReviewChoice.APPROVE or proposal.candidate is None):
                raise ValueError("evidence confirmation requires approval of candidate content")
            if choice == ReviewChoice.WITHDRAW:
                if actor.id != record.author_id:
                    raise PermissionError("only the proposal author can withdraw it")
                return _decision(connection, record, ProposalStatus.WITHDRAWN, review)
            if choice == ReviewChoice.REJECT:
                return _decision(connection, record, ProposalStatus.REJECTED, review)
            return self._approve(connection, record, actor, grants, review)

    def _approve(
        self, connection: sqlite3.Connection, record: ProposalRecord,
        actor: Actor, grants: tuple[Grant, ...], review: ReviewMetadata,
    ) -> ProposalRecord:
        proposal = record.proposal
        candidate = proposal.candidate
        target = _asset(connection, proposal.target_id) if proposal.target_id else None
        if proposal.target_id is not None and (
            target is None or target.scope != proposal.scope
            or target.lifecycle != LifecycleState.ACTIVE
            or target.current_revision != proposal.expected_revision
        ):
            return _decision(connection, record, ProposalStatus.CONFLICT,
                             ReviewMetadata(actor.id, review.reviewed_at, explanation="stale asset revision"))
        if candidate is not None:
            self._validate_candidate(connection, candidate, proposal.scope, actor, grants, review.reviewed_at)
            collision = _semantic_collision(connection, proposal, candidate)
            if collision is not None:
                return _decision(connection, record, ProposalStatus.CONFLICT, ReviewMetadata(
                    actor.id, review.reviewed_at, explanation=collision.value,
                ))
        asset_id = target.id if target else new_id()
        if target is None:
            if candidate is None:
                raise ValueError("missing create candidate")
            connection.execute("INSERT INTO knowledge_asset VALUES (?, ?, ?, ?, 1, 'active')", (
                str(asset_id), *scope_values(proposal.scope), candidate.content.type_id,
            ))
        approved = _decision(connection, record, ProposalStatus.APPROVED, review, asset_id)
        if candidate is not None:
            revision = target.current_revision + 1 if target else 1
            connection.execute("INSERT INTO knowledge_revision VALUES (?, ?, ?)", (
                str(asset_id), revision, str(proposal.id),
            ))
        if target is not None:
            lifecycle = LifecycleState.ARCHIVED if candidate is None else LifecycleState.ACTIVE
            revision = target.current_revision + (candidate is not None)
            result = connection.execute("""
                UPDATE knowledge_asset SET current_revision = ?, lifecycle = ?
                WHERE id = ? AND current_revision = ? AND lifecycle = 'active'
            """, (revision, lifecycle, str(asset_id), proposal.expected_revision))
            if result.rowcount != 1:
                raise ValueError("asset revision CAS failed")
        return approved

    def get_proposal(self, proposal_id: UUID, scope: Scope) -> ProposalRecord | None:
        with self._reader(scope) as connection:
            record = _proposal(connection, proposal_id)
            return record if record is not None and record.proposal.scope == scope else None

    def get_asset(self, asset_id: UUID, scope: Scope) -> KnowledgeAsset | None:
        with self._reader(scope) as connection:
            asset = _asset(connection, asset_id)
            return asset if asset is not None and asset.scope.contains(scope) else None

    def get_revision(self, asset_id: UUID, revision: int, scope: Scope) -> AssetRevision | None:
        require_revision(revision)
        with self._reader(scope) as connection:
            asset = _asset(connection, asset_id)
            if asset is None or not asset.scope.contains(scope):
                return None
            return _revision(connection, asset_id, revision)

    def get_current(self, asset_id: UUID, scope: Scope, at: datetime) -> AssetRevision | None:
        at = utc(at)
        with self._reader(scope) as connection:
            asset = _asset(connection, asset_id)
            if asset is None or not asset.scope.contains(scope) or asset.lifecycle != LifecycleState.ACTIVE:
                return None
            revision = _revision(connection, asset_id, asset.current_revision)
            return revision if revision is not None and revision.candidate.validity.contains(at) else None
