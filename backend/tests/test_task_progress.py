"""Real task progress, current evidence reads and immutable checkpoints."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from threading import Barrier, Event
from uuid import UUID, uuid4

import pytest
from test_agent_access import Client
from test_agent_identity import OWNER, USER, Rig
from test_context_required import approve
from test_task_adapter import DENIED, Case, dump
from test_task_lease import START, Env

from zaevis.domain.command import Receipt
from zaevis.domain.core import Scope
from zaevis.domain.evidence import SourceDisposition, SourceRef, SourceTarget
from zaevis.domain.task_access import Permissions
from zaevis.domain.work import (
    AcceptanceCriterion,
    Checkpoint,
    Result,
    TaskState,
    TaskStatus,
)
from zaevis.infrastructure.evidence import SQLiteEvidenceRepository
from zaevis.infrastructure.knowledge import SQLiteKnowledgeRepository
from zaevis.infrastructure.sqlite import transaction
from zaevis.infrastructure.work import SQLiteWorkRepository, _write_revision  # pyright: ignore[reportPrivateUsage]
from zaevis.interfaces import task_adapter_v12 as adapter
from zaevis.interfaces.agent_identity import AgentIdentities
from zaevis.interfaces.agent_result_v12 import Evidence, Failure, TaskReceipt
from zaevis.interfaces.local_auth import LocalIdentities

pytest_plugins = ("test_agent_access",)
LARGE = Failure(version="1.2", code="RESPONSE_TOO_LARGE", retryable=False)
CONFLICT = Failure(version="1.2", code="IDEMPOTENCY_CONFLICT", retryable=False)
UPDATE = "update_task"
FINISH = "finish_task"
CP = "create_checkpoint"


@pytest.fixture
def x(client: Client, rig: Rig) -> Env:
    env = Env(client, rig)
    env.start()
    return env


def proof(x: Case, data: bytes = b"observation") -> UUID:
    r = x.c.runtime
    version = r.artifact(r.event(b"document"), data).artifact_version_id
    assert version
    return version


def read(x: Case, version: UUID, **fields: object) -> object:
    raw = json.dumps(
        {
            "version": "1.2",
            "operation": "get_evidence",
            "workspace_id": str(x.w),
            "project_id": str(x.t.project_id),
            "task_id": str(x.t.task_id),
            "artifact_version_id": str(version),
            "locator": "whole",
            **fields,
        }
    ).encode()
    return x.api.execute(x.p.id, 1, x.c.key, raw)


def criterion(version: UUID | None = None, name: str = "ci") -> dict[str, object]:
    return {
        "criterion_id": name,
        "result": "passed" if version else "not_run",
        "evidence_artifact_version_ids": [str(version)] if version else [],
    }


def params(op: str, version: UUID | None = None) -> dict[str, object]:
    if op == UPDATE:
        return {
            "next_action": "review",
            "status": "in_progress",
            "blockers": [],
            "criterion_results": [criterion(version)],
        }
    if op == CP:
        return {
            "notes": {
                "summary": "observed",
                "artifacts": [str(version)] if version else [],
                "tests": [{"name": "review", "result": "passed"}],
            }
        }
    return {}


def write(
    x: Env, op: str, n: int = 3, version: UUID | None = None, **fields: object
) -> TaskReceipt | Failure:
    return x.call(
        op,
        **{
            "expected_revision": n,
            "expected_fence": 1,
            **params(op, version),
            **fields,
        },
    )


def test_document(x: Env) -> None:
    r = x.c.runtime
    data = '{"가격": 1900}'.encode()
    source = r.event(data)
    start = data.index(b"1900")
    locator = f"bytes:{start}:{start + 4}"
    digest = sha256(b"1900").hexdigest()
    version = r.artifact(
        SourceRef(locator, digest, event_id=source.event_id), data
    ).artifact_version_id
    assert version
    observed = read(x, version, locator=locator, observed_hash=digest, mode="content")
    assert (
        isinstance(observed, Evidence)
        and observed.content_base64 == "MTkwMA=="
        and observed.byte_length == 4
    )
    old = x.state()
    first = write(x, UPDATE, version=version)
    assert isinstance(first, TaskReceipt)
    state = x.state()
    assert state == replace(
        old,
        revision=4,
        details=replace(
            old.details,
            next_action="review",
            criteria=(
                replace(
                    old.details.criteria[0], result=Result.PASSED, evidence=(version,)
                ),
            ),
        ),
    )
    decision = approve(x.c, r.scope, "review price", decision=True)
    notes = {
        "summary": "검토",
        "completed": ["가격 확인"],
        "remaining": ["발표"],
        "decisions": [{"asset_id": str(decision), "revision": 1}],
        "artifacts": [str(version)],
        "tests": [{"name": "검토", "result": "passed"}],
    }
    cp = write(x, CP, 4, notes=notes)
    assert isinstance(cp, TaskReceipt) and cp.before_revision is cp.result_ref is None
    assert cp.after_revision == 4 and cp.aggregate_id == x.t.task_id
    item = SQLiteWorkRepository(x.path).get_checkpoint(x.t, cp.target_id)
    assert item and item.task == state and item.created_by == x.p.actor.id
    assert (
        item.notes.summary == "검토"
        and item.notes.completed == ("가격 확인",)
        and item.notes.remaining == ("발표",)
    )
    assert (
        item.notes.artifacts == (version,)
        and item.notes.tests[0].result == Result.PASSED
    )
    assert item.notes.decisions[0].asset_id == decision and x.state() == state
    assert write(x, CP, 4, notes=notes) == cp
    assert write(x, CP, 4, notes={**notes, "summary": "changed"}) == CONFLICT
    second = write(x, CP, 4, notes=notes, request_key="again")
    assert isinstance(second, TaskReceipt) and second.target_id != cp.target_id
    done = write(x, FINISH, 4)
    assert isinstance(done, TaskReceipt)
    assert x.state() == replace(
        state, revision=5, status=TaskStatus.COMPLETED, owner_id=None, lease_until=None
    )
    x.now += timedelta(days=2)
    before = dump(x.path)
    assert write(x, FINISH, 4) == done and write(x, CP, 4, notes=notes) == cp
    assert write(x, UPDATE, version=version) == first
    assert (
        write(x, UPDATE, 5, request_key="other")
        == write(x, FINISH, 5, request_key="other")
        == DENIED
    )
    assert dump(x.path) == before
    approve(x.c, r.scope, "changed", decision=True, target=decision)
    assert write(x, CP, 4, notes=notes) == DENIED
    r.retract(source)
    assert (
        write(x, UPDATE, version=version)
        == write(x, UPDATE)
        == write(x, FINISH, 4)
        == DENIED
    )


def test_blocked(x: Env) -> None:
    old = x.state()
    before = dump(x.path)
    invalid: tuple[dict[str, object], ...] = (
        {"status": "blocked"},
        {"objective": "other"},
        {"owner_id": str(uuid4())},
        {"actor_id": str(uuid4())},
        {"criterion_results": []},
        {"criterion_results": [criterion(), criterion()]},
        {"criterion_results": [criterion(name="other")]},
        {"criterion_results": [{**criterion(), "description": "other"}]},
        {"criterion_results": [{**criterion(), "result": "passed"}]},
    )
    for fields in invalid:
        assert (
            x.call(
                UPDATE,
                expected_revision=3,
                expected_fence=1,
                **{**params(UPDATE), **fields},
            )
            == DENIED
        )
    assert dump(x.path) == before
    assert isinstance(
        write(x, UPDATE, status="blocked", blockers=["missing"]), TaskReceipt
    )
    assert x.state() == replace(
        old,
        revision=4,
        status=TaskStatus.BLOCKED,
        owner_id=None,
        lease_until=None,
        details=replace(old.details, next_action="review", blockers=("missing",)),
    )
    assert (
        write(x, UPDATE, 4, request_key="new")
        == write(x, FINISH, 4)
        == write(x, CP, 4)
        == DENIED
    )


def test_order(x: Env) -> None:
    old = x.state()
    with transaction(x.path) as db:
        _write_revision(
            db,
            replace(
                old,
                revision=4,
                details=replace(
                    old.details,
                    criteria=(
                        *old.details.criteria,
                        AcceptanceCriterion("b", "second"),
                    ),
                ),
            ),
        )
    assert (
        write(x, UPDATE, 4, criterion_results=[criterion(name="b"), criterion()])
        == DENIED
    )
    assert isinstance(
        write(x, UPDATE, 4, criterion_results=[criterion(), criterion(name="b")]),
        TaskReceipt,
    )


@pytest.mark.parametrize(
    "reason", ["empty", "not_run", "failed", "blocker", "withdrawn"]
)
def test_finish_needs_proof(x: Env, reason: str) -> None:
    assert isinstance(write(x, CP), TaskReceipt)
    old = x.state()
    if reason == "empty":
        with transaction(x.path) as db:
            _write_revision(
                db, replace(old, revision=4, details=replace(old.details, criteria=()))
            )
    else:
        r = x.c.runtime
        origin = r.event(b"observation")
        version = r.artifact(origin, b"report").artifact_version_id
        entry = criterion(version)
        if reason in ("failed", "not_run"):
            entry["result"] = reason
        assert isinstance(
            write(
                x,
                UPDATE,
                criterion_results=[entry],
                blockers=["wait"] if reason == "blocker" else [],
            ),
            TaskReceipt,
        )
        if reason == "withdrawn":
            r.retract(origin)
    before = dump(x.path)
    assert write(x, FINISH, 4) == DENIED and dump(x.path) == before


@pytest.mark.parametrize("op", [UPDATE, FINISH, CP])
def test_denials(x: Env, op: str) -> None:
    ref = proof(x)
    assert isinstance(write(x, UPDATE, version=ref, request_key="setup"), TaskReceipt)
    before = dump(x.path)
    assert write(x, op, 3) == write(x, op, 4, expected_fence=2) == DENIED
    x.grant(
        Permissions(
            (replace(x.read, actor_id=x.dest.actor.id),),
            tuple(replace(g, actor_id=x.dest.actor.id) for g in x.all.tasks),
        )
    )
    assert (
        x.api.execute(
            x.dest.id,
            1,
            x.token,
            x.body(op, expected_revision=4, expected_fence=1, **params(op)),
        )
        == DENIED
    )
    x.now += timedelta(seconds=1)
    assert write(x, op, 4) == DENIED
    x.now = START
    x.approve(Permissions((x.read,), (x.all.tasks[0],)))
    assert write(x, op, 4) == DENIED and dump(x.path) == before


def test_invalid_notes(x: Env) -> None:
    decision = approve(x.c, x.c.runtime.scope, "one", decision=True)
    before = dump(x.path)
    for data in (
        {"artifacts": [str(uuid4())]},
        {"decisions": [{"asset_id": str(decision), "revision": 2}]},
        {"summary": "가" * 4096},
        {"created_by": str(uuid4())},
        {"tests": [{"name": "hidden", "result": "invalid"}]},
    ):
        assert write(x, CP, notes={"summary": "report", **data}) == DENIED
    assert dump(x.path) == before


@pytest.mark.parametrize("op", [UPDATE, FINISH, CP])
@pytest.mark.parametrize("failure", ["outbox_event", "command_receipt", "data"])
def test_atomic(x: Env, op: str, failure: str) -> None:
    assert isinstance(
        write(x, UPDATE, version=proof(x), request_key="setup"), TaskReceipt
    )
    table = (
        ("task_checkpoint" if op == CP else "task_revision")
        if failure == "data"
        else failure
    )
    with transaction(x.path) as db:
        db.execute(
            f"CREATE TRIGGER stop AFTER INSERT ON {table} BEGIN SELECT RAISE(ABORT,'abort'); END"
        )
    before = dump(x.path)
    assert write(x, op, 4) == DENIED and dump(x.path) == before


@pytest.mark.parametrize("op", [UPDATE, FINISH, CP])
def test_race_renew(x: Env, op: str) -> None:
    assert isinstance(
        write(x, UPDATE, version=proof(x), request_key="setup"), TaskReceipt
    )
    gate = Barrier(2)

    def run(action: str) -> object:
        gate.wait(timeout=5)
        if action == "renew_task":
            return x.write(action, expected_revision=4)
        return write(x, action, 4)

    with ThreadPoolExecutor(2) as pool:
        renewal, progress = pool.map(run, ("renew_task", op))
    if op == CP:
        assert isinstance(renewal, TaskReceipt)
        assert progress == DENIED or isinstance(progress, TaskReceipt)
    else:
        assert sum(isinstance(v, TaskReceipt) for v in (renewal, progress)) == 1
    assert x.state().revision == 5


def test_restart(x: Env) -> None:
    receipt = write(x, CP)
    assert isinstance(receipt, TaskReceipt)
    ids = AgentIdentities(
        x.rig.path / "server",
        x.rig.client,
        LocalIdentities(x.rig.path / "users"),
        {x.w: OWNER},
    )
    x.api = adapter.TaskAdapter(x.path, ids, lambda: START + timedelta(days=1))
    assert write(x, CP) == DENIED
    ids.replace_permissions(
        USER, x.p, x.all, expected=ids.permission_snapshot(USER, x.p), path=x.path
    )
    assert write(x, CP) == receipt == x.call("get_receipt", command=CP)
    x.c.allow()
    assert write(x, CP) == DENIED


@pytest.mark.parametrize("op", [UPDATE, FINISH, CP])
@pytest.mark.parametrize("repair", [False, True])
def test_expired_owner_vs_user(client: Client, rig: Rig, repair: bool, op: str) -> None:
    x = Env(client, rig)
    if repair:
        request, _ = x.damaged()
    else:
        x.start()
        request = x.transfer
    x.now += timedelta(seconds=1)
    gate = Barrier(2)

    def race(user: bool) -> object:
        gate.wait(timeout=4)
        if user:
            return x.admin.execute(USER, x.t, "user", request)
        return write(x, op)

    with ThreadPoolExecutor(2) as pool:
        admin, agent = pool.map(race, (True, False))
    assert isinstance(admin, Receipt) and agent == DENIED
    assert x.state().revision == 4


@pytest.mark.parametrize("change", ["clock", "rotation", "grant", "withdraw"])
def test_wait_progress(x: Env, change: str) -> None:
    r = x.c.runtime
    event = r.event(b"original")
    version = r.artifact(event, b"proof").artifact_version_id
    assert version
    started = Event()

    def run() -> object:
        started.set()
        return write(x, UPDATE, version=version)

    with ThreadPoolExecutor(1) as pool:
        with transaction(x.path) as db:
            pending = pool.submit(run)
            assert started.wait(3)
            if change == "clock":
                x.now += timedelta(seconds=1)
            elif change == "rotation":
                x.ids.rotate(USER, x.w, x.p.id, 1)
            elif change == "grant":
                x.c.allow()
            else:
                SQLiteEvidenceRepository(x.path, connection=db).change_source(
                    r.scope,
                    SourceDisposition(SourceTarget.from_ref(event)),
                    r.user,
                    tuple(r.grants),
                    x.now,
                )
        assert pending.result() == DENIED
    assert x.state().revision == 3


@pytest.mark.parametrize(
    "field", ["status", "lease", "next_action", "blockers", "fence", "owner"]
)
def test_substitution(x: Env, field: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def forged(db: sqlite3.Connection, task: TaskState) -> None:
        if field == "status":
            task = replace(
                task, status=TaskStatus.BLOCKED, owner_id=None, lease_until=None
            )
        elif field == "lease":
            task = replace(task, lease_until=START + timedelta(days=1))
        elif field == "fence":
            task = replace(task, fence=2)
        elif field == "owner":
            task = replace(task, owner_id=uuid4())
        elif field == "next_action":
            task = replace(task, details=replace(task.details, next_action="wrong"))
        else:
            task = replace(task, details=replace(task.details, blockers=("wrong",)))
        _write_revision(db, task)

    monkeypatch.setattr(adapter, "_write_revision", forged)
    before = dump(x.path)
    assert write(x, UPDATE) == DENIED and dump(x.path) == before


def test_decision_source(x: Env) -> None:
    r = x.c.runtime
    decision = approve(x.c, r.scope, "observation", decision=True)
    current = SQLiteKnowledgeRepository(x.path, r.registry).get_latest(
        decision, r.scope
    )
    assert current
    notes = {
        "summary": "review",
        "decisions": [{"asset_id": str(decision), "revision": 1}],
    }
    assert isinstance(write(x, CP, notes=notes), TaskReceipt)
    r.retract(current.candidate.sources[0])
    before = dump(x.path)
    assert (
        write(x, CP, notes=notes)
        == write(x, CP, notes=notes, request_key="new")
        == DENIED
    )
    assert dump(x.path) == before


@pytest.mark.parametrize("field", ["created_by", "notes", "id"])
def test_checkpoint_binding(
    x: Env, field: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = SQLiteWorkRepository.get_checkpoint

    def corrupt(
        self: SQLiteWorkRepository, scope: Scope, checkpoint_id: UUID
    ) -> Checkpoint | None:
        cp = original(self, scope, checkpoint_id)
        assert cp
        if field == "created_by":
            return replace(cp, created_by=uuid4())
        if field == "notes":
            return replace(cp, notes=replace(cp.notes, summary="substituted"))
        return replace(cp, id=uuid4())

    monkeypatch.setattr(SQLiteWorkRepository, "get_checkpoint", corrupt)
    before = dump(x.path)
    assert write(x, CP) == DENIED and dump(x.path) == before


def test_checkpoint_concurrent_keys(x: Env) -> None:
    old = x.state()
    gate = Barrier(2)

    def run(key: str) -> object:
        gate.wait(timeout=4)
        return write(x, CP, request_key=key)

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(run, ("first", "second"))
    assert isinstance(a, TaskReceipt) and isinstance(b, TaskReceipt)
    assert a.target_id != b.target_id and x.state() == old
