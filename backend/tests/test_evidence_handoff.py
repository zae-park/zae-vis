import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Event
from uuid import UUID, uuid4

import pytest
from test_command_service import Setup
from test_current_evidence import details

from zaevis.domain.core import Action, Grant, Scope
from zaevis.domain.evidence import (
    Artifact,
    ArtifactVersion,
    SourceDisposition,
    SourceRef,
    SourceTarget,
)
from zaevis.domain.work import CheckpointNotes, ProjectState, TaskStatus
from zaevis.infrastructure.evidence import SQLiteEvidenceRepository
from zaevis.infrastructure.managed_files import ManagedFiles, managed_path
from zaevis.infrastructure.sqlite import transaction
from zaevis.infrastructure.work import SQLiteWorkRepository
from zaevis.ports.work import TaskChange

pytest_plugins = ("test_command_service",)
LEASE = timedelta(minutes=10)


def dump(path: Path) -> tuple[str, ...]:
    with closing(sqlite3.connect(path)) as db:
        return tuple(db.iterdump())


def register(
    s: Setup, scope: Scope, data: bytes, parents: tuple[SourceRef, ...] = ()
) -> ArtifactVersion:
    artifact = Artifact(uuid4(), scope)
    digest = sha256(data).hexdigest()
    storage = ManagedFiles(s.path.parent).publish(BytesIO(data), digest)
    v = ArtifactVersion(
        uuid4(),
        artifact.id,
        digest,
        "application/json" if parents else "text/plain",
        storage,
        parents,
    )
    service = s.service()
    service.create_artifact(s.actor, str(artifact.id), artifact)
    service.append_artifact(s.actor, str(v.id), scope, v)
    return v


def prepare(s: Setup) -> tuple[Scope, ArtifactVersion, ArtifactVersion]:
    project = Scope(s.scope.workspace_id, uuid4())
    t = Scope(project.workspace_id, project.project_id, uuid4())
    service = s.service()
    service.create_project(s.actor, "project", ProjectState(project, "수량 검토"))
    doc = register(s, s.scope, "보고서 수량 5".encode())
    proof = register(
        s,
        project,
        b'{"count":5}',
        (SourceRef("whole", doc.digest, artifact_version_id=doc.id),),
    )
    d = details(proof.id)
    service.create_task(s.actor, "task", t, d)
    service.change_task(s.actor, "ready", t, TaskChange(1, 0, TaskStatus.READY, d))
    service.change_task(
        s.actor, "run", t, TaskChange(2, 0, TaskStatus.IN_PROGRESS, d, LEASE)
    )
    return t, doc, proof


@pytest.mark.parametrize(
    "case", ["finish", "accept", "read", "damage", "withdraw", "rollback"]
)
def test_transfer(setup: Setup, case: str) -> None:
    s = setup
    t, doc, proof = prepare(s)
    cmd = s.service()
    cp = cmd.checkpoint(
        s.actor,
        "cp",
        t,
        3,
        1,
        CheckpointNotes("수량 확인", artifacts=(doc.id, proof.id)),
    )

    def offer() -> UUID:
        return cmd.offer_handoff(
            s.actor,
            "offer",
            t,
            cp.result.target_id,
            3,
            1,
            s.target,
            s.now + timedelta(minutes=5),
        ).result.target_id

    file = s.path.parent / managed_path(doc.digest)
    file.write_bytes(b"x")
    before = dump(s.path)
    with pytest.raises(PermissionError):
        offer()
    with pytest.raises(PermissionError):
        cmd.checkpoint(s.actor, "bad", t, 3, 1, CheckpointNotes("invalid"))
    assert dump(s.path) == before
    file.write_bytes("보고서 수량 5".encode())
    oid = offer()
    if case == "read":
        s.grants[s.target.id] = (
            Grant(s.target.id, s.scope, Action.WRITE),
            Grant(s.target.id, Scope(t.workspace_id, t.project_id), Action.READ),
        )
    elif case == "damage":
        file.write_bytes(b"x")
    elif case == "withdraw":
        s.grants[s.actor.id] += (Grant(s.actor.id, s.scope, Action.MANAGE_EVIDENCE),)
        cmd.change_source(
            s.actor,
            "withdraw",
            s.scope,
            SourceDisposition(SourceTarget(artifact_version_id=doc.id)),
        )
    elif case == "rollback":
        with transaction(s.path) as db:
            db.execute(
                "CREATE TRIGGER stop BEFORE INSERT ON outbox_event BEGIN SELECT RAISE(ABORT,'injected'); END"
            )
    if case not in ("accept", "finish"):
        before = dump(s.path)
        with pytest.raises(
            sqlite3.IntegrityError if case == "rollback" else PermissionError
        ):
            s.service().accept_handoff(s.target, "accept", t, oid, LEASE)
        assert dump(s.path) == before
        return
    accepted = cmd.accept_handoff(s.target, "accept", t, oid, LEASE)
    if case == "finish":
        cmd.change_task(
            s.target,
            "finish",
            t,
            TaskChange(4, 2, TaskStatus.COMPLETED, details(proof.id)),
        )
        repo = SQLiteWorkRepository(s.path)
        latest = repo.get_task(t)
        assert (
            latest
            and latest.status == TaskStatus.COMPLETED
            and latest.details == details(proof.id)
        )
        return
    file.write_bytes(b"x")
    before = dump(s.path)
    assert s.service().accept_handoff(s.target, "accept", t, oid, LEASE) == accepted
    with pytest.raises(PermissionError):
        cmd.change_task(
            s.target,
            "finish",
            t,
            TaskChange(4, 2, TaskStatus.COMPLETED, details(proof.id)),
        )
    assert dump(s.path) == before
    replacement = register(s, s.scope, b"corrected report")
    cmd.change_task(
        s.target,
        "finish",
        t,
        TaskChange(4, 2, TaskStatus.COMPLETED, details(replacement.id)),
    )
    repo = SQLiteWorkRepository(s.path)
    historical = repo.get_checkpoint(t, cp.result.target_id)
    assert historical and historical.notes.artifacts == (doc.id, proof.id)
    latest = repo.get_task(t)
    assert (
        latest
        and latest.status == TaskStatus.COMPLETED
        and latest.details == details(replacement.id)
    )


def test_concurrent_withdrawal(setup: Setup) -> None:
    s = setup
    t, doc, proof = prepare(s)
    started = Event()

    def finish() -> None:
        started.set()
        s.service().change_task(
            s.actor,
            "finish",
            t,
            TaskChange(3, 1, TaskStatus.COMPLETED, details(proof.id)),
        )

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction(s.path) as db:
            pending = pool.submit(finish)
            assert started.wait(2)
            SQLiteEvidenceRepository(s.path, connection=db).change_source(
                s.scope,
                SourceDisposition(SourceTarget(artifact_version_id=doc.id)),
                s.actor,
                (
                    *s.grants[s.actor.id],
                    Grant(s.actor.id, s.scope, Action.MANAGE_EVIDENCE),
                ),
                s.now,
            )
        with pytest.raises(PermissionError):
            pending.result(timeout=5)
    with pytest.raises(PermissionError):
        finish()


def test_missing_parent_blocks_finish(setup: Setup) -> None:
    s = setup
    t, doc, _ = prepare(s)
    other = register(s, s.scope, b"second")
    combo = register(
        s,
        s.scope,
        b"combined",
        tuple(
            SourceRef("whole", v.digest, artifact_version_id=v.id) for v in (doc, other)
        ),
    )
    (s.path.parent / managed_path(doc.digest)).write_bytes(b"damaged")
    with transaction(s.path) as db:
        triggers = db.execute(
            "SELECT name,sql FROM sqlite_master WHERE type='trigger' AND tbl_name='artifact_version_source'"
        ).fetchall()
        for name, _ in triggers:
            db.execute(f"DROP TRIGGER {name}")
        db.execute(
            "DELETE FROM artifact_version_source WHERE version_id=? AND position=0",
            (str(combo.id),),
        )
        for _, sql in triggers:
            db.execute(sql)
    before = dump(s.path)
    with pytest.raises(PermissionError):
        s.service().change_task(
            s.actor,
            "finish",
            t,
            TaskChange(3, 1, TaskStatus.COMPLETED, details(combo.id)),
        )
    assert dump(s.path) == before
