"""SQLite command execution, scoped receipts and local outbox delivery."""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast
from uuid import UUID

from zaevis.domain.command import (
    CollectorOperation,
    CommandEnvelope,
    CommandResult,
    Delivery,
    IdempotencyConflict,
    Operation,
    OutboxEvent,
    Outcome,
    Receipt,
)
from zaevis.domain.core import Action, Actor, Grant, Scope, authorize, new_id
from zaevis.domain.knowledge import utc
from zaevis.domain.registry import Registry
from zaevis.domain.task_access import RecoveryOperation, TaskOperation
from zaevis.infrastructure.activation import SQLiteActivationStore
from zaevis.infrastructure.evidence import (
    SQLiteEvidenceRepository,
    check_scope_parent,
    optional_uuid,
)
from zaevis.infrastructure.evolution import SQLiteEvolutionStore
from zaevis.infrastructure.knowledge import SQLiteKnowledgeRepository
from zaevis.infrastructure.lifecycle import SQLiteLifecycleStore
from zaevis.infrastructure.managed_files import (
    MANAGED_PREFIX,
    managed_path,
    measure,
    open_relative,
)
from zaevis.infrastructure.settings import require_runtime_database
from zaevis.infrastructure.sqlite import transaction
from zaevis.infrastructure.work import SQLiteWorkRepository
from zaevis.infrastructure.workspace import SQLiteWorkspaceRepository
from zaevis.ports.command import CommandSession, Mutation
from zaevis.ports.work import WorkAccess

type GrantLoader = Callable[[sqlite3.Connection, Actor], tuple[Grant, ...]]
type Clock = Callable[[], datetime]
type _ReceiptRow = tuple[str, str, str, str, int | None, int | None, str | None, str | None, str]
type _EventRow = tuple[str, str, int, str, str, str, str, int | None, str, str, str, str | None, int]


def _now() -> datetime:
    return datetime.now(UTC)


def _stamp(now: datetime) -> str:
    return utc(now).isoformat(timespec="microseconds")


def _scope_key(scope: Scope) -> tuple[str, str, str]:
    return str(scope.workspace_id), str(scope.project_id or ""), str(scope.task_id or "")


def _permit(access: WorkAccess, scope: Scope, operation: Operation) -> None:
    if type(operation) is not Operation:
        raise PermissionError("unsupported operation")
    action = Action.WRITE
    if operation in {Operation.LEGACY_IMPORT, Operation.LEGACY_PLAN, Operation.PACKAGE_IMPORT}:
        authorize(access.principal, access.grants, Action.READ, scope, access.now)
        action = Action.IMPORT_PACKAGE if operation == Operation.PACKAGE_IMPORT else Action.IMPORT_LEGACY
    elif operation == Operation.PROJECT_CREATE:
        scope = Scope(scope.workspace_id)
    elif operation == Operation.TASK_CREATE:
        scope = Scope(scope.workspace_id, scope.project_id)
    elif operation in {Operation.KNOWLEDGE_SUBMIT, Operation.KNOWLEDGE_WITHDRAW}:
        action = Action.PROPOSE
    elif operation == Operation.SOURCE_DISPOSITION:
        authorize(access.principal, access.grants, Action.READ, scope, access.now)
        action = Action.MANAGE_EVIDENCE
    elif operation in {Operation.EVOLUTION_BOOTSTRAP, Operation.EVOLUTION_STAGE,
                       Operation.EVOLUTION_SUBMIT, Operation.EVOLUTION_REVIEW, Operation.EVOLUTION_RUN,
                       Operation.ACTIVATION_PREPARE, Operation.ACTIVATION_APPROVE, Operation.ACTIVATION_APPLY}:
        if scope.project_id is not None:
            raise PermissionError("workspace scope required")
        authorize(access.principal, access.grants, Action.READ, scope, access.now)
        action = (Action.PROPOSE if operation in {Operation.EVOLUTION_STAGE, Operation.EVOLUTION_SUBMIT,
                                             Operation.ACTIVATION_PREPARE}
                  else Action.APPROVE_EVOLUTION)
    elif operation == Operation.KNOWLEDGE_REVIEW:
        action = Action.APPROVE_KNOWLEDGE
    authorize(access.principal, access.grants, action, scope, access.now)


def _lookup(
    connection: sqlite3.Connection, actor: Actor, scope: Scope, operation: Operation | TaskOperation | RecoveryOperation | CollectorOperation, key: str,
) -> Receipt | None:
    row = cast(_ReceiptRow | None, connection.execute("""
        SELECT id, request_hash, target_id, outcome, before_revision, after_revision,
               result_ref, aggregate_id, processed_at
        FROM command_receipt
        WHERE actor_id = ? AND workspace_id = ? AND project_id = ? AND task_id = ?
          AND operation = ? AND request_key = ?
    """, (str(actor.id), *_scope_key(scope), operation, key)).fetchone())
    if row is None:
        return None
    id_, digest, target, outcome, before, after, ref, aggregate, processed_at = row
    return Receipt(UUID(id_), actor.id, CommandEnvelope(key, scope, operation, digest),
                   CommandResult(UUID(target), Outcome(outcome), before, after, optional_uuid(ref),
                                 optional_uuid(aggregate)), datetime.fromisoformat(processed_at))


def _record(connection: sqlite3.Connection, receipt: Receipt) -> None:
    envelope, result = receipt.envelope, receipt.result
    scope = _scope_key(envelope.scope)
    id_ = str(receipt.id)
    actor = str(receipt.actor_id)
    target = str(result.target_id)
    processed = _stamp(receipt.processed_at)
    ref = str(result.result_ref) if result.result_ref else None
    aggregate = str(result.aggregate_id) if result.aggregate_id else None
    connection.execute("""
        INSERT INTO command_receipt VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (id_, actor, *scope, envelope.operation, envelope.request_key, envelope.request_hash,
          target, result.outcome, result.before_revision, result.after_revision, ref, aggregate, processed))
    connection.execute("""
        INSERT INTO command_audit VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (str(new_id()), id_, actor, *scope, envelope.operation, target, result.outcome,
          result.before_revision, result.after_revision, processed))
    if result.outcome != Outcome.REPLAYED and envelope.operation != Operation.LEGACY_PLAN:
        event = str(new_id())
        connection.execute("""
            INSERT INTO outbox_event VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (event, id_, envelope.operation, *scope, aggregate or target, result.after_revision,
              processed, result.outcome, ref))
        connection.execute("INSERT INTO outbox_delivery (event_id, available_at) VALUES (?, ?)",
                           (event, processed))


class SQLiteCommandExecutor:
    def __init__(self, path: Path, registry: Registry, grants: GrantLoader, *, clock: Clock = _now, before_mutation: Callable[[CommandSession,CommandEnvelope],None]|None=None) -> None:
        self._path = path.absolute()
        require_runtime_database(self._path)
        self._before_mutation=before_mutation
        self._registry = registry
        self._grants = grants
        self._clock = clock

    @property
    def database_path(self) -> Path:
        return self._path

    def _session(self, connection: sqlite3.Connection, access: WorkAccess, scope: Scope | None = None) -> CommandSession:
        evolution = SQLiteEvolutionStore(connection, self._registry)
        return CommandSession(
            access,
            SQLiteEvidenceRepository(self._path, connection=connection),
            SQLiteKnowledgeRepository(self._path, self._registry, connection=connection),
            SQLiteWorkRepository(self._path, connection=connection),
            SQLiteWorkspaceRepository(self._path, connection=connection),
            SQLiteLifecycleStore(connection, self._path.parent),
            evolution,
            SQLiteActivationStore(connection, evolution, self._path.parent),
            lambda ref, digest: self._managed_reference(connection, scope, ref, digest),
        )

    def _managed_reference(self, connection: sqlite3.Connection, scope: Scope | None, reference: str, digest: str) -> None:
        if not reference.lower().startswith("managed:"):
            return
        # General commands cannot relabel collector objects using just a guessed digest.
        if scope is None or connection.execute("""
            SELECT 1 FROM collector_effect WHERE selected=? AND NOT EXISTS (
                SELECT 1 FROM event e WHERE e.workspace_id=? AND e.project_id IS ?
                AND e.payload_ref=? AND e.redaction IS NULL
                AND NOT EXISTS (SELECT 1 FROM collector_effect f WHERE f.event=e.id)
            ) LIMIT 1
        """, (digest, str(scope.workspace_id), str(scope.project_id) if scope.project_id else None, reference)).fetchone():
            raise ValueError("invalid managed reference")
        if reference != MANAGED_PREFIX + digest:
            raise ValueError("invalid managed reference")
        try:
            with open_relative(self._path.parent, managed_path(digest)) as stream:
                if measure(stream)[1] != digest:
                    raise ValueError("invalid managed reference")
        except OSError:
            raise ValueError("invalid managed reference") from None

    def check_ready(self) -> None:
        require_runtime_database(self._path)

    def check_write_access(self, actor: Actor, scope: Scope) -> None:
        self.check_ready()
        url = f"{self._path.as_uri()}?mode=ro"
        with closing(sqlite3.connect(url, uri=True, autocommit=False)) as connection:
            access = WorkAccess(actor, self._grants(connection, actor), utc(self._clock()))
            authorize(actor, access.grants, Action.WRITE, scope, access.now)
            check_scope_parent(connection, scope)

    def read[T](self, actor: Actor, scope: Scope, query: Callable[[CommandSession], T]) -> T:
        return self.read_index(actor, scope, lambda session, _: query(session))

    def read_index[T](self, actor: Actor, scope: Scope,
                      query: Callable[[CommandSession, sqlite3.Connection], T]) -> T:
        """Read local indexes and resolve domain records in one authorized snapshot."""
        self.check_ready()
        url = f"{self._path.as_uri()}?mode=ro"
        with closing(sqlite3.connect(url, uri=True, autocommit=False)) as connection:
            access = WorkAccess(actor, self._grants(connection, actor), utc(self._clock()))
            authorize(actor, access.grants, Action.READ, scope, access.now)
            check_scope_parent(connection, scope)
            return query(self._session(connection, access), connection)

    def inspect_import[T](
        self, actor: Actor, scope: Scope, inspect: Callable[[CommandSession], T],
        *, operation: Operation = Operation.LEGACY_IMPORT,
    ) -> T:
        self.check_ready()
        url = f"{self._path.as_uri()}?mode=ro"
        with closing(sqlite3.connect(url, uri=True, autocommit=False)) as connection:
            access = WorkAccess(actor, self._grants(connection, actor), utc(self._clock()))
            _permit(access, scope, operation)
            if scope.task_id is not None:
                raise ValueError("legacy import requires workspace or project scope")
            check_scope_parent(connection, scope)
            return inspect(self._session(connection, access))

    def execute(self, actor: Actor, envelope: CommandEnvelope, mutation: Mutation) -> Receipt:
        self.check_ready()
        with transaction(self._path) as connection:
            access = WorkAccess(actor, self._grants(connection, actor), utc(self._clock()))
            if not isinstance(envelope.operation, Operation):
                raise PermissionError("unsupported operation")
            _permit(access, envelope.scope, envelope.operation)
            prior = _lookup(connection, actor, envelope.scope, envelope.operation, envelope.request_key)
            if prior is not None:
                if prior.envelope.request_hash != envelope.request_hash:
                    raise IdempotencyConflict("request key already used with different content")
                return prior
            session = self._session(connection, access, envelope.scope)
            if self._before_mutation is not None:
                self._before_mutation(session, envelope)
            result = mutation(session)
            receipt = Receipt(new_id(), actor.id, envelope, result, access.now)
            _record(connection, receipt)
        return receipt

    def lookup(self, actor: Actor, scope: Scope, operation: Operation, key: str) -> Receipt | None:
        self.check_ready()
        url = f"{self._path.as_uri()}?mode=ro"
        with closing(sqlite3.connect(url, uri=True, autocommit=False)) as connection:
            access = WorkAccess(actor, self._grants(connection, actor), utc(self._clock()))
            _permit(access, scope, operation)
            return _lookup(connection, actor, scope, operation, key)


def _event(row: _EventRow) -> OutboxEvent:
    (id_, event_type, schema_version, workspace, project, task, aggregate, revision,
     receipt, occurred, outcome, ref, _) = row
    return OutboxEvent(UUID(id_), event_type, schema_version,
                       Scope(UUID(workspace), optional_uuid(project or None), optional_uuid(task or None)),
                       UUID(aggregate), revision, UUID(receipt), datetime.fromisoformat(occurred),
                       Outcome(outcome), optional_uuid(ref))


class SQLiteOutbox:
    def __init__(self, path: Path, *, clock: Clock = _now) -> None:
        self._path = path.absolute()
        require_runtime_database(self._path)
        self._clock = clock

    def claim(self, limit: int, lease: timedelta) -> tuple[Delivery, ...]:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("outbox batch size must be between 1 and 100")
        if not timedelta() < lease <= timedelta(days=1):
            raise ValueError("outbox lease must be positive and at most one day")
        require_runtime_database(self._path)
        with transaction(self._path) as connection:
            now = utc(self._clock())
            until = now + lease
            rows = cast(list[_EventRow], connection.execute("""
                SELECT e.id, e.event_type, e.schema_version, e.workspace_id, e.project_id,
                       e.task_id, e.aggregate_id, e.aggregate_revision, e.receipt_id, e.occurred_at,
                       e.outcome, e.result_ref, d.attempts
                FROM outbox_delivery AS d JOIN outbox_event AS e ON e.id = d.event_id
                WHERE d.delivered_at IS NULL AND d.available_at <= ?
                  AND (d.lease_until IS NULL OR d.lease_until <= ?)
                ORDER BY d.available_at, e.id LIMIT ?
            """, (_stamp(now), _stamp(now), limit)).fetchall())
            claimed: list[Delivery] = []
            for row in rows:
                token = new_id()
                connection.execute("""
                    UPDATE outbox_delivery SET claim_token = ?, lease_until = ?, attempts = attempts + 1
                    WHERE event_id = ?
                """, (str(token), _stamp(until), row[0]))
                claimed.append(Delivery(_event(row), token, row[-1] + 1, until))
        return tuple(claimed)

    def acknowledge(self, event_id: UUID, token: UUID) -> bool:
        require_runtime_database(self._path)
        with transaction(self._path) as connection:
            now = _stamp(self._clock())
            result = connection.execute("""
                UPDATE outbox_delivery SET delivered_at = coalesce(delivered_at, ?), lease_until = NULL
                WHERE event_id = ? AND claim_token = ? AND (delivered_at IS NOT NULL OR lease_until > ?)
            """, (now, str(event_id), str(token), now))
            return result.rowcount == 1

    def retry(self, event_id: UUID, token: UUID) -> bool:
        require_runtime_database(self._path)
        with transaction(self._path) as connection:
            now = utc(self._clock())
            row = cast(tuple[int] | None, connection.execute("""
                SELECT attempts FROM outbox_delivery
                WHERE event_id = ? AND claim_token = ? AND delivered_at IS NULL AND lease_until > ?
            """, (str(event_id), str(token), _stamp(now))).fetchone())
            if row is None:
                return False
            delay = timedelta(seconds=min(300, 2 ** min(row[0], 9)))
            connection.execute("""
                UPDATE outbox_delivery SET available_at = ?, claim_token = NULL, lease_until = NULL
                WHERE event_id = ?
            """, (_stamp(now + delay), str(event_id)))
            return True


def collector_lookup(connection: sqlite3.Connection, actor: Actor, scope: Scope, key: str) -> Receipt | None:
    """Internal only, after collector authorization under the caller's lock."""
    return _lookup(connection, actor, scope, CollectorOperation.APPLY, key)


def collector_record(connection: sqlite3.Connection, receipt: Receipt) -> None:
    if not connection.in_transaction or receipt.envelope.operation is not CollectorOperation.APPLY:
        raise PermissionError("unsupported operation")
    _record(connection, receipt)
