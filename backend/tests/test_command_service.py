import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from threading import Event as ThreadEvent
from uuid import UUID

import pytest

from zaevis.application.commands import CommandService
from zaevis.domain.command import (
    IdempotencyConflict,
    Operation,
    Outcome,
    Receipt,
    canonical_hash,
)
from zaevis.domain.core import Action, Actor, ActorKind, Grant, Scope, new_id
from zaevis.domain.evidence import Artifact, ArtifactVersion, Event, SourceRef
from zaevis.domain.knowledge import (
    Candidate,
    Proposal,
    ProposalOperation,
    ProposalStatus,
    ReviewChoice,
    TypedContent,
)
from zaevis.domain.registry import BUILTIN_TYPES, Registry
from zaevis.domain.work import (
    AcceptanceCriterion,
    CheckpointNotes,
    HandoffStatus,
    ProjectState,
    TaskDetails,
    TaskStatus,
)
from zaevis.infrastructure.command import SQLiteCommandExecutor, SQLiteOutbox
from zaevis.infrastructure.evidence import SQLiteEvidenceRepository
from zaevis.infrastructure.knowledge import SQLiteKnowledgeRepository
from zaevis.infrastructure.schema import JsonSchemaValidator
from zaevis.infrastructure.settings import initialize_runtime
from zaevis.infrastructure.sqlite import MIGRATIONS, migrate, transaction
from zaevis.infrastructure.work import SQLiteWorkRepository
from zaevis.infrastructure.workspace import SQLiteWorkspaceRepository
from zaevis.ports.work import TaskChange, WorkAccess
from zaevis.ports.workspace import Workspace

_NOW = datetime(2026, 11, 30, tzinfo=UTC)
_LEASE = timedelta(minutes=30)
_HASH = "a" * 64
_MARKER = "synthetic-private-content"
_PUBLISHED_CHECKSUMS = (
    "cab7a7cdd1588cdacba722b76dcf14b7a32e28c4b856826b27a71f0b1d512182",
    "b14c7feabce2b8a48f9bd2e2f7cb394decf6af9275ed3edf669f6691b9bd52a5",
    "8c33af6c20727e5b6f2d6b817713c3affbb872f10b447cb4484d78bb6c172f23",
    "a4089aadeeaec0de663b89003091e3755233d351036a7141864d6a8907c9933a",
    "f1298e684a8fae41853ca391968a50e4ae6ffb27835bc0b3a101ddb316eb5121",
    "15d54d5075d7f570845ed15c4aed6014db58ab4b2bfa0a9a6bdb63d327d7b469",
)


@dataclass
class Setup:
    path: Path
    scope: Scope
    registry: Registry
    actor: Actor
    target: Actor
    grants: dict[UUID, tuple[Grant, ...]]
    now: datetime = _NOW

    def service(self) -> CommandService:
        def grants(connection: sqlite3.Connection, actor: Actor) -> tuple[Grant, ...]:
            assert connection.in_transaction
            return self.grants.get(actor.id, ())

        return CommandService(SQLiteCommandExecutor(self.path, self.registry, grants, clock=lambda: self.now))

    def event(self, external_id: str = "note", scope: Scope | None = None) -> Event:
        return Event(new_id(), scope or self.scope, "synthetic", external_id, "note",
                     _NOW, _NOW, _MARKER, _HASH)

    def running(self) -> tuple[Scope, UUID]:
        service = self.service()
        project_id = new_id()
        service.create_project(self.actor, "project", ProjectState(Scope(self.scope.workspace_id, project_id), "Project"))
        scope = Scope(self.scope.workspace_id, project_id, new_id())
        details = TaskDetails(_MARKER, criteria=(AcceptanceCriterion("test", "Pass test"),))
        service.create_task(self.actor, "task", scope, details)
        service.change_task(self.actor, "ready", scope, TaskChange(1, 0, TaskStatus.READY, details))
        service.change_task(self.actor, "start", scope, TaskChange(2, 0, TaskStatus.IN_PROGRESS, details, _LEASE))
        checkpoint = service.checkpoint(self.actor, "checkpoint", scope, 3, 1, CheckpointNotes(_MARKER))
        offer = service.offer_handoff(self.actor, "offer", scope, checkpoint.result.target_id, 3, 1,
                                      self.target, _NOW + timedelta(minutes=5))
        return scope, offer.result.target_id


@pytest.fixture
def setup(tmp_path: Path) -> Setup:
    path = tmp_path.resolve() / "commands.db"
    assert migrate(path, MIGRATIONS[:6]) == 6
    scope = Scope(new_id())
    workspace = Workspace(scope.workspace_id, "Synthetic")
    SQLiteWorkspaceRepository(path).create(workspace)
    with transaction(path) as connection:
        preserved = connection.execute(
            "SELECT version, checksum, applied_at FROM schema_migration ORDER BY version"
        ).fetchall()
    before = Event(new_id(), scope, "legacy", "sample", "note", _NOW, _NOW, "blob", _HASH)
    evidence = SQLiteEvidenceRepository(path)
    evidence.ingest_event(before)
    assert migrate(path, MIGRATIONS[:7]) == migrate(path, MIGRATIONS[:7]) == 7
    initialize_runtime(path, adopt=True)
    with transaction(path) as connection:
        assert connection.execute(
            "SELECT version, checksum, applied_at FROM schema_migration WHERE version < 7 ORDER BY version"
        ).fetchall() == preserved
    assert evidence.get_event(before.id, scope) == before
    assert SQLiteWorkspaceRepository(path).get(workspace.id) == workspace
    actor, target = (Actor(new_id(), scope.workspace_id, ActorKind.USER) for _ in range(2))
    grants = {a.id: tuple(Grant(a.id, scope, action) for action in (
        Action.WRITE, Action.READ, Action.PROPOSE, Action.APPROVE_KNOWLEDGE,
    )) for a in (actor, target)}
    return Setup(path, scope, Registry(JsonSchemaValidator(), BUILTIN_TYPES), actor, target, grants)


def test_upgrade_preserves_published_migrations_and_v6_task(tmp_path: Path) -> None:
    assert tuple(migration.checksum for migration in MIGRATIONS[:6]) == _PUBLISHED_CHECKSUMS
    path = tmp_path / "v6.db"
    migrate(path, MIGRATIONS[:6])
    workspace_id, project_id, task_id = new_id(), new_id(), new_id()
    scope = Scope(workspace_id, project_id, task_id)
    actor = Actor(new_id(), workspace_id, ActorKind.USER)
    access = WorkAccess(actor, (Grant(actor.id, Scope(workspace_id), Action.WRITE),), _NOW)
    SQLiteWorkspaceRepository(path).create(Workspace(workspace_id, "Synthetic"))
    work = SQLiteWorkRepository(path)
    work.create_project(ProjectState(Scope(workspace_id, project_id), "Project"), access)
    details = TaskDetails("Synthetic task", criteria=(AcceptanceCriterion("check", "Checked"),))
    work.create_task(scope, details, access)
    work.change_task(scope, TaskChange(1, 0, TaskStatus.READY, details), access)
    current = work.change_task(scope, TaskChange(2, 0, TaskStatus.IN_PROGRESS, details, _LEASE), access)
    checkpoint = work.checkpoint(scope, 3, 1, CheckpointNotes("Before upgrade"), access)
    assert migrate(path) == 10
    assert work.get_task(scope) == current
    assert work.get_checkpoint(scope, checkpoint.id) == checkpoint
    assert _counts(path) == (0, 0, 0, 0)


def _counts(path: Path) -> tuple[int, int, int, int]:
    with transaction(path) as connection:
        row = connection.execute("""
            SELECT (SELECT count(*) FROM command_receipt), (SELECT count(*) FROM command_audit),
                   (SELECT count(*) FROM outbox_event), (SELECT count(*) FROM outbox_delivery)
        """).fetchone()
    assert row is not None
    a, b, c, d = row
    return int(a), int(b), int(c), int(d)


def test_serial_replay_recovery_hash_and_scope_isolation(setup: Setup) -> None:
    s = setup
    service = s.service()
    event = s.event()
    first = service.ingest_event(s.actor, "same", event)
    # Recover a lost response through a separately constructed service.
    s.now += timedelta(seconds=1)
    replay = s.service().ingest_event(s.actor, "same", replace(event, id=new_id(), recorded_at=s.now))
    assert replay == first and replay.status == "committed"
    assert _counts(s.path) == (1, 1, 1, 1)
    with pytest.raises(IdempotencyConflict):
        service.ingest_event(s.actor, "same", replace(event, payload_hash="b" * 64))
    other_actor = service.ingest_event(s.target, "same", event)
    assert other_actor.id != first.id and other_actor.result.outcome == Outcome.REPLAYED
    assert other_actor.result.target_id == first.result.target_id
    assert _counts(s.path) == (2, 2, 1, 1)
    project = Scope(s.scope.workspace_id, new_id())
    service.create_project(s.actor, "same", ProjectState(project, "Synthetic"))
    other_scope = service.ingest_event(s.actor, "same", s.event("other", scope=project))
    other_operation = service.create_artifact(s.actor, "same", Artifact(new_id(), s.scope))
    assert len({first.id, other_actor.id, other_scope.id, other_operation.id}) == 4
    assert canonical_hash({"a": {"z": 1, "b": 2}, "c": 3}) == canonical_hash(
        {"c": 3, "a": {"b": 2, "z": 1}},
    )
    assert canonical_hash({"fence": 1}) != canonical_hash({"fence": 2})


def test_command_race_two_connections(setup: Setup) -> None:
    s = setup
    event = s.event()
    barrier = Barrier(2, timeout=5)

    def write() -> Receipt:
        service = s.service()
        barrier.wait()
        return service.ingest_event(s.actor, "race", event)

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(write), pool.submit(write)
        assert a.result(timeout=10) == b.result(timeout=10)
    assert _counts(s.path) == (1, 1, 1, 1)


def test_authorized_lookup_precedes_disclosure(setup: Setup) -> None:
    s = setup
    service = s.service()
    event = s.event()
    first = service.ingest_event(s.actor, "receipt", event)
    assert service.receipt(s.actor, "receipt", s.scope, Operation.EVENT_INGEST) == first
    assert service.receipt(s.target, "receipt", s.scope, Operation.EVENT_INGEST) is None
    s.grants[s.target.id] = ()
    with pytest.raises(PermissionError):
        service.receipt(s.target, "receipt", s.scope, Operation.EVENT_INGEST)
    s.grants[s.actor.id] = ()
    for key in ("receipt", "no-such-receipt"):
        with pytest.raises(PermissionError, match="denied"):
            service.receipt(s.actor, key, s.scope, Operation.EVENT_INGEST)
        with pytest.raises(PermissionError, match="denied"):
            service.ingest_event(s.actor, key, event)


def test_lock_delay_samples_grants_and_clock_after_writer_lock(setup: Setup) -> None:
    s = setup
    write = Grant(s.actor.id, s.scope, Action.WRITE, expires_at=s.now + timedelta(seconds=1))
    s.grants[s.actor.id] = (write,)
    ready = ThreadEvent()
    entered = ThreadEvent()

    def load(connection: sqlite3.Connection, actor: Actor) -> tuple[Grant, ...]:
        assert connection.in_transaction
        entered.set()
        return s.grants[actor.id]

    service = CommandService(SQLiteCommandExecutor(s.path, s.registry, load, clock=lambda: s.now))
    event = s.event()

    def write_event() -> Receipt:
        ready.set()
        return service.ingest_event(s.actor, "delayed", event)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction(s.path):
            job = pool.submit(write_event)
            assert ready.wait(2)
            assert not entered.wait(0.05)
            s.now += timedelta(seconds=2)
        with pytest.raises(PermissionError, match="denied"):
            job.result(timeout=5)
    assert entered.is_set() and _counts(s.path) == (0, 0, 0, 0)


def test_knowledge_atomicity_metadata_and_immutable_history(setup: Setup) -> None:
    s = setup
    service = s.service()
    source = service.ingest_event(s.actor, "event", s.event()).result.target_id
    content = TypedContent("semantic.fact", 1, '{"subject":"x","predicate":"y","value":"' + _MARKER + '"}')
    proposal = Proposal(new_id(), s.scope, ProposalOperation.CREATE,
                        Candidate(content, (SourceRef("whole", _HASH, event_id=source),)), reason=_MARKER)
    service.submit_knowledge(s.actor, "submit", proposal)
    repo = SQLiteKnowledgeRepository(s.path, s.registry)
    before = _counts(s.path)
    with transaction(s.path) as connection:
        connection.execute("""
            CREATE TRIGGER synthetic_event_failure BEFORE INSERT ON outbox_delivery
            BEGIN SELECT RAISE(ABORT, 'synthetic failure after audit'); END
        """)
    with pytest.raises(sqlite3.IntegrityError, match="synthetic failure"):
        service.review_knowledge(s.actor, "review", s.scope, proposal.id, ReviewChoice.APPROVE)
    pending = repo.get_proposal(proposal.id, s.scope)
    assert pending is not None and pending.status == ProposalStatus.PENDING
    assert _counts(s.path) == before
    with transaction(s.path) as connection:
        assert connection.execute("SELECT count(*) FROM knowledge_asset").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM knowledge_revision").fetchone() == (0,)
        connection.execute("DROP TRIGGER synthetic_event_failure")
    reviewed = service.review_knowledge(s.actor, "review", s.scope, proposal.id, ReviewChoice.APPROVE,
                                        explanation=_MARKER)
    assert reviewed.result.outcome == Outcome.APPROVED and reviewed.result.after_revision == 1
    assert reviewed.result.result_ref is not None and repo.get_current(reviewed.result.result_ref, s.scope, _NOW)
    assert _counts(s.path) == (3, 3, 3, 3)
    with transaction(s.path) as connection:
        for table in ("command_receipt", "command_audit", "outbox_event"):
            assert _MARKER not in repr(connection.execute(f"SELECT * FROM {table}").fetchall())
            for sql in (f"UPDATE {table} SET id = id", f"DELETE FROM {table}",
                        f"INSERT OR REPLACE INTO {table} SELECT * FROM {table}"):
                with pytest.raises(sqlite3.IntegrityError, match="immutable command history"):
                    connection.execute(sql)


def test_handoff_atomicity_changed_request_and_no_duplicate_checkpoint(setup: Setup) -> None:
    s = setup
    service = s.service()
    scope, offer = s.running()
    before = _counts(s.path)
    work = SQLiteWorkRepository(s.path)
    with transaction(s.path) as connection:
        connection.execute("""
            CREATE TRIGGER synthetic_audit_failure BEFORE INSERT ON command_audit
            WHEN NEW.operation = 'handoff.accept'
            BEGIN SELECT RAISE(ABORT, 'synthetic audit failure'); END
        """)
    with pytest.raises(sqlite3.IntegrityError, match="synthetic audit failure"):
        service.accept_handoff(s.target, "accept", scope, offer, _LEASE)
    assert work.get_task(scope, 4) is None and _counts(s.path) == before
    outstanding = work.get_handoff(scope, offer)
    assert outstanding is not None and outstanding.status == HandoffStatus.OFFERED
    with transaction(s.path) as connection:
        assert connection.execute("SELECT count(*) FROM task_checkpoint").fetchone() == (1,)
        connection.execute("DROP TRIGGER synthetic_audit_failure")

    accepted = service.accept_handoff(s.target, "accept", scope, offer, _LEASE)
    assert accepted.result.outcome == Outcome.ACCEPTED
    assert s.service().accept_handoff(s.target, "accept", scope, offer, _LEASE) == accepted
    with pytest.raises(IdempotencyConflict):
        service.accept_handoff(s.target, "accept", scope, offer, _LEASE / 2)
    with pytest.raises(ValueError, match="already accepted"):
        service.accept_handoff(s.target, "new-key", scope, offer, _LEASE)
    current = work.get_task(scope)
    assert current is not None and current.revision == 4 and current.fence == 2
    assert current.owner_id == s.target.id
    assert _counts(s.path) == tuple(count + 1 for count in before)
    with transaction(s.path) as connection:
        assert connection.execute("SELECT count(*) FROM task_checkpoint").fetchone() == (2,)


def test_outbox_retry_expiry_claim_race_and_ack(setup: Setup) -> None:
    s = setup
    receipt = s.service().ingest_event(s.actor, "event", s.event())
    barrier = Barrier(2, timeout=5)

    def claim() -> tuple[int, ...]:
        outbox = SQLiteOutbox(s.path, clock=lambda: s.now)
        barrier.wait()
        return tuple(item.attempt for item in outbox.claim(1, timedelta(seconds=10)))

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(claim), pool.submit(claim)
        assert sorted((first.result(timeout=10), second.result(timeout=10))) == [(), (1,)]
    outbox = SQLiteOutbox(s.path, clock=lambda: s.now)
    assert not outbox.claim(1, _LEASE)
    s.now += timedelta(seconds=10)
    second_delivery, = outbox.claim(1, _LEASE)
    event = second_delivery.event
    assert second_delivery.attempt == 2 and event.receipt_id == receipt.id and event.schema_version == 1
    assert not outbox.acknowledge(event.id, new_id())
    assert outbox.retry(event.id, second_delivery.token)
    assert not outbox.acknowledge(event.id, second_delivery.token)
    assert not outbox.claim(1, _LEASE)
    s.now += timedelta(seconds=4)
    third, = outbox.claim(1, _LEASE)
    assert third.event == event and third.attempt == 3 and third.token != second_delivery.token
    assert outbox.acknowledge(event.id, third.token)
    assert outbox.acknowledge(event.id, third.token)
    assert not outbox.retry(event.id, third.token)
    assert not outbox.claim(1, _LEASE)


def test_remaining_canonical_commands_are_connected(setup: Setup) -> None:
    s = setup
    service = s.service()
    artifact = Artifact(new_id(), s.scope)
    service.create_artifact(s.actor, "artifact", artifact)
    version = ArtifactVersion(new_id(), artifact.id, _HASH, "text/plain", "blob")
    assert service.append_artifact(s.actor, "version", s.scope, version).result.aggregate_id == artifact.id
    scope, offer = s.running()
    assert service.close_handoff(s.target, "reject", scope, offer, HandoffStatus.REJECTED).result.outcome == Outcome.REJECTED
    parent = Scope(scope.workspace_id, scope.project_id)
    project = SQLiteWorkRepository(s.path).get_project(parent)
    assert project is not None
    updated = service.update_project(s.actor, "project-update", replace(project, objective="Updated"))
    assert updated.result.after_revision == 2
    renamed = service.rename_workspace(s.actor, "workspace-update", s.scope.workspace_id, "New name", 1)
    assert renamed.result.after_revision == 2
    new_scope = Scope(new_id())
    other = Actor(new_id(), new_scope.workspace_id, ActorKind.USER)
    s.grants[other.id] = (Grant(other.id, new_scope, Action.WRITE),)
    assert service.create_workspace(other, "workspace-create", Workspace(new_scope.workspace_id, "New")).result.after_revision == 1


def test_handoff_replay_races_in_command_transaction(setup: Setup) -> None:
    s = setup
    scope, offer = s.running()
    before = _counts(s.path)
    barrier = Barrier(2, timeout=5)

    def accept() -> Receipt:
        service = s.service()
        barrier.wait()
        return service.accept_handoff(s.target, "race-accept", scope, offer, _LEASE)

    with ThreadPoolExecutor(max_workers=2) as pool:
        one, two = pool.submit(accept), pool.submit(accept)
        assert one.result(timeout=10) == two.result(timeout=10)
    assert _counts(s.path) == tuple(count + 1 for count in before)
    with transaction(s.path) as connection:
        assert connection.execute("SELECT count(*) FROM task_checkpoint").fetchone() == (2,)
