"""SQLite project/task state and atomic checkpoint handoffs."""

import json
import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import cast
from uuid import UUID

from zaevis.domain.core import (
    Action,
    Actor,
    Scope,
    authorize,
    new_id,
    require_revision,
    require_source_read,
)
from zaevis.domain.evidence import SourceTarget
from zaevis.domain.knowledge import utc
from zaevis.domain.work import (
    Checkpoint,
    CheckpointNotes,
    DecisionRef,
    Handoff,
    HandoffStatus,
    ProjectState,
    ProjectStatus,
    TaskDetails,
    TaskState,
    TaskStatus,
    advance,
    lease_expiration,
)
from zaevis.infrastructure.evidence import (
    SQLiteEvidenceRepository,
    optional_uuid,
    stored_scope,
)
from zaevis.infrastructure.knowledge import current_revision
from zaevis.infrastructure.sqlite import write_transaction
from zaevis.infrastructure.work_codec import (
    decode_decisions,
    dump_details,
    dump_notes,
    encode_decisions,
    load_details,
    load_notes,
)
from zaevis.ports.work import TaskChange, WorkAccess

type _TaskRow = tuple[int, str, str | None, str | None, int, str]
type _HandoffRow = tuple[str, int, str, str, int, str, str, str | None]


def _project_ids(scope: Scope) -> tuple[str, str]:
    if scope.project_id is None or scope.task_id is not None:
        raise ValueError("project scope required")
    return str(scope.workspace_id), str(scope.project_id)


def _task_ids(scope: Scope) -> tuple[str, str, str]:
    if scope.project_id is None or scope.task_id is None:
        raise ValueError("task scope required")
    return str(scope.workspace_id), str(scope.project_id), str(scope.task_id)


def _permit(access: WorkAccess, scope: Scope, action: Action = Action.WRITE) -> None:
    authorize(access.principal, access.grants, action, scope, access.now)


def _project(connection: sqlite3.Connection, scope: Scope) -> ProjectState | None:
    row = cast(tuple[str, str, int, str] | None, connection.execute("""
        SELECT objective, status, revision, decisions FROM project_state
        WHERE workspace_id = ? AND project_id = ?
    """, _project_ids(scope)).fetchone())
    if row is None:
        return None
    objective, status, revision, decisions = row
    refs = decode_decisions(cast(list[tuple[str, int]], json.loads(decisions)))
    return ProjectState(scope, objective, ProjectStatus(status), revision, refs)


def _task(
    connection: sqlite3.Connection, scope: Scope, revision: int | None = None,
) -> TaskState | None:
    row = cast(_TaskRow | None, connection.execute("""
        SELECT r.revision, r.status, r.owner_id, r.lease_until, r.fence, r.details
        FROM work_task AS t JOIN task_revision AS r ON t.id = r.task_id
          AND r.revision = coalesce(?, t.current_revision)
        WHERE t.workspace_id = ? AND t.project_id = ? AND t.id = ?
    """, (revision, *_task_ids(scope))).fetchone())
    if row is None:
        return None
    number, status, owner, until, fence, details = row
    return TaskState(scope, load_details(details), TaskStatus(status), number, optional_uuid(owner),
                     datetime.fromisoformat(until) if until else None, fence)


def _required_task(connection: sqlite3.Connection, scope: Scope) -> TaskState:
    task = _task(connection, scope)
    if task is None:
        raise ValueError("task unavailable in scope")
    return task


def _write_revision(connection: sqlite3.Connection, task: TaskState) -> None:
    id_ = _task_ids(task.scope)[2]
    connection.execute("INSERT INTO task_revision VALUES (?, ?, ?, ?, ?, ?, ?)", (
        id_, task.revision, task.status, str(task.owner_id) if task.owner_id else None,
        task.lease_until.isoformat() if task.lease_until else None, task.fence, dump_details(task.details),
    ))
    if task.revision > 1:
        changed = connection.execute("""
            UPDATE work_task SET current_revision = ?
            WHERE id = ? AND current_revision = ?
        """, (task.revision, id_, task.revision - 1))
        if changed.rowcount != 1:
            raise ValueError("stale task revision")


def _validate_decisions(
    connection: sqlite3.Connection, scope: Scope, refs: tuple[DecisionRef, ...], access: WorkAccess,
) -> dict[UUID, Scope]:
    owners: dict[UUID, Scope] = {}
    for ref in refs:
        row = cast(tuple[str, str | None] | None, connection.execute("""
            SELECT a.workspace_id, a.project_id
            FROM knowledge_revision AS r JOIN knowledge_asset AS a ON a.id = r.asset_id
            WHERE a.id = ? AND r.revision = ? AND a.type_id = 'project.decision'
        """, (str(ref.asset_id), ref.revision)).fetchone())
        if row is None:
            raise ValueError("decision revision does not exist")
        owner = stored_scope(*row)
        if not owner.contains(scope):
            raise PermissionError("decision outside consumer scope")
        require_source_read(access.principal, access.grants, owner, access.now)
        owners[ref.asset_id] = owner
    return owners


def _validate_evidence(
    path: Path, connection: sqlite3.Connection, scope: Scope, details: TaskDetails,
    access: WorkAccess, notes: CheckpointNotes | None = None,
) -> None:
    repo = SQLiteEvidenceRepository(path, connection=connection)
    ids = [v for criterion in details.criteria for v in criterion.evidence]
    if notes:
        ids.extend(notes.artifacts)
        owners = _validate_decisions(connection, scope, notes.decisions, access)
        for ref in notes.decisions:
            item = current_revision(connection, ref.asset_id, scope, access.now)
            if item is None or item.revision != ref.revision:
                raise PermissionError("unavailable")
            repo.verify_current(owners[ref.asset_id], item.candidate.sources, access)
    repo.verify_current(scope, tuple(SourceTarget(artifact_version_id=v) for v in ids), access)


def _checkpoint(
    connection: sqlite3.Connection, scope: Scope, id_: UUID,
) -> Checkpoint | None:
    row = cast(tuple[int, str, str] | None, connection.execute("""
        SELECT task_revision, created_by, notes FROM task_checkpoint
        WHERE task_id = ? AND id = ?
    """, (_task_ids(scope)[2], str(id_))).fetchone())
    if row is None:
        return None
    revision, creator, notes = row
    task = _task(connection, scope, revision)
    return None if task is None else Checkpoint(id_, task, load_notes(notes), UUID(creator))


def _write_checkpoint(
    path: Path, connection: sqlite3.Connection, task: TaskState, notes: CheckpointNotes, access: WorkAccess,
) -> Checkpoint:
    _validate_evidence(path, connection, task.scope, task.details, access, notes)
    checkpoint = Checkpoint(new_id(), task, notes, access.principal.id)
    connection.execute("INSERT INTO task_checkpoint VALUES (?, ?, ?, ?, ?)", (
        str(checkpoint.id), _task_ids(task.scope)[2], task.revision, str(checkpoint.created_by),
        dump_notes(notes),
    ))
    return checkpoint


def _handoff(connection: sqlite3.Connection, scope: Scope, id_: UUID) -> Handoff | None:
    row = cast(_HandoffRow | None, connection.execute("""
        SELECT h.checkpoint_id, h.expected_revision, h.source_id, h.target_id, h.fence,
               h.expires_at, h.status, h.accepted_checkpoint_id
        FROM task_handoff AS h JOIN work_task AS t ON t.id = h.task_id
        WHERE t.workspace_id = ? AND t.project_id = ? AND t.id = ? AND h.id = ?
    """, (*_task_ids(scope), str(id_))).fetchone())
    if row is None:
        return None
    checkpoint, revision, source, target, fence, expiry, status, accepted = row
    return Handoff(id_, scope, UUID(checkpoint), revision, UUID(source), UUID(target), fence,
                   datetime.fromisoformat(expiry), HandoffStatus(status), optional_uuid(accepted))


def _require_offer(connection: sqlite3.Connection, scope: Scope, id_: UUID) -> Handoff:
    offer = _handoff(connection, scope, id_)
    if offer is None:
        raise ValueError("handoff unavailable in scope")
    return offer


def _insert_offer(connection: sqlite3.Connection, offer: Handoff) -> None:
    connection.execute("""
        INSERT INTO task_handoff (
            id, task_id, expected_revision, checkpoint_id, source_id, target_id,
            fence, expires_at, status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (str(offer.id), _task_ids(offer.scope)[2], offer.expected_revision, str(offer.checkpoint_id),
          str(offer.source_id), str(offer.target_id), offer.fence, offer.expires_at.isoformat(), offer.status))


def _close(
    connection: sqlite3.Connection, offer: Handoff, status: HandoffStatus,
    checkpoint: Checkpoint | None = None,
) -> Handoff:
    id_ = checkpoint.id if checkpoint else None
    result = connection.execute("""
        UPDATE task_handoff SET status = ?, accepted_revision = ?, accepted_checkpoint_id = ?
        WHERE id = ? AND status = 'offered'
    """, (status, checkpoint.task.revision if checkpoint else None, str(id_) if id_ else None,
          str(offer.id)))
    if result.rowcount != 1:
        raise ValueError("handoff is no longer offered")
    return replace(offer, status=status, accepted_checkpoint_id=id_)


class SQLiteWorkRepository:
    def __init__(self, path: Path, *, connection: sqlite3.Connection | None = None) -> None:
        self._path = path.resolve()
        self._connection = connection

    @contextmanager
    def _reader(self) -> Generator[sqlite3.Connection]:
        if self._connection is not None:
            yield self._connection
        else:
            uri = f"{self._path.as_uri()}?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, autocommit=False)) as connection:
                yield connection

    def create_project(self, state: ProjectState, access: WorkAccess) -> ProjectState:
        _permit(access, Scope(state.scope.workspace_id))
        if state.revision != 1 or state.status != ProjectStatus.ACTIVE:
            raise ValueError("new project must be active at revision one")
        ids = _project_ids(state.scope)
        with write_transaction(self._path, self._connection) as connection:
            _validate_decisions(connection, state.scope, state.decisions, access)
            if connection.execute("""
                SELECT 1 FROM project WHERE workspace_id = ? AND id = ?
            """, ids).fetchone() is None:
                connection.execute("INSERT INTO project VALUES (?, ?, ?)", (*ids, state.objective))
            connection.execute("INSERT INTO project_state VALUES (?, ?, ?, ?, ?, ?)", (
                *ids, state.objective, state.status, state.revision,
                json.dumps(encode_decisions(state.decisions)),
            ))
        return state

    def update_project(self, state: ProjectState, access: WorkAccess) -> ProjectState:
        _permit(access, state.scope)
        with write_transaction(self._path, self._connection) as connection:
            _validate_decisions(connection, state.scope, state.decisions, access)
            changed = connection.execute("""
                UPDATE project_state SET objective = ?, status = ?, revision = revision + 1, decisions = ?
                WHERE workspace_id = ? AND project_id = ? AND revision = ? AND status = 'active'
            """, (state.objective, state.status, json.dumps(encode_decisions(state.decisions)),
                  *_project_ids(state.scope), state.revision))
            if changed.rowcount != 1:
                raise ValueError("stale or archived project")
        return replace(state, revision=state.revision + 1)

    def list_projects(self, workspace_id: UUID, after: UUID | None, limit: int) -> tuple[ProjectState, ...]:
        if not 1 <= limit <= 101:
            raise ValueError("invalid project page size")
        with self._reader() as connection:
            rows = cast(list[tuple[str, str, str, int]], connection.execute("""
                SELECT project_id, objective, status, revision FROM project_state
                WHERE workspace_id = ? AND project_id > ? ORDER BY project_id LIMIT ?
            """, (str(workspace_id), str(after) if after else "", limit)).fetchall())
            return tuple(ProjectState(Scope(workspace_id, UUID(id_)), objective, ProjectStatus(status), revision)
                         for id_, objective, status, revision in rows)

    def get_project(self, scope: Scope) -> ProjectState | None:
        with self._reader() as connection:
            return _project(connection, scope)

    def create_task(self, scope: Scope, details: TaskDetails, access: WorkAccess) -> TaskState:
        ids = _task_ids(scope)
        parent = Scope(scope.workspace_id, scope.project_id)
        _permit(access, parent)
        task = TaskState(scope, details)
        with write_transaction(self._path, self._connection) as connection:
            project = _project(connection, parent)
            if project is None or project.status != ProjectStatus.ACTIVE:
                raise ValueError("task requires active project")
            connection.execute("""
                INSERT INTO work_task (workspace_id, project_id, id, current_revision) VALUES (?, ?, ?, 1)
            """, ids)
            _validate_evidence(self._path, connection, scope, details, access)
            _write_revision(connection, task)
        return task

    def change_task(self, scope: Scope, change: TaskChange, access: WorkAccess) -> TaskState:
        _permit(access, scope)
        with write_transaction(self._path, self._connection) as connection:
            task = _required_task(connection, scope)
            task.require_current(change.revision)
            updated = advance(task, change.status, change.details, access.principal.id, access.now,
                              change.fence, change.lease_duration)
            _validate_evidence(self._path, connection, scope, updated.details, access)
            _write_revision(connection, updated)
        return updated

    def get_task(self, scope: Scope, revision: int | None = None) -> TaskState | None:
        if revision is not None:
            require_revision(revision)
        with self._reader() as connection:
            return _task(connection, scope, revision)

    def checkpoint(
        self, scope: Scope, revision: int, fence: int, notes: CheckpointNotes, access: WorkAccess,
    ) -> Checkpoint:
        require_revision(revision)
        _permit(access, scope)
        with write_transaction(self._path, self._connection) as connection:
            current = _required_task(connection, scope)
            current.require_owner(access.principal.id, fence, access.now)
            snapshot = _task(connection, scope, revision)
            if snapshot is None:
                raise ValueError("task revision does not exist")
            return _write_checkpoint(self._path, connection, snapshot, notes, access)

    def get_checkpoint(self, scope: Scope, checkpoint_id: UUID) -> Checkpoint | None:
        with self._reader() as connection:
            return _checkpoint(connection, scope, checkpoint_id)

    def offer(
        self, scope: Scope, checkpoint_id: UUID, revision: int, fence: int,
        target: Actor, expires_at: datetime, access: WorkAccess,
    ) -> Handoff:
        _permit(access, scope)
        expires_at = utc(expires_at)
        if target.workspace_id != scope.workspace_id or target.id == access.principal.id:
            raise PermissionError("handoff target must be a different workspace principal")
        with write_transaction(self._path, self._connection) as connection:
            task = _required_task(connection, scope)
            task.require_current(revision)
            task.require_owner(access.principal.id, fence, access.now)
            if task.lease_until is None or not utc(access.now) < expires_at <= task.lease_until:
                raise ValueError("offer expiry must be within the current lease")
            checkpoint = _checkpoint(connection, scope, checkpoint_id)
            if checkpoint is None or checkpoint.task.revision != task.revision:
                raise ValueError("handoff requires a checkpoint at the current revision")
            _validate_evidence(self._path, connection, scope, task.details, access, checkpoint.notes)
            offer = Handoff(new_id(), scope, checkpoint_id, revision, access.principal.id,
                            target.id, task.fence, expires_at)
            _insert_offer(connection, offer)
        return offer

    def accept(
        self, scope: Scope, offer_id: UUID, duration: timedelta, access: WorkAccess, *,
        replay_accepted: bool = True,
    ) -> Handoff:
        _permit(access, scope)
        with write_transaction(self._path, self._connection) as connection:
            offer = _require_offer(connection, scope, offer_id)
            if offer.target_id != access.principal.id:
                raise PermissionError("handoff target required")
            if offer.status == HandoffStatus.ACCEPTED:
                if replay_accepted:
                    return offer
                raise ValueError("handoff already accepted")
            if offer.status != HandoffStatus.OFFERED:
                raise ValueError("handoff is no longer offered")
            if utc(access.now) >= offer.expires_at:
                return _close(connection, offer, HandoffStatus.EXPIRED)
            task = _required_task(connection, scope)
            task.require_current(offer.expected_revision)
            task.require_owner(offer.source_id, offer.fence, access.now)
            checkpoint = _checkpoint(connection, scope, offer.checkpoint_id)
            if checkpoint is None or checkpoint.task != task:
                raise ValueError("handoff checkpoint is stale or missing")
            next_task = replace(task, owner_id=access.principal.id, revision=task.revision + 1,
                                fence=task.fence + 1, lease_until=lease_expiration(access.now, duration))
            _write_revision(connection, next_task)
            accepted = _write_checkpoint(self._path, connection, next_task, checkpoint.notes, access)
            return _close(connection, offer, HandoffStatus.ACCEPTED, accepted)

    def close_offer(
        self, scope: Scope, offer_id: UUID, outcome: HandoffStatus, access: WorkAccess,
    ) -> Handoff:
        _permit(access, scope)
        with write_transaction(self._path, self._connection) as connection:
            offer = _require_offer(connection, scope, offer_id)
            roles = {
                HandoffStatus.REJECTED: (offer.target_id,),
                HandoffStatus.REVOKED: (offer.source_id,),
                HandoffStatus.EXPIRED: (offer.source_id, offer.target_id),
            }
            if access.principal.id not in roles.get(outcome, ()):
                raise PermissionError("handoff outcome unavailable to caller")
            if offer.status != HandoffStatus.OFFERED:
                raise ValueError("handoff is no longer offered")
            expired = utc(access.now) >= offer.expires_at
            if outcome == HandoffStatus.EXPIRED and not expired:
                raise ValueError("handoff has not expired")
            return _close(connection, offer, HandoffStatus.EXPIRED if expired else outcome)

    def get_handoff(self, scope: Scope, offer_id: UUID) -> Handoff | None:
        with self._reader() as connection:
            return _handoff(connection, scope, offer_id)
