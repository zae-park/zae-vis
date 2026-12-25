"""SQLite implementation of the scoped evidence repository."""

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
    ReferenceUnavailable,
    Scope,
    authorize,
    new_id,
)
from zaevis.domain.evidence import (
    Artifact,
    ArtifactVersion,
    Event,
    SourceDecision,
    SourceDisposition,
    SourceInactive,
    SourceRef,
    SourceStatus,
    SourceTarget,
)
from zaevis.infrastructure.current_evidence import verify
from zaevis.infrastructure.sqlite import write_transaction
from zaevis.ports.evidence import EventConflict, ProvenanceLimit
from zaevis.ports.work import WorkAccess

type _EventRow = tuple[str, str, str | None, str, str, str, str, str, str, str, str | None]

_EVENT_FIELDS = """
    id, workspace_id, project_id, source_instance, external_id, event_kind,
    occurred_at, recorded_at, payload_ref, payload_hash, redaction
"""


type SourceRow = tuple[int, str, str, str | None, str | None]


def ordered_sources(rows: list[SourceRow]) -> tuple[SourceRef, ...]:
    if any(row[0] != expected for expected, row in enumerate(rows)):
        raise ValueError("incomplete evidence lineage")
    return tuple(
        SourceRef(locator, digest, optional_uuid(event), optional_uuid(version))
        for _, locator, digest, event, version in rows
    )


def optional_uuid(value: str | None) -> UUID | None:
    return None if value is None else UUID(value)


def stored_scope(workspace_id: str, project_id: str | None) -> Scope:
    return Scope(UUID(workspace_id), optional_uuid(project_id))


def scope_values(scope: Scope) -> tuple[str, str | None]:
    if scope.task_id is not None:
        raise ValueError("task-local evidence and knowledge writes are not supported")
    return str(scope.workspace_id), str(scope.project_id) if scope.project_id else None


def check_scope_parent(connection: sqlite3.Connection, scope: Scope) -> None:
    workspace = str(scope.workspace_id)
    project = str(scope.project_id) if scope.project_id else None
    if scope.task_id is not None:
        parent = connection.execute("""
            SELECT 1 FROM work_task WHERE workspace_id = ? AND project_id = ? AND id = ?
        """, (workspace, project, str(scope.task_id)))
    elif project is None:
        parent = connection.execute("SELECT 1 FROM workspace WHERE id = ?", (workspace,))
    else:
        parent = connection.execute(
            "SELECT 1 FROM project WHERE workspace_id = ? AND id = ?", (workspace, project)
        )
    if parent.fetchone() is None:
        raise ValueError("missing evidence scope parent")


def _event(row: _EventRow) -> Event:
    (id_, workspace, project, source, external, kind,
     occurred, recorded, payload, digest, redaction) = row
    return Event(
        UUID(id_), stored_scope(workspace, project), source, external, kind,
        datetime.fromisoformat(occurred), datetime.fromisoformat(recorded),
        payload, digest, redaction,
    )


def _artifact_scope(connection: sqlite3.Connection, artifact_id: UUID) -> Scope | None:
    row = cast(tuple[str, str | None] | None, connection.execute(
        "SELECT workspace_id, project_id FROM artifact WHERE id = ?", (str(artifact_id),)
    ).fetchone())
    return None if row is None else stored_scope(*row)


def resolve_artifact_version_scope(
    connection: sqlite3.Connection, version_id: UUID, consumer_scope: Scope,
) -> Scope:
    row = cast(tuple[str, str | None] | None, connection.execute("""
        SELECT a.workspace_id, a.project_id FROM artifact_version AS v
        JOIN artifact AS a ON a.id = v.artifact_id WHERE v.id = ?
    """, (str(version_id),)).fetchone())
    return _reference_scope(row, consumer_scope)


def _reference_scope(row: tuple[str, str | None] | None, consumer_scope: Scope) -> Scope:
    if row is None:
        raise ValueError("source target does not exist")
    scope = stored_scope(*row)
    if not scope.contains(consumer_scope):
        raise PermissionError("source target outside consumer scope")
    return scope


def resolve_source_scope(
    connection: sqlite3.Connection, source: SourceRef | SourceTarget, consumer_scope: Scope,
) -> Scope:
    if source.artifact_version_id is not None:
        return resolve_artifact_version_scope(connection, source.artifact_version_id, consumer_scope)
    result = connection.execute(
        "SELECT workspace_id, project_id FROM event WHERE id = ?", (str(source.event_id),)
    )
    return _reference_scope(cast(tuple[str, str | None] | None, result.fetchone()), consumer_scope)


def _target_ids(target: SourceTarget) -> tuple[str | None, str | None]:
    return (str(target.event_id) if target.event_id else None,
            str(target.artifact_version_id) if target.artifact_version_id else None)


def source_status(connection: sqlite3.Connection, target: SourceTarget) -> SourceStatus:
    # UNION deduplicates provenance DAGs and bounds malformed cyclic data.
    direct, inherited = cast(tuple[str | None, int], connection.execute("""
        WITH RECURSIVE lineage(event_id, version_id) AS (
            VALUES (?, ?)
            UNION
            SELECT s.event_id, s.artifact_version_id
            FROM artifact_version_source s JOIN lineage l ON s.version_id = l.version_id
        )
        SELECT max(CASE WHEN d.event_id = ? OR d.artifact_version_id = ?
                    THEN CASE WHEN coalesce(d.replacement_event_id, d.replacement_version_id) IS NULL
                              THEN 'retracted' ELSE 'corrected' END END),
               count(*)
        FROM lineage l JOIN source_decision d
        ON d.event_id = l.event_id OR d.artifact_version_id = l.version_id
    """, (*_target_ids(target), *_target_ids(target))).fetchone())
    if direct is not None:
        return SourceStatus(direct)
    return SourceStatus.DEPENDS_ON_INACTIVE if inherited else SourceStatus.ACTIVE


class SQLiteEvidenceRepository:
    def __init__(self, path: Path, *, connection: sqlite3.Connection | None = None) -> None:
        self._path = path.resolve()
        self._connection = connection

    @contextmanager
    def _reader(self) -> Generator[sqlite3.Connection]:
        if self._connection is not None:
            yield self._connection
        else:
            with closing(sqlite3.connect(f"{self._path.as_uri()}?mode=ro", uri=True)) as connection:
                yield connection

    def ingest_event(self, event: Event) -> Event:
        workspace, project = scope_values(event.scope)
        with write_transaction(self._path, self._connection) as connection:
            check_scope_parent(connection, event.scope)
            row = cast(_EventRow | None, connection.execute(f"""
                SELECT {_EVENT_FIELDS} FROM event
                WHERE workspace_id = ? AND source_instance = ? AND external_id = ?
            """, (workspace, event.source_instance, event.external_id)).fetchone())
            if row is not None:
                stored = _event(row)
                if stored.scope != event.scope:
                    raise PermissionError("event identity belongs to another scope")
                if stored.payload_hash != event.payload_hash:
                    raise EventConflict("event identity already has a different payload hash")
                return stored
            connection.execute(f"""
                INSERT INTO event ({_EVENT_FIELDS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                str(event.id), workspace, project, event.source_instance, event.external_id,
                event.event_kind, event.occurred_at.isoformat(), event.recorded_at.isoformat(),
                event.payload_ref, event.payload_hash, event.redaction,
            ))
        return event

    def event_identity_outside_scope(self, event_id: UUID, scope: Scope) -> bool:
        workspace, project = scope_values(scope)
        with self._reader() as connection:
            return connection.execute("""
                SELECT 1 FROM event WHERE id = ? AND workspace_id = ? AND project_id IS NOT ?
            """, (str(event_id), workspace, project)).fetchone() is not None

    def get_event(self, event_id: UUID, consumer_scope: Scope) -> Event | None:
        with self._reader() as connection:
            check_scope_parent(connection, consumer_scope)
            row = cast(_EventRow | None, connection.execute(
                f"SELECT {_EVENT_FIELDS} FROM event WHERE id = ?", (str(event_id),)
            ).fetchone())
        if row is None:
            return None
        event = _event(row)
        return event if event.scope.contains(consumer_scope) else None

    def create_artifact(self, artifact: Artifact) -> None:
        workspace, project = scope_values(artifact.scope)
        with write_transaction(self._path, self._connection) as connection:
            check_scope_parent(connection, artifact.scope)
            connection.execute(
                "INSERT INTO artifact VALUES (?, ?, ?)", (str(artifact.id), workspace, project)
            )

    def get_artifact(self, artifact_id: UUID, consumer_scope: Scope) -> Artifact | None:
        with self._reader() as connection:
            check_scope_parent(connection, consumer_scope)
            scope = _artifact_scope(connection, artifact_id)
        if scope is None or not scope.contains(consumer_scope):
            return None
        return Artifact(artifact_id, scope)

    def append_version(self, version: ArtifactVersion, scope: Scope) -> None:
        with write_transaction(self._path, self._connection) as connection:
            check_scope_parent(connection, scope)
            owner = _artifact_scope(connection, version.artifact_id)
            if owner is None:
                raise ValueError("artifact does not exist")
            if owner != scope:
                raise PermissionError("version requires artifact owner scope")
            version_id = str(version.id)
            for position, source in enumerate(version.provenance):
                resolve_source_scope(connection, source, owner)
                connection.execute("""
                    INSERT INTO artifact_version_source VALUES (?, ?, ?, ?, ?, ?)
                """, (
                    version_id, position, source.locator, source.observed_hash,
                    str(source.event_id) if source.event_id else None,
                    str(source.artifact_version_id) if source.artifact_version_id else None,
                ))
            connection.execute("INSERT INTO artifact_version VALUES (?, ?, ?, ?, ?)", (
                version_id, str(version.artifact_id), version.digest, version.media_type,
                version.storage_ref,
            ))

    def get_version(self, version_id: UUID, consumer_scope: Scope, *, provenance_limit: int | None = None) -> ArtifactVersion | None:
        with self._reader() as connection:
            check_scope_parent(connection, consumer_scope)
            row = cast(tuple[str, str, str, str, str, str | None] | None, connection.execute("""
                SELECT v.artifact_id, v.digest, v.media_type, v.storage_ref,
                       a.workspace_id, a.project_id
                FROM artifact_version AS v JOIN artifact AS a ON a.id = v.artifact_id
                WHERE v.id = ?
            """, (str(version_id),)).fetchone())
            if row is None or not stored_scope(row[4], row[5]).contains(consumer_scope):
                return None
            sources = cast(list[SourceRow], connection.execute("""
                SELECT position, locator, observed_hash, event_id, artifact_version_id
                FROM artifact_version_source WHERE version_id = ? ORDER BY position LIMIT ?
            """, (str(version_id), -1 if provenance_limit is None else provenance_limit + 1)).fetchall())
            if provenance_limit is not None and len(sources) > provenance_limit:
                raise ProvenanceLimit("artifact provenance exceeds limit")
        artifact_id, digest, media_type, storage_ref, _, _ = row
        return ArtifactVersion(version_id, UUID(artifact_id), digest, media_type, storage_ref, ordered_sources(sources))

    def verify_current(self, scope: Scope, sources: tuple[SourceRef | SourceTarget, ...], access: WorkAccess) -> None:
        verify(self, self._path.parent, scope, sources, access)

    def validate_source(self, source: SourceRef | SourceTarget, consumer_scope: Scope) -> Scope:
        with self._reader() as connection:
            check_scope_parent(connection, consumer_scope)
            return resolve_source_scope(connection, source, consumer_scope)


    def current_status(self, target: SourceTarget, scope: Scope) -> SourceStatus:
        with self._reader() as connection:
            check_scope_parent(connection, scope)
            resolve_source_scope(connection, target, scope)
            return source_status(connection, target)

    def source_decision(self, target: SourceTarget, scope: Scope) -> SourceDecision | None:
        with self._reader() as connection:
            check_scope_parent(connection, scope)
            resolve_source_scope(connection, target, scope)
            row = cast(tuple[str, str | None, str | None, str, str] | None, connection.execute("""
                SELECT id, replacement_event_id, replacement_version_id, actor_id, recorded_at
                FROM source_decision WHERE event_id = ? OR artifact_version_id = ?
            """, _target_ids(target)).fetchone())
            if row is None:
                return None
            id_, event, version, actor, recorded = row
            replacement = SourceTarget(optional_uuid(event), optional_uuid(version)) if event or version else None
            return SourceDecision(UUID(id_), SourceDisposition(target, replacement), UUID(actor),
                                  datetime.fromisoformat(recorded))

    def change_source(
        self, scope: Scope, disposition: SourceDisposition, actor: Actor, grants: tuple[Grant, ...], now: datetime,
    ) -> SourceDecision:
        authorize(actor, grants, Action.MANAGE_EVIDENCE, scope, now)
        authorize(actor, grants, Action.READ, scope, now)
        scope_values(scope)
        replacement = disposition.replacement
        with write_transaction(self._path, self._connection) as connection:
            check_scope_parent(connection, scope)
            for target in (disposition.target, replacement):
                if target is None:
                    continue
                try:
                    owner = resolve_source_scope(connection, target, scope)
                except (ValueError, PermissionError):
                    raise ReferenceUnavailable("source unavailable") from None
                if owner != scope:
                    raise ReferenceUnavailable("source unavailable")
            if self._has_decision(connection, disposition.target):
                raise SourceInactive("source already has a decision")
            decision = SourceDecision(new_id(), disposition, actor.id, now)
            connection.execute("INSERT INTO source_decision VALUES (?, ?, ?, ?, ?, ?, ?)", (
                str(decision.id), *_target_ids(disposition.target),
                *(_target_ids(replacement) if replacement is not None else (None, None)),
                str(actor.id), now.isoformat(),
            ))
            # Check after insertion to reject a replacement derived from the source being retired.
            if replacement is not None and source_status(connection, replacement) != SourceStatus.ACTIVE:
                raise SourceInactive("replacement source is inactive")
            return decision

    @staticmethod
    def _has_decision(connection: sqlite3.Connection, target: SourceTarget) -> bool:
        return connection.execute(
            "SELECT 1 FROM source_decision WHERE event_id = ? OR artifact_version_id = ?", _target_ids(target),
        ).fetchone() is not None
