"""SQLite knowledge commands and point-in-time reads."""

import json
import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import UUID

from zaevis.domain.concept import SchemaRef
from zaevis.domain.core import (
    Action,
    Actor,
    Grant,
    Scope,
    authorize,
    new_id,
    require_revision,
    require_source_read,
)
from zaevis.domain.evidence import SourceInactive, SourceRef, SourceStatus, SourceTarget
from zaevis.domain.knowledge import (
    AssetRevision,
    Candidate,
    ConflictMetadata,
    EpistemicState,
    EvidenceChange,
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
    fact_identity,
    utc,
)
from zaevis.domain.registry import Registry
from zaevis.infrastructure.evidence import (
    check_scope_parent,
    optional_uuid,
    resolve_source_scope,
    scope_values,
    source_status,
    stored_scope,
)
from zaevis.infrastructure.evolution import SQLiteEvolutionStore
from zaevis.infrastructure.sqlite import write_transaction

type _ProposalRow = tuple[
    str, str | None, str, str | None, int | None, str, str | None,
    str | None, int | None, str | None, str | None, str | None, str | None,
    str | None, float | None, str,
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
               source_reliability, extraction_confidence, coalesce(policy.evidence_change, 'preserve')
        FROM knowledge_proposal AS p LEFT JOIN knowledge_evidence_policy AS policy
        ON policy.proposal_id = p.id WHERE p.id = ?
    """, (str(proposal_id),)).fetchone())
    if row is None:
        return None
    (workspace, project, operation, target, expected, author, reason, type_id, schema_version,
     payload, epistemic, valid_from, valid_until, reliability, confidence, evidence_change) = row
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
                        candidate, optional_uuid(target), expected, reason, EvidenceChange(evidence_change))
    decision = cast(_DecisionRow | None, connection.execute("""
        SELECT status, actor_id, reviewed_at, support_confirmed, explanation, approved_asset_id
        FROM knowledge_decision WHERE proposal_id = ?
    """, (str(proposal_id),)).fetchone())
    if decision is None:
        return ProposalRecord(proposal, UUID(author))
    status, actor, reviewed_at, support, explanation, approved_asset = decision
    review = ReviewMetadata(UUID(actor), datetime.fromisoformat(reviewed_at), bool(support), explanation)
    conflict = None
    if status == ProposalStatus.CONFLICT:
        conflict_row = cast(tuple[str, str, int, str | None, str | None] | None, connection.execute("""
            SELECT c.kind, c.asset_id, c.revision, p.valid_from, p.valid_until
            FROM knowledge_conflict AS c
            JOIN knowledge_revision AS r ON r.asset_id = c.asset_id AND r.revision = c.revision
            JOIN knowledge_proposal AS p ON p.id = r.proposal_id
            WHERE c.proposal_id = ?
        """, (str(proposal_id),)).fetchone())
        if conflict_row is not None:
            kind, asset_id, revision, start, end = conflict_row
            conflict = ConflictMetadata(kind, UUID(asset_id), revision, proposal_id,
                                        ValidityPeriod(_date(start), _date(end)),
                                        candidate.validity if candidate else None)
    return ProposalRecord(proposal, UUID(author), ProposalStatus(status), review,
                          optional_uuid(approved_asset), conflict)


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


def _conflict(
    connection: sqlite3.Connection, record: ProposalRecord, review: ReviewMetadata,
    kind: str, existing: AssetRevision,
) -> ProposalRecord:
    reviewed = ReviewMetadata(review.actor_id, review.reviewed_at, explanation=kind)
    _decision(connection, record, ProposalStatus.CONFLICT, reviewed)
    connection.execute("INSERT INTO knowledge_conflict VALUES (?, ?, ?, ?)", (
        str(record.proposal.id), kind, str(existing.asset_id), existing.revision,
    ))
    candidate = record.proposal.candidate
    return ProposalRecord(record.proposal, record.author_id, ProposalStatus.CONFLICT,
                          reviewed, conflict=ConflictMetadata(
                              kind, existing.asset_id, existing.revision, record.proposal.id,
                              existing.candidate.validity, candidate.validity if candidate else None,
                          ))


def _revision_periods(
    connection: sqlite3.Connection, asset_id: UUID, current: int,
) -> list[tuple[int, ValidityPeriod]]:
    rows = cast(list[tuple[int, str | None, str | None]], connection.execute("""
        SELECT r.revision, p.valid_from, p.valid_until FROM knowledge_revision AS r
        JOIN knowledge_proposal AS p ON p.id = r.proposal_id
        WHERE r.asset_id = ? AND r.revision <= ? ORDER BY r.revision DESC
    """, (str(asset_id), current)).fetchall())
    if len(rows) != current or any(row[0] != current - i for i, row in enumerate(rows)):
        raise ValueError("incomplete revision history")
    return [(number, ValidityPeriod(_date(start), _date(end))) for number, start, end in rows]


def current_revision(
    connection: sqlite3.Connection, asset_id: UUID, scope: Scope, at: datetime,
) -> AssetRevision | None:
    asset = _asset(connection, asset_id)
    if asset is None or not asset.scope.contains(scope) or asset.lifecycle != LifecycleState.ACTIVE:
        return None
    for number, validity in _revision_periods(connection, asset_id, asset.current_revision):
        if validity.contains(at):
            return _revision(connection, asset_id, number)
    return None

def _effective_revisions(
    periods: list[tuple[int, ValidityPeriod]], window: ValidityPeriod,
) -> tuple[int, ...]:
    # The selected revision only changes at a validity boundary.
    points = {window.valid_from or datetime.min.replace(tzinfo=UTC)}
    for _, period in periods:
        points.update(boundary for boundary in (period.valid_from, period.valid_until)
                      if boundary is not None and window.contains(boundary))
    numbers = {
        next((number for number, period in periods if period.contains(point)), None)
        for point in points
    }
    return tuple(sorted((number for number in numbers if number is not None), reverse=True))


def _fact_revisions(
    connection: sqlite3.Connection, scope: Scope, validity: ValidityPeriod, *,
    exclude: UUID | None = None, include_nonoverlap: bool = False,
) -> Generator[tuple[int, AssetRevision]]:
    rows = cast(list[tuple[str, int]], connection.execute("""
        SELECT id, current_revision FROM knowledge_asset
        WHERE workspace_id = ? AND project_id IS ? AND type_id = 'semantic.fact'
          AND lifecycle = 'active' AND id IS NOT ? ORDER BY id
    """, (*scope_values(scope), str(exclude) if exclude else None)).fetchall())
    for id_, current in rows:
        asset_id = UUID(id_)
        effective = _effective_revisions(_revision_periods(connection, asset_id, current), validity)
        if not effective and include_nonoverlap:
            effective = (current,)
        for number in effective:
            revision = _revision(connection, asset_id, number)
            if revision is None:
                raise ValueError("missing persisted knowledge revision")
            yield current, revision


def _semantic_collision(
    connection: sqlite3.Connection, proposal: Proposal, candidate: Candidate,
) -> tuple[FactComparison, AssetRevision] | None:
    if candidate.content.type_id != "semantic.fact":
        return None
    duplicate = None
    for _, other in _fact_revisions(connection, proposal.scope, candidate.validity, exclude=proposal.target_id):
        comparison = compare_facts(proposal.scope, candidate, proposal.scope, other.candidate)
        if comparison == FactComparison.CONFLICT:
            return comparison, other
        if comparison == FactComparison.ADDITIONAL_EVIDENCE and duplicate is None:
            duplicate = comparison, other
    return duplicate


class SQLiteKnowledgeRepository:
    def __init__(self, path: Path, registry: Registry, *, connection: sqlite3.Connection | None = None) -> None:
        self._path = path.resolve()
        self._connection = connection
        self._registry = registry

    @contextmanager
    def _reader(self, scope: Scope) -> Generator[sqlite3.Connection]:
        if self._connection is not None:
            check_scope_parent(self._connection, scope)
            yield self._connection
            return
        with closing(sqlite3.connect(f"{self._path.as_uri()}?mode=ro", uri=True)) as connection:
            connection.execute("BEGIN")
            check_scope_parent(connection, scope)
            yield connection

    def _validate_candidate(
        self, connection: sqlite3.Connection, candidate: Candidate, scope: Scope,
        actor: Actor, grants: tuple[Grant, ...], now: datetime,
    ) -> None:
        content = candidate.content
        try:
            definition = self._registry.resolve(content.type_id, content.schema_version)
        except ValueError:
            enabled = SQLiteEvolutionStore(connection, self._registry).active_schema(
                scope, SchemaRef(content.type_id, content.schema_version),
            )
            if enabled is None:
                raise
            definition = enabled
        self._registry.validate_payload(definition, content.payload_json)
        for source in candidate.sources:
            source_scope = resolve_source_scope(connection, source, scope)
            require_source_read(actor, grants, source_scope, now)
        for source in candidate.sources:
            if source_status(connection, SourceTarget.from_ref(source)) != SourceStatus.ACTIVE:
                raise SourceInactive("candidate source is inactive")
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
        with write_transaction(self._path, self._connection) as connection:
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
            if proposal.evidence_change != EvidenceChange.PRESERVE:
                connection.execute("INSERT INTO knowledge_evidence_policy VALUES (?, ?)", (
                    str(proposal.id), proposal.evidence_change,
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
        expected_scope: Scope | None = None,
    ) -> ProposalRecord:
        choice = ReviewChoice(choice)
        now = utc(now)
        review = ReviewMetadata(actor.id, now, evidence_support_confirmed, explanation)
        with write_transaction(self._path, self._connection) as connection:
            record = _proposal(connection, proposal_id)
            if record is None or (expected_scope is not None and record.proposal.scope != expected_scope):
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
        prior = _revision(connection, target.id, target.current_revision) if target else None
        if proposal.target_id is not None:
            if target is None or prior is None or target.scope != proposal.scope:
                raise ValueError("asset target unavailable in proposal scope")
            if target.lifecycle != LifecycleState.ACTIVE or target.current_revision != proposal.expected_revision:
                return _conflict(connection, record, review, "stale_revision", prior)
        if candidate is not None:
            self._validate_candidate(connection, candidate, proposal.scope, actor, grants, review.reviewed_at)
            if prior is not None:
                previous = prior.candidate
                if candidate.content.type_id == "semantic.fact" and (
                    fact_identity(candidate.content) != fact_identity(previous.content)
                ):
                    raise ValueError("fact identity changes require a new asset")
                if proposal.evidence_change == EvidenceChange.PRESERVE and (
                    not set(previous.sources).issubset(candidate.sources)
                ):
                    raise ValueError("source removal requires explicit correction or withdrawal")
            collision = _semantic_collision(connection, proposal, candidate)
            if collision is not None:
                kind, existing = collision
                return _conflict(connection, record, review, kind.value, existing)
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

    def list_assets(self, scope: Scope, after: UUID | None, limit: int) -> tuple[KnowledgeAsset, ...]:
        if not 1 <= limit <= 101:
            raise ValueError("invalid knowledge page size")
        workspace, project = scope_values(scope)
        with self._reader(scope) as connection:
            rows = cast(list[tuple[str, str, int, str]], connection.execute("""
                SELECT id, type_id, current_revision, lifecycle FROM knowledge_asset
                WHERE workspace_id = ? AND project_id IS ? AND id > ?
                ORDER BY id LIMIT ?
            """, (workspace, project, str(after) if after else "", limit)).fetchall())
            return tuple(KnowledgeAsset(UUID(id_), scope, type_id, revision, LifecycleState(status))
                         for id_, type_id, revision, status in rows)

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
            return current_revision(connection, asset_id, scope, at)

    def get_latest(self, asset_id: UUID, scope: Scope) -> AssetRevision | None:
        with self._reader(scope) as connection:
            asset = _asset(connection, asset_id)
            if asset is None or not asset.scope.contains(scope):
                return None
            return _revision(connection, asset_id, asset.current_revision)


    def fact_revisions(self, scope: Scope, validity: ValidityPeriod) -> tuple[tuple[int, AssetRevision], ...]:
        with self._reader(scope) as connection:
            return tuple(_fact_revisions(connection, scope, validity, include_nonoverlap=True))
