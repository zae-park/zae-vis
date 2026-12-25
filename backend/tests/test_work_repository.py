import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Barrier
from uuid import UUID

import pytest

from zaevis.domain.core import Action, Actor, ActorKind, Grant, Scope, new_id
from zaevis.domain.evidence import Artifact, ArtifactVersion, Event, SourceRef
from zaevis.domain.knowledge import (
    Candidate,
    Proposal,
    ProposalOperation,
    ReviewChoice,
    TypedContent,
)
from zaevis.domain.registry import BUILTIN_TYPES, Registry
from zaevis.domain.work import (
    AcceptanceCriterion,
    CheckpointNotes,
    DecisionRef,
    Handoff,
    HandoffStatus,
    ProjectState,
    ProjectStatus,
    Result,
    TaskDetails,
    TaskState,
    TaskStatus,
)
from zaevis.infrastructure.evidence import SQLiteEvidenceRepository
from zaevis.infrastructure.knowledge import SQLiteKnowledgeRepository
from zaevis.infrastructure.managed_files import ManagedFiles
from zaevis.infrastructure.schema import JsonSchemaValidator
from zaevis.infrastructure.sqlite import MIGRATIONS, migrate, transaction
from zaevis.infrastructure.work import SQLiteWorkRepository
from zaevis.ports.work import TaskChange, WorkAccess, WorkRepository

_NOW = datetime(2026, 11, 30, tzinfo=UTC)
_LEASE = timedelta(minutes=30)
_HASH = sha256(b"synthetic").hexdigest()


@dataclass
class Setup:
    path: Path
    repo: WorkRepository
    scope: Scope
    other_project: Scope
    foreign_project: Scope
    owner: WorkAccess
    target: WorkAccess
    outsider: WorkAccess
    details: TaskDetails

    def change(
        self, task: TaskState, status: TaskStatus, *, details: TaskDetails | None = None,
        actor: WorkAccess | None = None, lease: timedelta | None = None,
    ) -> TaskState:
        return self.repo.change_task(task.scope, TaskChange(
            task.revision, task.fence, status, details or task.details, lease,
        ), actor or self.owner)

    def running(self) -> TaskState:
        task = self.repo.create_task(self.scope, self.details, self.owner)
        ready = self.change(task, TaskStatus.READY)
        return self.change(ready, TaskStatus.IN_PROGRESS, lease=_LEASE)

    def offered(self, task: TaskState) -> Handoff:
        point = self.repo.checkpoint(task.scope, task.revision, task.fence,
                                     CheckpointNotes("Synthetic progress"), self.owner)
        return self.repo.offer(task.scope, point.id, task.revision, task.fence,
                               self.target.principal, _NOW + timedelta(minutes=10), self.owner)

    def artifact(self, scope: Scope) -> UUID:
        evidence = SQLiteEvidenceRepository(self.path)
        artifact = Artifact(new_id(), scope)
        evidence.create_artifact(artifact)
        storage = ManagedFiles(self.path.parent).publish(BytesIO(b"synthetic"), _HASH)
        version = ArtifactVersion(new_id(), artifact.id, _HASH, "text/plain", storage)
        evidence.append_version(version, scope)
        return version.id


@pytest.fixture
def setup(tmp_path: Path) -> Setup:
    path = tmp_path / "work.db"
    migrate(path, MIGRATIONS[:4])
    workspace, foreign_workspace = new_id(), new_id()
    with transaction(path) as connection:
        connection.executemany("INSERT INTO workspace VALUES (?, ?, 1)", (
            (str(workspace), "Synthetic"), (str(foreign_workspace), "Other"),
        ))
        prior = connection.execute(
            "SELECT version, checksum FROM schema_migration ORDER BY version"
        ).fetchall()
    assert migrate(path) == len(MIGRATIONS)
    with transaction(path) as connection:
        assert connection.execute(
            "SELECT version, checksum FROM schema_migration WHERE version <= 4 ORDER BY version"
        ).fetchall() == prior
    repo = SQLiteWorkRepository(path)
    project = Scope(workspace, new_id())
    other = Scope(workspace, new_id())
    foreign = Scope(foreign_workspace, new_id())

    def access(ws: UUID) -> WorkAccess:
        actor = Actor(new_id(), ws, ActorKind.USER)
        return WorkAccess(actor, (
            Grant(actor.id, Scope(ws), Action.WRITE),
            Grant(actor.id, Scope(ws), Action.READ),
        ), _NOW)

    owner, target, outsider = access(workspace), access(workspace), access(workspace)
    for scope, actor in ((project, owner), (other, owner), (foreign, access(foreign_workspace))):
        assert repo.create_project(ProjectState(scope, "Synthetic objective"), actor).revision == 1
    return Setup(path, repo, Scope(workspace, project.project_id, new_id()), other, foreign,
                 owner, target, outsider, TaskDetails("Synthetic task", criteria=(
                     AcceptanceCriterion("unit", "Unit checks pass"),
                 )))


def test_project_cas_and_task_transitions(setup: Setup) -> None:
    s = setup
    project = Scope(s.scope.workspace_id, s.scope.project_id)
    original = s.repo.get_project(project)
    assert original is not None
    assert s.repo.update_project(replace(original, objective="Updated"), s.owner).revision == 2
    with pytest.raises(ValueError, match="stale"):
        s.repo.update_project(original, s.owner)
    task = s.repo.create_task(s.scope, s.details, s.owner)
    with pytest.raises(ValueError, match="invalid task transition"):
        s.change(task, TaskStatus.IN_PROGRESS, lease=_LEASE)
    ready = s.change(task, TaskStatus.READY)
    working = s.change(ready, TaskStatus.IN_PROGRESS, lease=_LEASE)
    assert working.owner_id == s.owner.principal.id and working.fence == 1
    with pytest.raises(ValueError, match="stale task revision"):
        s.change(ready, TaskStatus.CANCELLED)
    with pytest.raises(PermissionError, match="current task owner"):
        s.change(working, TaskStatus.CANCELLED, actor=s.outsider)
    with pytest.raises(PermissionError, match="denied"):
        s.change(working, TaskStatus.CANCELLED, actor=replace(s.owner, grants=()))
    with pytest.raises(ValueError, match="stale fencing token"):
        s.change(replace(working, fence=5), TaskStatus.CANCELLED)
    with pytest.raises(PermissionError, match="lease expired"):
        s.change(working, TaskStatus.CANCELLED, actor=replace(s.owner, now=_NOW + _LEASE))
    assert s.repo.get_task(s.scope) == working
    blocked = s.change(working, TaskStatus.BLOCKED,
                       details=replace(s.details, blockers=("Synthetic blocker",)))
    ready = s.change(blocked, TaskStatus.READY, details=s.details)
    working = s.change(ready, TaskStatus.IN_PROGRESS, lease=_LEASE)
    assert working.fence == 2
    for result in (Result.FAILED, Result.NOT_RUN):
        details = replace(s.details, criteria=(replace(s.details.criteria[0], result=result),))
        with pytest.raises(ValueError, match="all criteria passed"):
            s.change(working, TaskStatus.COMPLETED, details=details)
    artifact = s.artifact(project)
    passed = replace(s.details.criteria[0], result=Result.PASSED, evidence=(artifact,))
    completed = s.change(working, TaskStatus.COMPLETED, details=replace(s.details, criteria=(passed,)))
    assert completed.owner_id is None and completed.status == TaskStatus.COMPLETED
    with pytest.raises(ValueError, match="invalid task transition"):
        s.change(completed, TaskStatus.READY)
    assert s.repo.get_task(s.scope, 1) == task
    assert s.repo.update_project(replace(original, revision=2, status=ProjectStatus.ARCHIVED),
                                 s.owner).status == ProjectStatus.ARCHIVED


def test_checkpoint_revision_and_parent_scope(setup: Setup) -> None:
    s = setup
    task = s.running()
    notes = CheckpointNotes("Historical")
    with pytest.raises(ValueError, match="does not exist"):
        s.repo.checkpoint(s.scope, task.revision + 1, task.fence, notes, s.owner)
    point = s.repo.checkpoint(s.scope, 1, task.fence, notes, s.owner)
    assert point.task.status == TaskStatus.PROPOSED and s.repo.get_task(s.scope) == task
    with pytest.raises(ValueError, match="current revision"):
        s.repo.offer(s.scope, point.id, task.revision, task.fence,
                     s.target.principal, _NOW + timedelta(minutes=2), s.owner)
    for project in (s.other_project, s.foreign_project):
        wrong = Scope(project.workspace_id, project.project_id, s.scope.task_id)
        assert s.repo.get_task(wrong) is None
        assert s.repo.get_checkpoint(wrong, point.id) is None
        with pytest.raises(PermissionError, match="unavailable"):
            s.repo.checkpoint(s.scope, task.revision, task.fence,
                              replace(notes, artifacts=(s.artifact(project),)), s.owner)
    with transaction(s.path) as connection:
        for sql in (
            "UPDATE task_checkpoint SET notes = '{}'",
            "DELETE FROM task_checkpoint",
            "INSERT OR REPLACE INTO task_checkpoint SELECT * FROM task_checkpoint",
            "UPDATE task_revision SET fence = 500",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(sql)
    evidence = SQLiteEvidenceRepository(s.path)
    event = evidence.ingest_event(Event(new_id(), Scope(s.scope.workspace_id),
                                        "synthetic", "event", "note", _NOW, _NOW, "blob", _HASH))
    assert evidence.get_event(event.id, s.scope) == event
    with pytest.raises(ValueError, match="missing evidence scope parent"):
        evidence.get_event(event.id, Scope(s.scope.workspace_id, s.other_project.project_id,
                                           s.scope.task_id))


def test_checkpoint_decisions_are_revisioned_and_scoped(setup: Setup) -> None:
    s = setup
    task = s.running()
    evidence = SQLiteEvidenceRepository(s.path)
    scope = Scope(s.scope.workspace_id)
    event = evidence.ingest_event(Event(
        new_id(), scope, "synthetic", "decision", "note", _NOW, _NOW,
        ManagedFiles(s.path.parent).publish(BytesIO(b"synthetic"), _HASH), _HASH,
    ))
    knowledge = SQLiteKnowledgeRepository(s.path, Registry(JsonSchemaValidator(), BUILTIN_TYPES))
    actor = s.owner.principal
    grants = (*s.owner.grants, Grant(actor.id, scope, Action.PROPOSE),
              Grant(actor.id, scope, Action.APPROVE_KNOWLEDGE))
    content = TypedContent("project.decision", 1, """
        {"topic":"test","decision":"synthetic","rationale":"test","decision_status":"accepted"}
    """)
    candidate = Candidate(content, (SourceRef("whole", _HASH, event_id=event.id),))
    own_project = Scope(s.scope.workspace_id, s.scope.project_id)
    refs: list[DecisionRef] = []
    for target in (own_project, s.other_project):
        proposal = Proposal(new_id(), target, ProposalOperation.CREATE, candidate)
        knowledge.submit(proposal, actor, grants, _NOW)
        result = knowledge.decide(proposal.id, ReviewChoice.APPROVE, actor, grants, _NOW)
        assert result.approved_asset_id is not None
        refs.append(DecisionRef(result.approved_asset_id, 1))
    assert knowledge.get_current(refs[0].asset_id, s.scope, _NOW) is not None
    notes = CheckpointNotes("Decisions", decisions=(refs[0],))
    assert s.repo.checkpoint(s.scope, task.revision, task.fence, notes, s.owner).notes == notes
    with pytest.raises(PermissionError, match="decision outside"):
        s.repo.checkpoint(s.scope, task.revision, task.fence,
                          replace(notes, decisions=(refs[1],)), s.owner)
    with pytest.raises(ValueError, match="decision revision"):
        s.repo.checkpoint(s.scope, task.revision, task.fence,
                          replace(notes, decisions=(replace(refs[0], revision=9),)), s.owner)


def test_handoff_replay_expiry_stale_and_ownership(setup: Setup) -> None:
    s = setup
    task = s.running()
    offer = s.offered(task)
    wrong_scope = Scope(s.scope.workspace_id, s.other_project.project_id, s.scope.task_id)
    with pytest.raises(ValueError, match="handoff unavailable in scope"):
        s.repo.accept(wrong_scope, offer.id, _LEASE, s.target)
    foreign = replace(s.target.principal, workspace_id=s.foreign_project.workspace_id)
    with pytest.raises(PermissionError, match="workspace principal"):
        s.repo.offer(s.scope, offer.checkpoint_id, task.revision, task.fence,
                     foreign, offer.expires_at, s.owner)
    with pytest.raises(PermissionError, match="handoff target"):
        s.repo.accept(s.scope, offer.id, _LEASE, s.outsider)
    with pytest.raises(PermissionError, match="denied"):
        s.repo.accept(s.scope, offer.id, _LEASE, replace(s.target, grants=()))
    expired = s.repo.accept(s.scope, offer.id, _LEASE, replace(s.target, now=offer.expires_at))
    assert expired.status == HandoffStatus.EXPIRED and s.repo.get_task(s.scope) == task
    rejected = s.offered(task)
    assert s.repo.close_offer(s.scope, rejected.id, HandoffStatus.REJECTED,
                              s.target).status == HandoffStatus.REJECTED
    revoked = s.offered(task)
    assert s.repo.close_offer(s.scope, revoked.id, HandoffStatus.REVOKED,
                              s.owner).status == HandoffStatus.REVOKED
    stale = s.offered(task)
    updated = s.change(task, TaskStatus.IN_PROGRESS)
    with pytest.raises(ValueError, match="stale task revision"):
        s.repo.accept(s.scope, stale.id, _LEASE, s.target)
    offer = s.offered(updated)
    accepted = s.repo.accept(s.scope, offer.id, _LEASE, s.target)
    new = s.repo.get_task(s.scope)
    assert new is not None and new.owner_id == s.target.principal.id
    assert new.revision == updated.revision + 1 and new.fence == updated.fence + 1
    assert new.lease_until == _NOW + _LEASE
    assert accepted.accepted_checkpoint_id is not None
    after = s.repo.get_checkpoint(s.scope, accepted.accepted_checkpoint_id)
    assert after is not None and after.task == new and after.created_by == s.target.principal.id
    with pytest.raises(ValueError, match="stale task revision"):
        s.change(updated, TaskStatus.IN_PROGRESS)
    with pytest.raises(PermissionError, match="current task owner"):
        s.change(new, TaskStatus.IN_PROGRESS)
    assert s.repo.accept(s.scope, offer.id, timedelta(minutes=1), s.target) == accepted
    assert s.repo.get_task(s.scope) == new


@pytest.mark.parametrize("same_offer", [True, False])
def test_two_connection_handoff_race(setup: Setup, same_offer: bool) -> None:
    s = setup
    task = s.running()
    first = s.offered(task)
    second = first if same_offer else s.offered(task)
    barrier = Barrier(2, timeout=5)

    def accept(offer: Handoff) -> Handoff | str:
        repo = SQLiteWorkRepository(s.path)
        barrier.wait()
        try:
            return repo.accept(s.scope, offer.id, _LEASE, s.target)
        except ValueError as error:
            return str(error)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_result = pool.submit(accept, first)
        second_result = pool.submit(accept, second)
        outcomes = (first_result.result(timeout=10), second_result.result(timeout=10))
    success = [outcome for outcome in outcomes if isinstance(outcome, Handoff)]
    if same_offer:
        assert len(success) == 2 and success[0] == success[1]
    else:
        assert len(success) == 1 and "stale task revision" in outcomes
    state = s.repo.get_task(s.scope)
    assert state is not None and state.fence == task.fence + 1 and state.revision == task.revision + 1


def test_handoff_commit_failure_rolls_back_all_changes(setup: Setup) -> None:
    s = setup
    task = s.running()
    offer = s.offered(task)
    with transaction(s.path) as connection:
        connection.execute("""
            CREATE TRIGGER synthetic_handoff_failure BEFORE UPDATE ON task_handoff
            BEGIN SELECT RAISE(ABORT, 'synthetic handoff failure'); END
        """)
    with pytest.raises(sqlite3.IntegrityError, match="synthetic handoff failure"):
        s.repo.accept(s.scope, offer.id, _LEASE, s.target)
    assert s.repo.get_task(s.scope) == task
    assert s.repo.get_task(s.scope, task.revision + 1) is None
    assert s.repo.get_handoff(s.scope, offer.id) == offer
    with transaction(s.path) as connection:
        assert connection.execute("SELECT count(*) FROM task_checkpoint").fetchone() == (1,)
        connection.execute("DROP TRIGGER synthetic_handoff_failure")
    assert s.repo.accept(s.scope, offer.id, _LEASE, s.target).status == HandoffStatus.ACCEPTED
