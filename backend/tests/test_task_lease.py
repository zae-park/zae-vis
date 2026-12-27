"""Internal commands against the real SQLite ledger and private registry."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event
from uuid import UUID, uuid4

import pytest
from test_agent_access import Client
from test_agent_identity import OWNER, USER, Rig, entry
from test_task_adapter import DENIED, Case, dump
from test_task_visibility import revision

from zaevis.domain.command import Receipt
from zaevis.domain.task_access import Permissions, RecoveryOperation, TaskAction
from zaevis.domain.work import CheckpointNotes, Result, TaskState, TaskStatus
from zaevis.infrastructure.backup import BackupService
from zaevis.infrastructure.sqlite import transaction
from zaevis.infrastructure.work import (
    SQLiteWorkRepository,
    _write_revision,  # pyright: ignore[reportPrivateUsage]
)
from zaevis.infrastructure.work_codec import dump_notes
from zaevis.interfaces.agent_contract import MAX_INTEGER
from zaevis.interfaces.agent_identity import AgentIdentities
from zaevis.interfaces.agent_result_v12 import Lease, TaskReceipt
from zaevis.interfaces.local_auth import LocalIdentities
from zaevis.interfaces.task_adapter_v12 import TaskAdapter
from zaevis.interfaces.task_recovery import Failure, Recover, Repair, TaskRecovery
from zaevis.ports.work import TaskChange

pytest_plugins = ("test_agent_access",)
START = datetime(2035, 1, 1, tzinfo=UTC)
NO = Failure.UNAVAILABLE


class Env(Case):
    def __init__(self, client: Client, rig: Rig):
        super().__init__(client)
        self.rig = rig
        self.now = START
        self.api = TaskAdapter(self.path, self.ids, lambda: self.now)
        self.admin = TaskRecovery(self.path, self.ids, lambda: self.now)
        self.approve(self.all)
        self.dest = self.ids.register(USER, self.w)
        self.token = rig.client.read(self.dest.id, 1)
        aid = self.dest.actor.id
        self.dest_grants = Permissions(
            (replace(self.read, actor_id=aid),),
            (replace(self.all.tasks[0], actor_id=aid),),
        )
        self.grant(self.dest_grants)
        self.user("read", "write")
        self.transfer = Recover(3, 1, "synthetic recovery reason", self.dest.id, 60)

    def grant(self, grants: Permissions) -> None:
        self.ids.replace_permissions(
            USER,
            self.dest,
            grants,
            expected=self.ids.permission_snapshot(USER, self.dest),
            path=self.path,
        )

    def user(self, *actions: str) -> None:
        row = entry(USER, OWNER, self.w)
        row["grants"] = [{"action": a} for a in actions]
        (self.rig.path / "users").write_text(json.dumps([row]))

    def state(self, n: int | None = None) -> TaskState:
        value = SQLiteWorkRepository(self.path).get_task(self.t, n)
        assert value
        return value

    def start(self) -> TaskReceipt:
        result = self.call(expected_revision=2, expected_fence=0, lease_seconds=1)
        assert isinstance(result, TaskReceipt)
        return result

    def lease(self, other: bool = False) -> object:
        raw = json.dumps(
            {
                "version": "1.2",
                "operation": "get_own_lease",
                "workspace_id": str(self.w),
                "project_id": str(self.t.project_id),
                "task_id": str(self.t.task_id),
            }
        ).encode()
        return self.api.execute(
            self.dest.id if other else self.p.id,
            1,
            self.token if other else self.c.key,
            raw,
        )

    def write(self, op: str, key: str = "next", **fields: object) -> object:
        return self.call(
            op,
            **{
                "expected_revision": 3,
                "expected_fence": 1,
                "lease_seconds": 86400,
                "request_key": key,
                **fields,
            },
        )

    def recover(self, key: str = "transfer", **fields: object) -> Receipt | Failure:
        return self.admin.execute(USER, self.t, key, replace(self.transfer, **fields))

    def offers(self) -> None:
        with transaction(self.path) as db:
            cp = uuid4()
            db.execute(
                "INSERT INTO task_checkpoint VALUES (?,?,?,?,?)",
                (
                    str(cp),
                    str(self.t.task_id),
                    3,
                    str(self.p.actor.id),
                    dump_notes(CheckpointNotes("fixture")),
                ),
            )
            for status in ("offered", "offered", "rejected"):
                db.execute(
                    """INSERT INTO task_handoff
                  (id,task_id,expected_revision,checkpoint_id,source_id,target_id,fence,expires_at,status)
                  VALUES(?,?,3,?,?,?,1,?,?)""",
                    (
                        str(uuid4()),
                        str(self.t.task_id),
                        str(cp),
                        str(self.p.actor.id),
                        str(self.dest.actor.id),
                        START.isoformat(),
                        status,
                    ),
                )

    def check_offers(self) -> None:
        with transaction(self.path) as db:
            assert db.execute(
                "SELECT status FROM task_handoff ORDER BY status"
            ).fetchall() == [("rejected",), ("revoked",), ("revoked",)]
            assert db.execute("SELECT count(*) FROM task_checkpoint").fetchone() == (1,)

    def damaged(self) -> tuple[Repair, UUID]:
        r = self.c.runtime
        parent = r.event(b"original")
        old = r.artifact(parent, b"withdrawn").artifact_version_id
        good = r.artifact(r.event(b"live"), b"proof").artifact_version_id
        assert old and good
        with transaction(self.path) as db:
            revision(db, self, 3, (old, good))
        r.retract(parent)
        self.offers()
        return Repair(3, 1, "synthetic repair reason", (("ci", old),)), good


@pytest.fixture
def env(client: Client, rig: Rig) -> Env:
    return Env(client, rig)


@pytest.mark.parametrize("offset", [-1, 0, 1])
@pytest.mark.parametrize("op", ["renew_task", "reacquire_task"])
def test_clock(env: Env, offset: int, op: str) -> None:
    x = env
    assert x.lease() == DENIED
    first = x.start()
    state = x.state()
    assert (state.revision, state.fence, state.owner_id, state.lease_until) == (
        3,
        1,
        x.p.actor.id,
        START + timedelta(seconds=1),
    )
    x.now = START + timedelta(seconds=1 + offset)
    before = dump(x.path)
    lease = x.lease()
    assert isinstance(lease, Lease) and lease.lease_active == (offset < 0)
    assert x.lease(True) == DENIED
    assert x.write(op, expected_revision=2) == x.write(op, expected_fence=2) == DENIED
    assert (
        x.api.execute(
            x.dest.id,
            1,
            x.token,
            x.body(op, expected_revision=3, expected_fence=1, lease_seconds=10),
        )
        == DENIED
    )
    assert before == dump(x.path)
    response = x.write(op)
    if (op == "renew_task") != (offset < 0):
        assert response == DENIED and dump(x.path) == before
        return
    assert isinstance(response, TaskReceipt)
    assert x.state() == replace(
        state,
        revision=4,
        fence=1 if offset < 0 else 2,
        lease_until=x.now + timedelta(days=1),
    )
    snapshot = dump(x.path)
    assert x.write(op) == response and x.write(op, "different") == DENIED
    assert first == x.start() == x.call("get_receipt", command="claim_task")
    assert snapshot == dump(x.path)


def test_limits_and_permissions(env: Env) -> None:
    x = env
    before = dump(x.path)
    for seconds in (0, -1, 86401, True, MAX_INTEGER + 1):
        assert (
            x.call(expected_revision=2, expected_fence=0, lease_seconds=seconds)
            == DENIED
        )
    x.now = datetime.max.replace(tzinfo=UTC)
    assert x.call(expected_revision=2, expected_fence=0) == DENIED and before == dump(
        x.path
    )
    x.now = START
    x.start()
    for grant in x.all.tasks:
        x.approve(Permissions((x.read,), (grant,)))
        assert isinstance(x.lease(), Lease)
        if grant.action != TaskAction.CLAIM:
            assert x.write("renew_task") == DENIED
    x.approve(Permissions((x.c.read,), x.all.tasks))
    assert x.lease() == DENIED
    x.approve(Permissions((x.read,), (replace(x.all.tasks[0], expires_at=START),)))
    assert x.lease() == DENIED
    x.c.allow()
    assert x.lease() == DENIED


def test_transfer(env: Env) -> None:
    x = env
    first = x.start()
    x.offers()
    old = x.state()
    x.c.allow()
    before = dump(x.path)
    assert x.recover() == NO and dump(x.path) == before
    x.now += timedelta(seconds=1)
    assert x.recover(target_profile_id=x.p.id) == NO
    assert x.admin.execute(x.c.key, x.t, "user", x.transfer) == NO
    assert (
        x.admin.execute(USER, replace(x.t, project_id=uuid4()), "user", x.transfer)
        == NO
    )
    for reason in (" ", "가" * 1366):
        assert x.recover(reason=reason) == NO
    assert x.recover(expected_fence=2) == x.recover(expected_revision=2) == NO
    assert x.recover(lease_seconds=0) == x.recover(lease_seconds=86401) == NO
    assert before == dump(x.path)
    x.approve(x.all)
    assert x.recover(target_profile_id=x.p.id) == NO
    ok = x.recover()
    assert isinstance(ok, Receipt)
    assert x.state() == replace(
        old,
        revision=4,
        owner_id=x.dest.actor.id,
        fence=2,
        lease_until=x.now + timedelta(seconds=60),
    )
    assert x.state(3) == old
    x.check_offers()
    committed = dump(x.path)
    assert x.transfer.reason not in str(committed)
    assert (
        x.recover()
        == ok
        == x.admin.lookup(USER, x.t, "transfer", RecoveryOperation.RECOVER)
    )
    assert x.recover(reason="changed") == Failure.CONFLICT
    assert (
        x.recover("other")
        == x.admin.lookup(USER, x.t, "transfer", RecoveryOperation.REPAIR)
        == NO
    )
    assert x.lease() == DENIED and isinstance(x.lease(True), Lease)
    assert x.start() == first and x.write("reacquire_task") == DENIED
    x.user("read")
    assert x.recover() == NO and dump(x.path) == committed


@pytest.mark.parametrize(
    "change", ["rotate", "revoke", "clear", "expire", "restart", "no_read", "no_write"]
)
def test_target(env: Env, change: str) -> None:
    x = env
    x.start()
    x.now += timedelta(seconds=1)
    if change == "rotate":
        x.ids.rotate(USER, x.w, x.dest.id, 1)
    elif change == "revoke":
        x.ids.revoke(USER, x.w, x.dest.id, 1)
    elif change == "clear":
        x.grant(Permissions())
    elif change == "expire":
        x.grant(
            replace(
                x.dest_grants,
                tasks=(replace(x.dest_grants.tasks[0], expires_at=x.now),),
            )
        )
    elif change == "restart":
        ids = AgentIdentities(
            x.rig.path / "server",
            x.rig.client,
            LocalIdentities(x.rig.path / "users"),
            {x.w: OWNER},
        )
        x.admin = TaskRecovery(x.path, ids, lambda: x.now)
    else:
        x.user("write" if change == "no_read" else "read")
    before = dump(x.path)
    assert x.recover() == NO and dump(x.path) == before


def test_repair(env: Env) -> None:
    x = env
    request, good = x.damaged()
    old = x.state()

    def repair(req: Repair) -> Receipt | Failure:
        return x.admin.execute(USER, x.t, "fix", req)

    before = dump(x.path)
    x.now = old.lease_until or START
    x.now -= timedelta(seconds=1)
    assert repair(request) == NO
    x.now += timedelta(seconds=1)
    assert x.recover() == NO and x.write("reacquire_task") == DENIED
    assert x.admin.execute(x.c.key, x.t, "fix", request) == NO
    assert repair(replace(request, expected_fence=2)) == NO
    for refs in (
        (),
        request.removals * 2,
        (("ci", good),),
        (("ci", uuid4()),),
        (("other", request.removals[0][1]),),
    ):
        assert repair(replace(request, removals=refs)) == NO
    assert dump(x.path) == before
    result = repair(request)
    assert isinstance(result, Receipt)
    new = x.state()
    assert new.status is TaskStatus.BLOCKED and new.owner_id is new.lease_until is None
    assert (new.revision, new.fence) == (4, 2) and new.details.blockers
    assert x.state(3) == old
    assert new.details.criteria == (
        replace(old.details.criteria[0], result=Result.NOT_RUN, evidence=(good,)),
    )
    x.check_offers()
    assert (
        repair(request)
        == result
        == x.admin.lookup(USER, x.t, "fix", RecoveryOperation.REPAIR)
    )
    assert request.reason not in str(dump(x.path))
    assert x.write("claim_task", expected_revision=4, expected_fence=2) == DENIED
    r = x.c.runtime
    r.commands.change_task(
        r.user,
        "restart",
        x.t,
        TaskChange(4, 2, TaskStatus.READY, replace(new.details, blockers=())),
    )
    assert isinstance(
        x.write("claim_task", expected_revision=5, expected_fence=2), TaskReceipt
    )
    assert repair(request) == result


@pytest.mark.parametrize(
    "op", ["claim_task", "renew_task", "reacquire_task", "recover"]
)
def test_compete(env: Env, op: str) -> None:
    x = env
    if op != "claim_task":
        x.start()
    if op in ("reacquire_task", "recover"):
        x.now += timedelta(seconds=1)
    gate = Barrier(2)

    def run(key: str) -> object:
        gate.wait(timeout=5)
        if op == "recover":
            return x.recover(key)
        if op == "claim_task":
            return x.call(expected_revision=2, expected_fence=0, request_key=key)
        return x.write(op, key)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(run, ("one", "two")))
    assert sum(isinstance(v, (Receipt, TaskReceipt)) for v in results) == 1
    assert x.state().revision == (3 if op == "claim_task" else 4)


@pytest.mark.parametrize(
    "table", ["task_revision", "task_handoff", "command_receipt", "outbox_event"]
)
@pytest.mark.parametrize("repair", [True, False])
def test_atomic(env: Env, table: str, repair: bool) -> None:
    x = env
    request: Repair | Recover
    if repair:
        request, _ = x.damaged()
    else:
        x.start()
        x.offers()
        request = x.transfer
    x.now += timedelta(seconds=1)
    event = "UPDATE" if table == "task_handoff" else "INSERT"
    with transaction(x.path) as db:
        db.execute(
            f"CREATE TRIGGER forced AFTER {event} ON {table} BEGIN SELECT RAISE(ABORT,'abort'); END"
        )
    before = dump(x.path)
    assert x.admin.execute(USER, x.t, "fail", request) == NO
    assert dump(x.path) == before


def test_wait_target(env: Env) -> None:
    x = env
    x.start()
    started = Event()

    def run() -> object:
        started.set()
        return x.recover()

    with ThreadPoolExecutor(1) as pool:
        with transaction(x.path):
            pending = pool.submit(run)
            assert started.wait(2)
            x.now += timedelta(seconds=1)
            x.ids.replace_grants(USER, x.dest, ())
        assert pending.result() == NO


@pytest.mark.parametrize(
    "status",
    [
        TaskStatus.PROPOSED,
        TaskStatus.CANCELLED,
        TaskStatus.COMPLETED,
        TaskStatus.BLOCKED,
        TaskStatus.READY,
    ],
)
def test_disallowed_states(env: Env, status: TaskStatus) -> None:
    x = env
    with transaction(x.path) as db:
        _write_revision(
            db,
            TaskState(
                x.t,
                x.details,
                status,
                3,
                fence=MAX_INTEGER if status is TaskStatus.READY else 1,
            ),
        )
    before = dump(x.path)
    fence = x.state().fence
    for op in ("claim_task", "renew_task", "reacquire_task"):
        assert x.write(op, expected_fence=fence) == DENIED
    assert x.recover(expected_fence=fence) == NO and x.lease() == DENIED
    assert dump(x.path) == before


def test_restart_and_restore(env: Env) -> None:
    x = env
    result = x.start()
    ids = AgentIdentities(
        x.rig.path / "server",
        x.rig.client,
        LocalIdentities(x.rig.path / "users"),
        {x.w: OWNER},
    )
    x.api = TaskAdapter(x.path, ids, lambda: x.now)
    assert x.call("get_receipt", command="claim_task") == DENIED
    ids.replace_permissions(
        USER, x.p, x.all, expected=ids.permission_snapshot(USER, x.p), path=x.path
    )
    assert x.start() == result
    root = x.path.parent
    service = BackupService(root)
    backup, restored = root.with_name("backup"), root.with_name("restored")
    assert service.backup(backup).schema_version == 11
    service.restore(backup, restored)
    path = restored / x.path.name
    before = dump(path)
    assert (
        TaskRecovery(path, x.ids, lambda: START + timedelta(seconds=1)).execute(
            USER, x.t, "r", x.transfer
        )
        == NO
    )
    assert (
        TaskAdapter(path, x.ids).execute(x.p.id, 1, x.c.key, x.body("get_receipt"))
        == DENIED
    )
    assert dump(path) == before


@pytest.mark.parametrize("cross_scope", [True, False])
def test_ambiguous_or_foreign_removal(env: Env, cross_scope: bool) -> None:
    x = env
    r = x.c.runtime
    if cross_scope:
        r = replace(r, scope=r.other)
    event = r.event(b"origin")
    version = r.artifact(event, b"obsolete").artifact_version_id
    assert version
    with transaction(x.path) as db:
        revision(db, x, 3, (version,) if cross_scope else (version, version))
    r.retract(event)
    before = dump(x.path)
    assert (
        x.admin.execute(USER, x.t, "fix", Repair(3, 1, "test", (("ci", version),)))
        == NO
    )
    assert dump(x.path) == before


def test_retained_and_replay_evidence(env: Env) -> None:
    x = env
    r = x.c.runtime
    origins = (r.event(b"A"), r.event(b"B"), r.event(b"C"))
    a, b, c = (
        r.artifact(e, v).artifact_version_id
        for e, v in zip(origins, (b"1", b"2", b"3"), strict=True)
    )
    assert a and b and c
    with transaction(x.path) as db:
        revision(db, x, 3, (a, b, c))
    r.retract(origins[0])
    r.retract(origins[1])
    one = Repair(3, 1, "review", (("ci", a),))
    before = dump(x.path)
    assert x.admin.execute(USER, x.t, "repair", one) == NO and dump(x.path) == before
    both = replace(one, removals=(*one.removals, ("ci", b)))
    saved = x.admin.execute(USER, x.t, "repair", both)
    assert isinstance(saved, Receipt)
    assert x.admin.execute(USER, x.t, "repair", one) == Failure.CONFLICT
    r.retract(origins[2])
    assert x.admin.execute(USER, x.t, "repair", both) == NO
    assert x.admin.lookup(USER, x.t, "repair", RecoveryOperation.REPAIR) == NO


def test_recovery_replay_after_unrelated_change(env: Env) -> None:
    x = env
    x.start()
    x.now += timedelta(seconds=1)
    saved = x.recover()
    assert isinstance(saved, Receipt)
    with transaction(x.path) as db:
        revision(db, x, 5, (uuid4(),), True)
    before = dump(x.path)
    assert (
        saved
        == x.recover()
        == x.admin.lookup(USER, x.t, "transfer", RecoveryOperation.RECOVER)
    )
    assert x.recover("new", expected_revision=5, expected_fence=3) == NO
    assert dump(x.path) == before


def test_claim_evidence_and_restart_visibility(env: Env) -> None:
    x = env
    r = x.c.runtime
    origin = r.event(b"origin")
    version = r.artifact(origin, b"proof").artifact_version_id
    assert version
    ready = x.state()
    details = replace(
        ready.details,
        criteria=(replace(ready.details.criteria[0], evidence=(version,)),),
    )
    with transaction(x.path) as db:
        _write_revision(db, replace(ready, revision=3, details=details))
    first = x.write("claim_task", expected_fence=0)
    assert isinstance(first, TaskReceipt)
    assert x.call("get_receipt", command="claim_task", request_key="next") == first
    r.retract(origin)
    before = dump(x.path)
    assert x.write("claim_task", expected_fence=0) == DENIED
    assert x.call("get_receipt", command="claim_task", request_key="next") == DENIED
    assert x.write("renew_task", expected_revision=4) == DENIED
    x.now += timedelta(days=1)
    assert x.write("reacquire_task", expected_revision=4) == DENIED
    assert x.recover(expected_revision=4) == NO
    assert dump(x.path) == before


def test_target_revocation_serializes_with_recovery(env: Env) -> None:
    x = env
    x.start()
    entered, release, started = Event(), Event(), Event()

    def clock() -> datetime:
        entered.set()
        assert release.wait(5)
        return START + timedelta(seconds=1)

    x.admin = TaskRecovery(x.path, x.ids, clock)

    def revoke() -> None:
        started.set()
        x.ids.replace_grants(USER, x.dest, ())

    with ThreadPoolExecutor(2) as pool:
        pending = pool.submit(x.recover)
        assert entered.wait(3)
        clear = pool.submit(revoke)
        assert started.wait(3) and not clear.done()
        release.set()
        receipt = pending.result()
        assert isinstance(receipt, Receipt)
        clear.result()
    assert x.lease(True) == DENIED
    assert x.admin.lookup(USER, x.t, "transfer", RecoveryOperation.RECOVER) == receipt
