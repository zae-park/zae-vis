"""Synthetic operational databases, no user files or credentials."""

import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event as Signal
from typing import cast
from uuid import UUID, uuid4

import pytest

from zaevis.application.commands import CommandService
from zaevis.domain.command import (
    CollectorOperation,
    CommandEnvelope,
    CommandResult,
    Operation,
    canonical_hash,
)
from zaevis.domain.core import Action, Actor, ActorKind, Grant, Scope
from zaevis.domain.evidence import Event, SourceDisposition, SourceStatus, SourceTarget
from zaevis.domain.registry import BUILTIN_TYPES, Registry
from zaevis.infrastructure.backup import BackupService
from zaevis.infrastructure.collector import Applied, Collector, Preview
from zaevis.infrastructure.collector_auth import RIGHTS, Operator, Right, Session
from zaevis.infrastructure.collector_input import Fault, Input, digest, pick
from zaevis.infrastructure.command import SQLiteCommandExecutor, SQLiteOutbox
from zaevis.infrastructure.evidence import SQLiteEvidenceRepository
from zaevis.infrastructure.managed_files import DATABASE_FILE, managed_path
from zaevis.infrastructure.schema import JsonSchemaValidator
from zaevis.infrastructure.settings import initialize_runtime
from zaevis.infrastructure.sqlite import MIGRATIONS, transaction
from zaevis.ports.collector import Retention, Target
from zaevis.ports.work import WorkAccess

NOW = datetime(2030, 1, 1, tzinfo=UTC)
END = NOW + timedelta(days=1)
T = Target(workspace=UUID(int=1), project=UUID(int=2))
S = Scope(T.workspace, T.project)
USER = Actor(UUID(int=3), T.workspace, ActorKind.USER)
AUTH = Session(
    USER,
    tuple(Grant(USER.id, s, Action.READ) for s in (Scope(T.workspace), S)),
    UUID(int=4),
)
BODY = "선택".encode()


class Runtime:
    def __init__(self, root: Path, producer: UUID | None = None):
        self.path = root / DATABASE_FILE
        self.op = Operator(self.path)
        self.auth = AUTH
        self.now = NOW
        self.service = Collector(self.path, lambda: self.auth, clock=lambda: self.now)
        if producer is None:
            root.mkdir()
            initialize_runtime(self.path)
            with transaction(self.path) as db:
                db.execute(
                    "INSERT INTO workspace VALUES(?,'fixture',1)", (str(T.workspace),)
                )
                db.execute(
                    "INSERT INTO project VALUES(?,?,'fixture')",
                    (str(T.workspace), str(T.project)),
                )
            self.op.grant(T, AUTH, RIGHTS, END)
            self.op.policy(T)
            producer = self.op.issue(T, USER.id)
        self.producer = producer

    def approved(self, key: str = "key", *, exclude: bool = False) -> Preview:
        p = self.service.prepare(T, self.producer, (Input(BODY),), exclude=exclude)
        self.service.approve(
            T, p.token, p.plan_hash, key, consent=True, sensitive_reviewed=True
        )
        return p

    def apply(self, p: Preview, key: str = "key") -> Applied:
        return self.service.apply(T, p.token, p.plan_hash, key)

    def dump(self) -> list[str]:
        with transaction(self.path) as db:
            return list(db.iterdump())


@pytest.fixture
def r(tmp_path: Path) -> Runtime:
    return Runtime(tmp_path.resolve() / "live")


def test_atomic(r: Runtime, tmp_path: Path) -> None:
    assert (
        canonical_hash([(m.version, m.checksum) for m in MIGRATIONS[:11]])
        == "a9415953ecaead58717a38faf084b136ac1cc17b362f4ee82ac1cdd8d08677b5"
    )
    before = r.dump()
    raw = b"nonpublic" + BODY + b"tail"
    p = r.service.prepare(
        T, r.producer, (Input(raw, "text/markdown"),), start=9, end=15
    )
    assert p.text == "선택" and p.digest == digest(BODY)
    assert r.dump() == before and not (r.path.parent / "objects").exists()
    with pytest.raises(Fault):
        r.apply(p)
    r.service.approve(
        T, p.token, p.plan_hash, "key", consent=True, sensitive_reviewed=True
    )
    out = r.apply(p)
    assert r.apply(p) == out and out.disposition == "collect"
    assert (
        "nonpublic" not in str(r.dump())
        and (r.path.parent / managed_path(p.digest)).read_bytes() == BODY
    )
    with transaction(r.path) as db:
        for table in (
            "event",
            "artifact",
            "artifact_version",
            "artifact_version_source",
            "command_receipt",
            "command_audit",
            "outbox_event",
            "outbox_delivery",
            "collector_effect",
            "collector_apply_result",
        ):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (1,)
        assert db.execute(
            "SELECT input_digest,start,end,selected,reported_at FROM collector_effect"
        ).fetchone() == (digest(raw), 9, 15, p.digest, None)
        assert db.execute(
            "SELECT event_id,locator,observed_hash FROM artifact_version_source"
        ).fetchone() == (str(out.receipt.result.target_id), "whole", p.digest)
    backup = BackupService(r.path.parent)
    dest = tmp_path / "backup"
    replica = tmp_path / "restore"
    assert backup.backup(dest) == backup.restore(dest, replica)
    for root in (dest, replica):
        copy = Runtime(root, r.producer)
        with pytest.raises(Fault):
            copy.service.receipt(T, "key")
        with pytest.raises(Fault):
            copy.apply(p)
        with pytest.raises(PermissionError):
            SQLiteOutbox(copy.path)


def test_duplicate(r: Runtime) -> None:
    first = r.approved()
    stale = r.approved("stale")
    a = r.apply(first)
    with pytest.raises(Fault, match="CONFLICT"):
        r.apply(stale, "stale")
    second = r.approved("other")
    assert second.disposition == "duplicate"
    with pytest.raises(Fault, match="CONFLICT"):
        r.apply(second)
    b = r.apply(second, "other")
    assert (
        b.proof == a.proof
        and b.receipt.id != a.receipt.id
        and b.disposition == "replayed"
    )
    skipped = r.apply(r.approved("skip", exclude=True), "skip")
    assert skipped.disposition == "skipped" and skipped.proof.operation == "skip"
    with transaction(r.path) as db:
        assert db.execute("SELECT count(*) FROM command_receipt").fetchone() == (3,)
        assert db.execute("SELECT count(*) FROM outbox_event").fetchone() == (1,)
    with pytest.raises(Fault, match="CONFLICT"):
        r.service.prepare(T, r.producer, (Input(b"changed"),))
    (r.path.parent / managed_path(first.digest)).write_bytes(b"corrupt")
    with pytest.raises(Fault):
        r.approved("corrupt")
    assert r.service.receipt(T, "key") == a


def executor(r: Runtime) -> SQLiteCommandExecutor:
    return SQLiteCommandExecutor(
        r.path,
        Registry(JsonSchemaValidator(), BUILTIN_TYPES),
        lambda _, a: tuple(Grant(a.id, S, x) for x in Action) + AUTH.grants,
        clock=lambda: NOW,
    )


def test_general_command(r: Runtime) -> None:
    ex = executor(r)
    cmd = CommandEnvelope("x", S, CollectorOperation.APPLY, digest(BODY))
    with pytest.raises(PermissionError):
        ex.execute(USER, cmd, lambda _: CommandResult(uuid4()))
    with pytest.raises(PermissionError):
        ex.lookup(USER, S, cast(Operation, CollectorOperation.APPLY), "x")
    for source in ("collector:x", " ColLector:X\t"):
        with pytest.raises(ValueError):
            CommandService(ex).ingest_event(
                USER,
                "x",
                Event(
                    uuid4(), S, source, "x", "note", NOW, NOW, "opaque", digest(BODY)
                ),
            )


@pytest.mark.parametrize("retention", ["redacted", "report-only"])
def test_protected(r: Runtime, tmp_path: Path, retention: Retention) -> None:
    from zaevis.infrastructure.manual_package import ManualPackageService

    p = r.service.prepare(
        T,
        r.producer,
        (Input(BODY),),
        retention=retention,
        source_digest=digest(b"external") if retention == "redacted" else None,
    )
    r.service.approve(
        T, p.token, p.plan_hash, "key", consent=True, sensitive_reviewed=True
    )
    result = r.apply(p).receipt.result
    repo = SQLiteEvidenceRepository(r.path)
    assert result.result_ref
    for ref in (
        SourceTarget(event_id=result.target_id),
        SourceTarget(artifact_version_id=result.result_ref),
    ):
        with pytest.raises(PermissionError):
            repo.verify_current(S, (ref,), WorkAccess(USER, AUTH.grants, NOW))
    with pytest.raises(ValueError, match="redaction-protected"):
        ManualPackageService(r.path.parent, executor(r)).export(
            USER,
            S,
            tmp_path / "bundle",
            events=(result.target_id,),
            versions=(result.result_ref,),
        )
    assert not (tmp_path / "bundle").exists()
    event = repo.get_event(result.target_id, S)
    assert event and event.redaction
    with pytest.raises(ValueError):
        CommandService(executor(r)).ingest_event(
            USER, "relabel", replace(event, source_instance="manual", redaction=None)
        )


def test_withdraw(r: Runtime) -> None:
    out = r.apply(r.approved())
    repo = SQLiteEvidenceRepository(r.path)
    ref = SourceTarget(event_id=out.receipt.result.target_id)
    repo.change_source(
        S,
        SourceDisposition(ref),
        USER,
        (*AUTH.grants, Grant(USER.id, S, Action.MANAGE_EVIDENCE)),
        NOW,
    )
    assert repo.current_status(ref, S) == SourceStatus.RETRACTED
    with pytest.raises(Fault):
        r.approved("again")
    assert r.service.receipt(T, "key") == out


@pytest.mark.parametrize(
    "bad",
    [
        b"",
        b"\xff",
        b"\0",
        b"abc\x01",
        b"password: hidden",
        b"-----BEGIN RSA PRIVATE KEY-----",
        b"zae_agent_fixture",
        b"Bearer synthetic",
        b"sk-012345678901",
        b"PK\x03\x04",
        b"%PDF-1",
        b"https://example.invalid",
        b'{"x":1,"x":NaN}',
        b"x" * 65537,
        b"x" * 1048577,
    ],
    ids=lambda x: digest(x)[:8],
)
def test_invalid(r: Runtime, bad: bytes) -> None:
    with pytest.raises(Fault) as error:
        r.service.prepare(T, r.producer, (Input(bad),))
    assert str(error.value) in {"LIMIT", "INVALID", "UNSUPPORTED"}
    assert not (r.path.parent / "objects").exists()


def test_ranges(r: Runtime) -> None:
    for start, end in ((-1, 2), (2, 3), (0, 2), (0, 10), (1, 1)):
        with pytest.raises(Fault):
            r.service.prepare(T, r.producer, (Input(BODY),), start=start, end=end)
    with pytest.raises(Fault, match="UNSUPPORTED"):
        r.service.prepare(T, r.producer, (Input(BODY), Input(BODY)))
    p = r.service.prepare(T, r.producer, (Input(b"\xef\xbb\xbfhello\r\n"),))
    assert p.text == "\ufeffhello\r\n" and p.text not in repr(p)


def test_picker(r: Runtime, tmp_path: Path) -> None:
    for name in (
        "../outside.txt",
        "/outside.txt",
        "\\\\server\\data.txt",
        "fixture.pdf",
        "fixture.json",
        "nested/a.md",
    ):
        with pytest.raises(Fault):
            pick(tmp_path, name)
    f = tmp_path / "fixture.md"
    f.write_bytes(BODY)
    if os.name != "posix":
        with pytest.raises(Fault):
            pick(tmp_path, f.name)
        return
    (tmp_path / "linked.txt").symlink_to(f)
    os.mkfifo(tmp_path / "pipe.txt")
    for name in ("linked.txt", "pipe.txt"):
        with pytest.raises(Fault):
            pick(tmp_path, name)
    selected = pick(tmp_path, f.name)
    f.write_bytes(b"changed")
    p = r.service.prepare(T, r.producer, (selected,))
    assert p.digest == digest(BODY)


def test_stage(r: Runtime) -> None:
    p = r.service.prepare(T, r.producer, (Input(BODY),))
    for consent, reviewed, h in (
        (False, True, p.plan_hash),
        (True, False, p.plan_hash),
        (True, True, digest(b"x")),
    ):
        with pytest.raises(Fault):
            r.service.approve(
                T, p.token, h, "key", consent=consent, sensitive_reviewed=reviewed
            )
    r.service.cancel(T, p.token)
    with pytest.raises(Fault):
        r.apply(p)
    stages = [r.approved(str(i)) for i in range(4)]
    with pytest.raises(Fault, match="LIMIT"):
        r.approved()
    with pytest.raises(Fault):
        Runtime(r.path.parent, r.producer).apply(stages[0], "0")
    r.now += timedelta(hours=1)
    with pytest.raises(Fault):
        r.apply(stages[0], "0")
    r.approved()


@pytest.mark.parametrize("right", RIGHTS)
def test_rights(r: Runtime, right: Right) -> None:
    r.op.grant(T, AUTH, tuple(x for x in RIGHTS if x != right), END, expected=1)
    if right == "cancel":
        p = r.approved()
        with pytest.raises(Fault):
            r.service.cancel(T, p.token)
    else:
        with pytest.raises(Fault):
            r.approved()


def test_access(r: Runtime) -> None:
    with pytest.raises(Fault, match="UNAVAILABLE"):
        r.service.prepare(T, uuid4(), (Input(BODY),))
    out = r.apply(r.approved())
    for auth in (
        replace(AUTH, epoch=uuid4()),
        replace(AUTH, grants=AUTH.grants[:1]),
        replace(AUTH, grants=AUTH.grants[1:]),
        replace(AUTH, actor=replace(USER, id=uuid4())),
        *(
            replace(AUTH, actor=replace(USER, kind=k))
            for k in (ActorKind.AGENT, ActorKind.SYSTEM)
        ),
    ):
        r.auth = auth
        with pytest.raises(Fault, match="UNAVAILABLE"):
            r.service.receipt(T, "key")
    r.auth = AUTH
    with pytest.raises(Fault, match="UNAVAILABLE"):
        r.service.receipt(Target(workspace=T.workspace, project=uuid4()), "key")
    r.op.grant(T, AUTH, ("read",), END, expected=1)
    assert r.service.receipt(T, "key") == out
    r.now = END
    with pytest.raises(Fault):
        r.service.receipt(T, "key")


@pytest.mark.parametrize("change", ["grant", "producer", "policy"])
def test_lock(r: Runtime, change: str) -> None:
    p = r.approved()
    entered = Signal()
    release = Signal()

    def checkpoint(label: str) -> None:
        if label == "before_commit":
            entered.set()
            assert release.wait(4)

    r.service.checkpoint = checkpoint

    def revoke() -> None:
        if change == "grant":
            r.op.grant(T, AUTH, (), END, expected=1, active=False)
        elif change == "producer":
            r.op.activate(r.producer, False, expected=1)
        else:
            r.op.policy(T, expected=1, redaction=2)

    stale = r.approved("stale")
    with ThreadPoolExecutor(2) as pool:
        apply = pool.submit(r.apply, p)
        assert entered.wait(5)
        update = pool.submit(revoke)
        try:
            with pytest.raises(TimeoutError):
                update.result(timeout=0.05)
        finally:
            release.set()
        update.result()
        try:
            assert apply.result().disposition == "collect"
        except Fault as exc:
            assert change == "grant" and exc.code == "UNCERTAIN"
    with pytest.raises(Fault):
        r.apply(stale, "stale")
    with transaction(r.path) as db:
        assert db.execute("SELECT count(*) FROM collector_effect").fetchone() == (1,)


def test_race(r: Runtime) -> None:
    p = r.approved()
    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(r.apply, (p, p))
    assert first == second
    with pytest.raises(Fault):
        r.service.cancel(T, p.token)


@pytest.mark.parametrize(
    "point", ["before_publish", "published", "before_commit", "committed"]
)
def test_crash(r: Runtime, tmp_path: Path, point: str) -> None:
    script = """import os,sys
from pathlib import Path
from uuid import UUID
from test_collector_apply import Runtime
r=Runtime(Path(sys.argv[1]),UUID(sys.argv[2]))
r.service.checkpoint=lambda p: os._exit(77) if p==sys.argv[3] else None
r.apply(r.approved())
"""
    before = r.dump()
    proc = subprocess.run(
        [sys.executable, "-c", script, str(r.path.parent), str(r.producer), point],
        check=False,
        cwd=Path(__file__).parent,
        timeout=45,
    )
    assert proc.returncode == 77
    assert (r.path.parent / managed_path(digest(BODY))).exists() == (
        point != "before_publish"
    )
    backup = BackupService(r.path.parent).backup(tmp_path / "backup")
    if point == "committed":
        assert (
            r.service.receipt(T, "key").disposition == "collect"
            and len(backup.files) == 1
        )
    else:
        assert r.dump() == before and not backup.files
        with pytest.raises(Fault):
            r.service.receipt(T, "key")


@pytest.mark.parametrize(
    "table",
    [
        "event",
        "artifact",
        "artifact_version",
        "command_receipt",
        "command_audit",
        "outbox_event",
        "collector_effect",
        "collector_apply_result",
    ],
)
def test_rollback(r: Runtime, table: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from zaevis.infrastructure import collector

    original = collector.verify_collector_database

    def verify(db: sqlite3.Connection) -> None:
        original(db)
        db.execute(
            f"""CREATE TEMP TRIGGER fail BEFORE INSERT ON {table} BEGIN SELECT RAISE(ABORT,'fixture'); END"""
        )

    p = r.approved()
    before = r.dump()
    monkeypatch.setattr(collector, "verify_collector_database", verify)
    with pytest.raises(Fault):
        r.apply(p)
    assert before == r.dump()


def test_tamper(r: Runtime, tmp_path: Path) -> None:
    r.apply(r.approved())
    with transaction(r.path) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE collector_apply_result SET plan_hash=?", ("f" * 64,))
        name = "collector_apply_result_guard"
        sql = db.execute(
            "SELECT sql FROM sqlite_schema WHERE name=?", (name,)
        ).fetchone()[0]
        db.execute(f"DROP TRIGGER {name}")
        db.execute("UPDATE collector_apply_result SET plan_hash=?", ("f" * 64,))
        db.execute(sql)
    with pytest.raises(Fault):
        r.service.receipt(T, "key")
    with pytest.raises(ValueError):
        BackupService(r.path.parent).backup(tmp_path / "backup")


@pytest.mark.parametrize("point", ["before_publish", "published", "before_commit"])
def test_lost_access_during_execution(r: Runtime, point: str) -> None:
    p = r.approved()
    before = r.dump()

    def revoke(label: str) -> None:
        if label == point:
            r.auth = replace(AUTH, epoch=uuid4())

    r.service.checkpoint = revoke
    with pytest.raises(Fault):
        r.apply(p)
    assert r.dump() == before
    if point == "before_publish":
        assert not (r.path.parent / "objects").exists()
    r.auth = AUTH
    with pytest.raises(Fault):
        r.apply(p)


def test_commit_failure(r: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    from zaevis.infrastructure import collector

    verify = collector.verify_collector_database

    def deny(db: sqlite3.Connection) -> None:
        verify(db)
        db.set_authorizer(
            lambda op, arg, _a, _b, _c: (
                sqlite3.SQLITE_DENY
                if op == sqlite3.SQLITE_TRANSACTION and arg == "COMMIT"
                else sqlite3.SQLITE_OK
            )
        )

    p = r.approved()
    before = r.dump()
    monkeypatch.setattr(collector, "verify_collector_database", deny)
    with pytest.raises(Fault):
        r.apply(p)
    assert r.dump() == before


def test_publish_failure(r: Runtime) -> None:
    p = r.approved()
    before = r.dump()
    path = r.path.parent / managed_path(p.digest)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"damaged")
    with pytest.raises(Fault):
        r.apply(p)
    assert path.read_bytes() == b"damaged" and before == r.dump()


def test_snapshot_during_publish(r: Runtime, tmp_path: Path) -> None:
    p = r.approved()

    def snapshot(label: str) -> None:
        if label == "published":
            assert not BackupService(r.path.parent).backup(tmp_path / "during").files

    r.service.checkpoint = snapshot
    r.apply(p)
    assert len(BackupService(r.path.parent).backup(tmp_path / "after").files) == 1


def test_cancel_race(r: Runtime) -> None:
    p = r.approved()
    with ThreadPoolExecutor(2) as pool:
        write = pool.submit(r.apply, p)
        cancel = pool.submit(r.service.cancel, T, p.token)
        assert (write.exception() is None) != (cancel.exception() is None)
    with transaction(r.path) as db:
        assert db.execute("SELECT count(*) FROM collector_effect").fetchone() == (
            int(write.exception() is None),
        )


def test_concurrent_sources(r: Runtime) -> None:
    other = Runtime(r.path.parent, r.producer)
    jobs = ((r, r.approved("a"), "a"), (other, other.approved("b"), "b"))
    with ThreadPoolExecutor(2) as pool:
        results = [pool.submit(runtime.apply, p, key) for runtime, p, key in jobs]
        assert sum(x.exception() is None for x in results) == 1
        assert any(str(x.exception()) == "CONFLICT" for x in results)
    with transaction(r.path) as db:
        assert db.execute("SELECT count(*) FROM collector_effect").fetchone() == (1,)


def test_same_digest_other_project(r: Runtime) -> None:
    a = r.apply(r.approved())
    target = Target(workspace=T.workspace, project=uuid4())
    with transaction(r.path) as db:
        db.execute(
            "INSERT INTO project VALUES(?,?,'fixture')",
            (str(T.workspace), str(target.project)),
        )
    r.auth = replace(
        AUTH,
        grants=(
            *AUTH.grants,
            Grant(USER.id, Scope(T.workspace, target.project), Action.READ),
        ),
    )
    r.op.grant(target, r.auth, RIGHTS, END)
    r.op.policy(target)
    producer = r.op.issue(target, USER.id)
    with pytest.raises(Fault, match="UNAVAILABLE"):
        r.service.prepare(target, r.producer, (Input(BODY),))
    p = r.service.prepare(target, producer, (Input(BODY),))
    assert p.disposition == "collect"
    r.service.approve(
        target, p.token, p.plan_hash, "key", consent=True, sensitive_reviewed=True
    )
    b = r.service.apply(target, p.token, p.plan_hash, "key")
    assert a.receipt.result != b.receipt.result and b.disposition == "collect"
    assert (r.path.parent / managed_path(p.digest)).read_bytes() == BODY


@pytest.mark.parametrize("field", ["processor", "selection", "bytes", "approval"])
def test_tampered_stage(r: Runtime, field: str) -> None:
    p = r.approved()
    pending = r.service._pending  # pyright: ignore[reportPrivateUsage]
    stage = pending[p.token]
    assert stage.approval
    if field == "approval":
        stage = replace(
            stage, approval=stage.approval.model_copy(update={"consent": False})
        )
    elif field == "bytes":
        item = stage.data.items[0].model_copy(update={"content": "changed"})
        stage = replace(stage, data=stage.data.model_copy(update={"items": (item,)}))
    elif field == "selection":
        s = stage.plan.selections[0].model_copy(
            update={"selected_digest": digest(b"false")}
        )
        stage = replace(stage, plan=stage.plan.model_copy(update={"selections": (s,)}))
    else:
        stage = replace(
            stage, plan=stage.plan.model_copy(update={"processor": "changed"})
        )
    pending[p.token] = stage
    with pytest.raises(Fault):
        r.apply(p)
    assert not (r.path.parent / "objects").exists()


def test_policy_and_producer_history(r: Runtime, tmp_path: Path) -> None:
    p = r.approved()
    a = r.apply(p)
    r.op.policy(T, expected=1, redaction=2)
    with pytest.raises(Fault, match="CONFLICT"):
        r.approved("new")
    r.op.activate(r.producer, False, expected=1)
    with pytest.raises(Fault, match="UNAVAILABLE"):
        r.approved("new")
    assert r.service.receipt(T, "key") == a
    assert (
        BackupService(r.path.parent).backup(tmp_path / "historical").schema_version
        == 12
    )


def test_quota_across_users(r: Runtime) -> None:
    for _ in range(4):
        user = replace(USER, id=uuid4())
        r.auth = Session(
            user, tuple(replace(g, actor_id=user.id) for g in AUTH.grants), uuid4()
        )
        r.op.grant(T, r.auth, RIGHTS, END)
        producer = r.op.issue(T, user.id)
        for _ in range(4):
            r.service.prepare(T, producer, (Input(BODY),))
    r.auth = AUTH
    with pytest.raises(Fault, match="LIMIT"):
        r.approved()


def test_schema_owner_and_history_guards(r: Runtime, tmp_path: Path) -> None:
    r.apply(r.approved())
    with transaction(r.path) as db:
        for sql in (
            "DELETE FROM collector_authority",
            "UPDATE collector_policy SET revision=1",
            "UPDATE collector_producer SET actor='forged',revision=revision+1",
            "INSERT OR REPLACE INTO collector_effect SELECT * FROM collector_effect",
            "UPDATE collector_effect SET project_id='forged'",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(sql)
        db.execute("DROP TRIGGER collector_effect_guard")
    with pytest.raises(Fault):
        r.service.receipt(T, "key")
    with pytest.raises(ValueError):
        BackupService(r.path.parent).backup(tmp_path / "broken")
