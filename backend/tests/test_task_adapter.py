"""Real registry + domain, synthetic mutation only inside pytest."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest
from test_agent_access import Client
from test_agent_identity import OWNER, USER, Rig
from test_agent_v12 import request, wire

from zaevis.domain.command import CommandResult
from zaevis.domain.core import Action, Grant, Scope
from zaevis.domain.task_access import Permissions, TaskAction, TaskGrant
from zaevis.domain.work import (
    AcceptanceCriterion,
    CheckpointNotes,
    TaskDetails,
    TaskStatus,
)
from zaevis.infrastructure.sqlite import transaction
from zaevis.infrastructure.work import SQLiteWorkRepository
from zaevis.infrastructure.work_codec import dump_notes
from zaevis.interfaces import agent_contract_v12 as draft
from zaevis.interfaces import task_adapter_v12 as adapter
from zaevis.interfaces.agent_identity import AgentIdentities, GrantConflict
from zaevis.interfaces.agent_result_v12 import Failure, Lease, TaskReceipt
from zaevis.interfaces.agent_secrets import IdentityDenied
from zaevis.interfaces.local_auth import LocalIdentities
from zaevis.ports.work import TaskChange, WorkAccess

pytest_plugins = ("test_agent_access",)
DENIED = Failure(version="1.2", code="UNAVAILABLE", retryable=False)


class Case:
    def __init__(self, client: Client):
        self.c = client
        self.ids = client.api.identities
        self.path = client.api.path
        self.p = client.profile
        r = client.runtime
        self.w = r.scope.workspace_id
        self.t = Scope(self.w, r.scope.project_id, uuid4())
        self.details = TaskDetails("do", criteria=(AcceptanceCriterion("ci", "run"),))
        r.commands.create_task(r.user, "task", self.t, self.details)
        r.commands.change_task(
            r.user, "ready", self.t, TaskChange(1, 0, TaskStatus.READY, self.details)
        )
        self.read = Grant(self.p.actor.id, Scope(self.w), Action.READ)
        self.all = Permissions(
            (self.read,),
            tuple(TaskGrant(self.p.actor.id, self.t, a) for a in TaskAction),
        )
        self.api = adapter.TaskAdapter(self.path, self.ids)

    def snapshot(self) -> Permissions:
        return self.ids.permission_snapshot(USER, self.p)

    def approve(self, grants: Permissions, expected: Permissions | None = None) -> None:
        self.ids.replace_permissions(
            USER, self.p, grants, expected=expected or self.snapshot(), path=self.path
        )

    def body(self, op: str = "claim_task", **fields: object) -> bytes:
        values = request(
            op,
            workspace_id=str(self.w),
            project_id=str(self.t.project_id),
            task_id=str(self.t.task_id),
            request_key="same",
        )
        if op == "claim_task":
            values.update(expected_revision=1, lease_seconds=120)
        if op == "get_receipt":
            values["command"] = "claim_task"
        return wire({**values, **fields})

    def call(self, op: str = "claim_task", **fields: object) -> TaskReceipt | Failure:
        result = self.api.execute(self.p.id, 1, self.c.key, self.body(op, **fields))
        assert not isinstance(result, Lease)
        return result


@pytest.fixture
def case(client: Client) -> Case:
    return Case(client)


def dump(path: Path) -> list[str]:
    with closing(sqlite3.connect(path)) as db:
        return list(db.iterdump())


def harness(
    db: sqlite3.Connection, req: draft.Mutation, access: WorkAccess
) -> CommandResult:
    assert isinstance(req, draft.Claim)
    assert all(g.action is Action.READ for g in access.grants)
    db.execute("CREATE TABLE synthetic_write(value INTEGER)")
    db.execute("INSERT INTO synthetic_write VALUES(1)")
    return CommandResult(
        req.task_id, before_revision=1, after_revision=2, aggregate_id=req.task_id
    )


def test_upgrade(case: Case, rig: Rig) -> None:
    x = case
    path = rig.path / "server" / "profiles.sqlite3"
    x.c.allow(x.read)
    initial = dump(path)
    assert x.call() == DENIED and not x.snapshot().tasks
    with pytest.raises(IdentityDenied):
        x.ids.replace_permissions(
            x.c.key, x.p, x.all, expected=x.snapshot(), path=x.path
        )
    assert initial == dump(path) and "task_permissions" not in str(initial)
    stale = x.snapshot()
    x.approve(x.all)
    assert x.ids.connections(USER, x.w)[0] == (x.p, (x.read,))
    before = dump(path)
    with pytest.raises(GrantConflict):
        x.approve(Permissions(), stale)
    with pytest.raises(GrantConflict):
        x.c.allow(x.read)
    g = x.all.tasks[0]
    for invalid in (
        replace(g, actor_id=uuid4()),
        replace(g, scope=replace(x.t, task_id=uuid4())),
        replace(g, scope=replace(x.t, project_id=uuid4())),
        replace(g, scope=replace(x.t, workspace_id=uuid4())),
        replace(g, expires_at=datetime.now(UTC)),
    ):
        with pytest.raises(IdentityDenied):
            x.approve(Permissions((), (invalid,)))
    with pytest.raises(IdentityDenied):
        x.approve(Permissions((), (g, g)))
    with pytest.raises(IdentityDenied):
        x.approve(Permissions((replace(x.read, action=Action.WRITE),)))
    assert before == dump(path)
    x.c.allow()
    assert x.snapshot() == Permissions()


@pytest.mark.parametrize("op", list(draft.COMMANDS))
def test_matrix(case: Case, op: draft.Command, monkeypatch: pytest.MonkeyPatch) -> None:
    x = case
    before = dump(x.path)
    x.approve(x.all)
    assert x.call(op) == DENIED
    seen: list[str] = []

    # Measure exact grant admission independently of command-specific evidence.
    def probe(
        self: adapter.TaskAdapter,
        db: sqlite3.Connection,
        work: SQLiteWorkRepository,
        req: draft.Mutation,
        access: WorkAccess,
    ) -> None:
        seen.append(req.operation)
        raise PermissionError

    monkeypatch.setattr(adapter.TaskAdapter, "_admit", probe)
    for g in x.all.tasks:
        x.approve(Permissions((x.read,), (g,)))
        assert x.call(op) == DENIED
        expected = {
            "claim_task": "task_claim",
            "renew_task": "task_claim",
            "reacquire_task": "task_claim",
            "update_task": "task_update",
            "finish_task": "task_update",
            "create_checkpoint": "task_checkpoint",
            "offer_handoff": "task_offer",
            "accept_handoff": "task_accept",
            "end_handoff": "task_end",
        }[op]
        assert seen == ([op] if g.action.value == expected else [])
        seen.clear()
    x.approve(replace(x.all, legacy=(x.c.read,)))
    assert x.call(op) == DENIED and not seen
    x.approve(x.all)
    for field in (
        "workspace_id",
        "project_id",
        "task_id",
        "actor_id",
        "path",
        "grant",
        "action",
        "operation",
    ):
        assert x.call(op, **{field: str(uuid4())}) == DENIED
    assert not seen and dump(x.path) == before


def test_replay(case: Case, rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    x = case
    x.approve(x.all)
    monkeypatch.setattr(adapter, "_apply", harness)
    first = x.call()
    assert isinstance(first, TaskReceipt)
    before = dump(x.path)
    assert x.call(task_id=str(x.t.task_id).upper()) == x.call("get_receipt") == first
    assert x.call(lease_seconds=121) == Failure(
        version="1.2", code="IDEMPOTENCY_CONFLICT", retryable=False
    )
    assert (
        x.call("get_receipt", command="renew_task")
        == x.call("get_receipt", request_key="other")
        == DENIED
    )
    assert x.api.execute(x.p.id, 2, x.c.key, x.body()) == DENIED
    assert x.api.execute(x.p.id, 1, USER, x.body()) == DENIED
    x.ids = AgentIdentities(
        rig.path / "server",
        rig.client,
        LocalIdentities(rig.path / "users"),
        {x.w: OWNER},
    )
    x.api = adapter.TaskAdapter(x.path, x.ids)
    assert x.call() == DENIED
    x.approve(x.snapshot())
    assert x.call("get_receipt") == first
    for grants in (Permissions((x.read,)), replace(x.all, legacy=())):
        x.approve(grants)
        assert x.call() == x.call("get_receipt") == x.call(lease_seconds=121) == DENIED
    x.approve(x.all)
    new = x.ids.rotate(USER, x.w, x.p.id, 1)
    assert not x.ids.permission_snapshot(USER, new).tasks and x.call() == DENIED
    x.p = new
    x.approve(x.all)
    key = rig.client.read(new.id, 2)
    assert x.api.execute(new.id, 2, key, x.body()) == first
    x.ids.revoke(USER, x.w, new.id, 2)
    assert x.api.execute(new.id, 2, key, x.body()) == DENIED
    assert before == dump(x.path)


def test_rollback(case: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    x = case
    x.approve(x.all)
    monkeypatch.setattr(adapter, "_apply", harness)
    with transaction(x.path) as db:
        db.execute(
            "CREATE TRIGGER fail BEFORE INSERT ON outbox_event BEGIN SELECT RAISE(ABORT,'hidden'); END"
        )
    before = dump(x.path)
    assert x.call() == DENIED and before == dump(x.path)
    x.c.allow()


def test_pin(case: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    x = case
    x.approve(x.all)
    entered, release, started = Event(), Event(), Event()

    def pause(
        db: sqlite3.Connection, req: draft.Mutation, access: WorkAccess
    ) -> CommandResult:
        entered.set()
        assert release.wait(4)
        return harness(db, req, access)

    def revoke() -> None:
        started.set()
        x.c.allow()

    monkeypatch.setattr(adapter, "_apply", pause)
    with ThreadPoolExecutor(2) as pool:
        future = pool.submit(x.call)
        assert entered.wait(3)
        other = pool.submit(revoke)
        assert started.wait(2) and not other.done()
        release.set()
        assert isinstance(future.result(), TaskReceipt)
        other.result()
    assert x.call() == DENIED


@pytest.mark.parametrize("change", ["rotate", "clear", "expire"])
def test_wait(case: Case, monkeypatch: pytest.MonkeyPatch, change: str) -> None:
    x = case
    now = datetime.now(UTC)
    end = now + timedelta(minutes=1)
    x.approve(Permissions((x.read,), (replace(x.all.tasks[0], expires_at=end),)))
    x.api = adapter.TaskAdapter(x.path, x.ids, lambda: now)
    monkeypatch.setattr(adapter, "_apply", harness)
    started = Event()

    def run() -> TaskReceipt | Failure:
        started.set()
        return x.call()

    with ThreadPoolExecutor(1) as pool:
        with transaction(x.path):
            future = pool.submit(run)
            assert started.wait(2)
            if change == "clear":
                x.c.allow()
            elif change == "rotate":
                x.ids.rotate(USER, x.w, x.p.id, 1)
            else:
                now = end
        assert future.result() == DENIED


def test_hidden_checkpoint(case: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    x = case
    x.approve(x.all)
    assert x.c.call("get_capabilities") == ("read",)
    assert x.c.call("get_capabilities", version="1.1") == ("context_eligible", "read")
    r = x.c.runtime
    event = r.event(b"source")
    ref = r.artifact(event, b"review").artifact_version_id
    assert ref
    notes = CheckpointNotes("review", artifacts=(ref,))

    def checkpoint(
        db: sqlite3.Connection, req: draft.Mutation, access: WorkAccess
    ) -> CommandResult:
        key = uuid4()
        db.execute(
            "INSERT INTO task_checkpoint VALUES(?,?,?,?,?)",
            (
                str(key),
                str(req.task_id),
                2,
                str(access.principal.id),
                dump_notes(notes),
            ),
        )
        return CommandResult(key, after_revision=2, aggregate_id=req.task_id)

    monkeypatch.setattr(adapter, "_apply", checkpoint)
    first = x.call("create_checkpoint", expected_revision=2)
    assert isinstance(first, TaskReceipt)
    assert x.call("get_receipt", command="create_checkpoint") == first
    r.retract(event)
    before = dump(x.path)
    assert x.call("get_receipt", command="create_checkpoint") == DENIED
    assert x.call("create_checkpoint", expected_revision=2) == DENIED
    assert x.call("create_checkpoint", expected_revision=1) == DENIED
    assert before == dump(x.path)


def test_competing_snapshots(case: Case) -> None:
    x = case
    expected = x.snapshot()

    def update(grants: Permissions) -> bool:
        try:
            x.approve(grants, expected)
            return True
        except GrantConflict:
            return False

    choices = (x.all, Permissions((x.read,)))
    with ThreadPoolExecutor(2) as pool:
        wins = list(pool.map(update, choices))
    assert wins.count(True) == 1
    assert x.snapshot().legacy == (x.read,)
    assert bool(x.snapshot().tasks) == wins[0]


def test_downgrade(case: Case, rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    x = case
    x.approve(x.all)
    monkeypatch.setattr(adapter, "_apply", harness)
    first = x.call()
    assert isinstance(first, TaskReceipt)
    # Simulate an old server clearing, then restoring READ without knowing task_permissions.
    with closing(sqlite3.connect(rig.path / "server" / "profiles.sqlite3")) as db:
        with db:
            db.execute("DELETE FROM permissions WHERE profile=?", (x.p.id.hex,))
        with db:
            db.execute(
                "INSERT INTO permissions VALUES(?, '', '', 'read', NULL)", (x.p.id.hex,)
            )
    x.ids = AgentIdentities(
        rig.path / "server",
        rig.client,
        LocalIdentities(rig.path / "users"),
        {x.w: OWNER},
    )
    x.api = adapter.TaskAdapter(x.path, x.ids)
    assert x.snapshot().tasks and x.call("get_receipt") == DENIED
    x.approve(x.snapshot())
    assert x.call("get_receipt") == first


def test_namespace(case: Case, rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    x = case
    x.approve(x.all)
    monkeypatch.setattr(adapter, "_apply", harness)
    first = x.call()
    assert isinstance(first, TaskReceipt)
    other = x.ids.register(USER, x.w)
    grants = Permissions(
        (replace(x.read, actor_id=other.actor.id),),
        (replace(x.all.tasks[0], actor_id=other.actor.id),),
    )
    x.ids.replace_permissions(USER, other, grants, expected=Permissions(), path=x.path)
    assert (
        x.api.execute(other.id, 1, rig.client.read(other.id, 1), x.body("get_receipt"))
        == DENIED
    )
    second = replace(x.t, task_id=uuid4())
    r = x.c.runtime
    r.commands.create_task(r.user, "different", second, x.details)
    assert x.call("get_receipt", task_id=str(second.task_id)) == DENIED
    x.approve(
        replace(x.all, tasks=(*x.all.tasks, replace(x.all.tasks[0], scope=second)))
    )
    assert x.call("get_receipt", task_id=str(second.task_id)) == DENIED
    assert x.call("get_receipt") == first
