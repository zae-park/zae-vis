"""Real internal handoff commands against synthetic local profiles and SQLite."""

import json
import os
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from threading import Barrier, Event
from uuid import UUID, uuid4

import pytest
from test_agent_access import Client
from test_agent_identity import OWNER, USER, Rig
from test_context_access import read as context
from test_context_required import approve
from test_task_adapter import DENIED, dump
from test_task_lease import START, Env
from test_task_progress import CONFLICT, CP, FINISH, UPDATE, params, proof, write
from test_task_visibility import revision

from zaevis.domain.command import Receipt
from zaevis.domain.evidence import SourceDisposition, SourceTarget
from zaevis.domain.task_access import Permissions
from zaevis.domain.work import Handoff, TaskStatus
from zaevis.infrastructure.evidence import SQLiteEvidenceRepository
from zaevis.infrastructure.sqlite import transaction
from zaevis.infrastructure.work import (
    SQLiteWorkRepository,
    _insert_offer,  # pyright: ignore[reportPrivateUsage]
)
from zaevis.interfaces import task_adapter_v12 as adapter
from zaevis.interfaces.agent_identity import AgentIdentities
from zaevis.interfaces.agent_result_v12 import Detail, Lease, Offers, TaskReceipt
from zaevis.interfaces.context_access import Snapshot
from zaevis.interfaces.local_auth import LocalIdentities

pytest_plugins = ("test_agent_access",)
OFFER = "offer_handoff"
ACCEPT = "accept_handoff"
END = "end_handoff"


class Pair(Env):
    def __init__(self, client: Client, rig: Rig):
        super().__init__(client, rig)
        self.rights = Permissions(
            self.dest_grants.legacy,
            tuple(replace(g, actor_id=self.dest.actor.id) for g in self.all.tasks),
        )
        self.grant(self.rights)
        assert isinstance(
            self.call(expected_revision=2, expected_fence=0, lease_seconds=60),
            TaskReceipt,
        )
        self.repo = SQLiteWorkRepository(self.path)
        self.cp = self.checkpoint("initial")

    def checkpoint(self, key: str, n: int = 3, **notes: object) -> UUID:
        cp = write(
            self,
            CP,
            n,
            request_key=key,
            notes={"summary": "가격 검토", "remaining": ["검증"], **notes},
        )
        assert isinstance(cp, TaskReceipt)
        return cp.target_id

    def run(self, op: str, target: bool = True, /, **fields: object) -> object:
        raw = json.dumps(
            {
                "version": "1.2",
                "workspace_id": str(self.w),
                "project_id": str(self.t.project_id),
                "task_id": str(self.t.task_id),
                "operation": op,
                **fields,
            }
        ).encode()
        return self.api.execute(
            self.dest.id if target else self.p.id,
            1,
            self.token if target else self.c.key,
            raw,
        )

    def offer(self, key: str = "offer", /, **fields: object) -> object:
        return self.run(
            OFFER,
            False,
            **{
                "expected_revision": 3,
                "expected_fence": 1,
                "checkpoint_id": str(self.cp),
                "target_profile_id": str(self.dest.id),
                "offer_seconds": 30,
                "request_key": key,
                **fields,
            },
        )

    def sent(self, key: str = "offer", /, **fields: object) -> UUID:
        result = self.offer(key, **fields)
        assert isinstance(result, TaskReceipt) and result.outcome == "offered"
        assert (
            result.before_revision is result.after_revision is None
            and result.aggregate_id == self.t.task_id
        )
        return result.target_id

    def accept(self, key: UUID, request: str = "accept", **fields: object) -> object:
        return self.run(
            ACCEPT,
            **{
                "expected_revision": 3,
                "offer_id": str(key),
                "lease_seconds": 75,
                "request_key": request,
                **fields,
            },
        )

    def end(
        self, key: UUID, target: bool = False, request: str = "end", **fields: object
    ) -> object:
        return self.run(
            END,
            target,
            **{
                "expected_revision": 3,
                "offer_id": str(key),
                "outcome": "rejected" if target else "revoked",
                "request_key": request,
                **fields,
            },
        )

    def get(self, key: UUID, target: bool = True) -> Detail:
        item = self.run("get_handoff", target, offer_id=str(key))
        assert isinstance(item, Detail)
        return item

    def page(self, target: bool = True, **fields: object) -> Offers:
        result = self.run("list_handoffs", target, **fields)
        assert isinstance(result, Offers)
        return result


@pytest.fixture
def x(client: Client, rig: Rig) -> Pair:
    return Pair(client, rig)


def test_document(x: Pair) -> None:
    version = proof(x, '{"가격":1900}'.encode())
    assert isinstance(write(x, UPDATE, version=version), TaskReceipt)
    cp = x.checkpoint(
        "price",
        4,
        artifacts=[str(version)],
        tests=[{"name": "가격", "result": "passed"}],
    )
    old = x.state()
    key = x.sent(expected_revision=4, checkpoint_id=str(cp))
    assert x.state() == old
    before = dump(x.path)
    detail = x.get(key)
    assert detail == x.get(key, False) and detail.availability == "available"
    assert (
        detail.checkpoint.notes.artifacts == (version,)
        and detail.checkpoint.notes.tests[0].result == "passed"
    )
    listing = x.page()
    assert listing.items[0].offer_id == key and listing.next is None
    for hidden in (
        "source_id",
        "target_id",
        "fence",
        "lease_until",
        "grant",
        str(x.p.actor.id),
        str(x.dest.actor.id),
    ):
        assert hidden not in detail.model_dump_json() + listing.model_dump_json()
    assert "notes" not in listing.model_dump_json() and dump(x.path) == before
    receipt = x.accept(key, expected_revision=4)
    assert (
        isinstance(receipt, TaskReceipt)
        and receipt.outcome == "accepted"
        and receipt.result_ref
    )
    assert (
        receipt.target_id,
        receipt.aggregate_id,
        receipt.before_revision,
        receipt.after_revision,
    ) == (key, x.t.task_id, 4, 5)
    assert x.state() == replace(
        old,
        owner_id=x.dest.actor.id,
        revision=5,
        fence=2,
        lease_until=START + timedelta(seconds=75),
    )
    original = x.repo.get_checkpoint(x.t, cp)
    successor = x.repo.get_checkpoint(x.t, receipt.result_ref)
    assert (
        original
        and successor
        and original.notes == successor.notes
        and successor.task == x.state()
    )
    assert original.task == old and successor.created_by == x.dest.actor.id
    assert (
        x.get(key).accepted_checkpoint_id == successor.id
        and x.get(key).availability == "closed"
    )
    assert (
        x.lease() == DENIED
        and x.write("renew_task", expected_revision=5, expected_fence=2) == DENIED
    )
    lease = x.lease(True)
    assert isinstance(lease, Lease) and lease.fence == 2
    snapshot = context(replace(x.c, profile=x.dest, key=x.token), x.t, 5)
    assert isinstance(snapshot, Snapshot) and snapshot.task == x.state()
    assert isinstance(
        x.run(
            UPDATE,
            request_key="progress",
            expected_revision=5,
            expected_fence=2,
            **params(UPDATE, version),
        ),
        TaskReceipt,
    )
    assert isinstance(
        x.run(FINISH, request_key="done", expected_revision=6, expected_fence=2),
        TaskReceipt,
    )
    assert x.state().status is TaskStatus.COMPLETED
    before = dump(x.path)
    assert x.accept(key, expected_revision=4) == receipt
    assert x.accept(key, expected_revision=4, lease_seconds=1) == CONFLICT
    assert x.accept(key, "again", expected_revision=4) == DENIED
    assert x.sent(expected_revision=4, checkpoint_id=str(cp)) == key
    assert x.run("get_receipt", command=ACCEPT, request_key="accept") == receipt
    assert dump(x.path) == before


@pytest.mark.parametrize(
    "field",
    [
        "expected_revision",
        "expected_fence",
        "checkpoint_id",
        "target_profile_id",
        "offer_seconds",
        "actor_id",
        "task_id",
        "project_id",
        "workspace_id",
    ],
)
def test_invalid_offer(x: Pair, field: str) -> None:
    bad = (
        61
        if field == "offer_seconds"
        else 2
        if field.startswith("expected")
        else str(uuid4())
    )
    before = dump(x.path)
    assert x.offer(**{field: bad}) == x.offer(target_profile_id=str(x.p.id)) == DENIED
    assert dump(x.path) == before


@pytest.mark.parametrize("side", ["source", "target"])
@pytest.mark.parametrize("change", ["rotate", "revoke", "clear", "expire", "read"])
def test_peer(x: Pair, side: str, change: str) -> None:
    key = x.sent()
    profile = x.dest if side == "target" else x.p
    rights = x.rights if side == "target" else x.all
    if change == "rotate":
        x.ids.rotate(USER, x.w, profile.id, 1)
    elif change == "revoke":
        x.ids.revoke(USER, x.w, profile.id, 1)
    elif change == "clear":
        x.ids.replace_grants(USER, profile, ())
    else:
        new = (
            replace(rights, legacy=())
            if change == "read"
            else replace(
                rights, tasks=tuple(replace(g, expires_at=START) for g in rights.tasks)
            )
        )
        (x.grant if side == "target" else x.approve)(new)
    before = dump(x.path)
    assert x.offer("another") == x.accept(key) == DENIED
    if side == "source":
        assert x.get(key).availability == "stale"
        assert x.run("get_handoff", False, offer_id=str(key)) == DENIED
    else:
        assert (
            x.run("list_handoffs") == x.run("get_handoff", offer_id=str(key)) == DENIED
        )
        assert x.get(key, False).availability == "stale"
    assert dump(x.path) == before


@pytest.mark.parametrize("seconds", [29, 30, 31])
def test_expiry(x: Pair, seconds: int) -> None:
    key = x.sent()
    old = x.state()
    x.now += timedelta(seconds=seconds)
    before = dump(x.path)
    assert x.get(key).availability == ("expired" if seconds >= 30 else "available")
    assert x.get(key).status == "offered" and dump(x.path) == before
    result = x.accept(key)
    assert isinstance(result, TaskReceipt)
    if seconds >= 30:
        assert (
            result.outcome == "expired"
            and result.result_ref
            is result.before_revision
            is result.after_revision
            is None
        )
        assert x.state() == old and x.get(key).status == "expired"
        with transaction(x.path) as db:
            assert db.execute("SELECT count(*) FROM task_checkpoint").fetchone() == (1,)
    else:
        assert result.outcome == "accepted"
    assert x.accept(key) == result and x.accept(key, "new") == x.end(key) == DENIED


def test_stale_and_recovery(x: Pair) -> None:
    key = x.sent()
    other = x.sent("other")
    assert isinstance(x.write("renew_task"), TaskReceipt)
    assert x.get(key).availability == "stale" and x.get(key).status == "offered"
    assert x.accept(key) == DENIED
    assert x.offer("old", expected_revision=4) == DENIED
    result = x.end(key, True)
    assert isinstance(result, TaskReceipt) and result.outcome == "rejected"
    assert (
        x.end(key, True) == result
        and x.end(key, True, "again") == x.accept(key) == DENIED
    )
    x.now += timedelta(days=1)
    assert isinstance(x.recover(expected_revision=4), Receipt)
    assert x.get(key).status == "rejected" and x.get(other).status == "revoked"


def test_pagination_and_hidden(x: Pair) -> None:
    r = x.c.runtime
    origin = r.event(b"price")
    version = r.artifact(origin, b"price table").artifact_version_id
    hidden = x.sent(
        "hidden", checkpoint_id=str(x.checkpoint("private", artifacts=[str(version)]))
    )
    keys = sorted(x.sent(str(i)) for i in range(4))
    assert len(x.page().items) == 5
    r.retract(origin)
    before = dump(x.path)
    assert (
        x.run("get_handoff", offer_id=str(hidden))
        == x.run("list_handoffs", after=str(hidden))
        == DENIED
    )
    assert (
        x.run("list_handoffs", after=str(uuid4()))
        == x.run("list_handoffs", limit=101)
        == DENIED
    )
    assert x.run("list_handoffs", limit=0) == DENIED
    first = x.page(limit=2)
    assert first.next == keys[1]
    last = x.page(limit=2, after=str(first.next))
    assert [
        i.offer_id for i in (*first.items, *last.items)
    ] == keys and last.next is None
    assert not x.page(after=str(keys[-1])).items and not x.page(target=False).items
    assert x.accept(hidden) == x.offer("hidden", offer_seconds=10) == DENIED
    assert dump(x.path) == before
    terminal = x.end(hidden)
    assert isinstance(terminal, TaskReceipt) and terminal.outcome == "revoked"
    assert x.end(hidden) == terminal and x.end(hidden, request="other") == DENIED


def test_third_actor(x: Pair) -> None:
    key = x.sent()
    profile = x.ids.register(USER, x.w)
    rights = Permissions(
        (replace(x.read, actor_id=profile.actor.id),),
        tuple(replace(g, actor_id=profile.actor.id) for g in x.all.tasks),
    )
    x.ids.replace_permissions(
        USER, profile, rights, expected=Permissions(), path=x.path
    )
    x.dest = profile
    x.token = x.rig.client.read(profile.id, 1)
    assert not x.page().items
    assert (
        x.run("get_handoff", offer_id=str(key))
        == x.accept(key)
        == x.end(key, True)
        == DENIED
    )
    assert x.run("list_handoffs", after=str(key)) == DENIED


@pytest.mark.parametrize(
    ("command", "table"),
    [
        (cmd, table)
        for cmd in (OFFER, ACCEPT, END)
        for table in (
            "task_handoff",
            "command_receipt",
            "command_audit",
            "outbox_event",
        )
    ]
    + [(ACCEPT, "task_revision"), (ACCEPT, "task_checkpoint")],
)
def test_rollback(x: Pair, command: str, table: str) -> None:
    key = x.sent()
    event = "UPDATE" if table == "task_handoff" and command != OFFER else "INSERT"
    with transaction(x.path) as db:
        db.execute(
            f"CREATE TRIGGER fail AFTER {event} ON {table} BEGIN SELECT RAISE(ABORT,'failure'); END"
        )
    before = dump(x.path)
    result = (
        x.offer("another")
        if command == OFFER
        else x.accept(key)
        if command == ACCEPT
        else x.end(key)
    )
    assert result == DENIED and dump(x.path) == before


@pytest.mark.parametrize(
    "other", ["same", "second", "renew", "update", "finish", "end"]
)
def test_race(x: Pair, other: str) -> None:
    assert isinstance(write(x, UPDATE, version=proof(x)), TaskReceipt)
    cp = x.checkpoint("current", 4)
    key = x.sent(expected_revision=4, checkpoint_id=str(cp))
    alternate = x.sent("second", expected_revision=4, checkpoint_id=str(cp))
    gate = Barrier(2)

    def run(op: str) -> object:
        gate.wait(timeout=4)
        if op == "renew":
            return x.write("renew_task", expected_revision=4)
        if op == "update":
            return write(x, UPDATE, 4, request_key="change")
        if op == "finish":
            return write(x, FINISH, 4)
        if op == "end":
            return x.end(key, expected_revision=4)
        return x.accept(alternate if op == "second" else key, op, expected_revision=4)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(run, ("accept", other)))
    assert sum(isinstance(v, TaskReceipt) for v in results) == 1
    assert x.state().revision in (4, 5)
    assert x.get(alternate).availability != "available" or x.state().revision == 4


def test_source_lease_only(x: Pair) -> None:
    key = uuid4()
    with transaction(x.path) as db:
        _insert_offer(
            db,
            Handoff(
                key,
                x.t,
                x.cp,
                3,
                x.p.actor.id,
                x.dest.actor.id,
                1,
                START + timedelta(seconds=90),
            ),
        )
    x.now += timedelta(seconds=60)
    assert x.get(key).availability == "stale" and x.accept(key) == DENIED
    assert isinstance(x.end(key), TaskReceipt)


def test_restart_historical(x: Pair) -> None:
    key = x.sent()
    other = x.sent("other")
    assert (
        x.accept(key, expected_revision=4)
        == x.run(
            ACCEPT,
            False,
            expected_revision=3,
            offer_id=str(key),
            lease_seconds=75,
            request_key="a",
        )
        == DENIED
    )
    receipt = x.accept(key)
    assert isinstance(receipt, TaskReceipt)
    assert x.get(other).availability == "stale"
    end = x.end(other, True)
    assert isinstance(end, TaskReceipt)
    with transaction(x.path) as db:
        revision(db, x, 5, (uuid4(),), True)
    x.ids = AgentIdentities(
        x.rig.path / "server",
        x.rig.client,
        LocalIdentities(x.rig.path / "users"),
        {x.w: OWNER},
    )
    x.api = adapter.TaskAdapter(x.path, x.ids, lambda: START + timedelta(days=1))
    assert x.accept(key) == x.offer() == x.end(other, True) == DENIED
    x.approve(x.all)
    x.grant(x.rights)
    assert x.accept(key) == receipt and x.sent() == key and x.end(other, True) == end
    assert x.offer(offer_seconds=1) == x.end(other, True, outcome="expired") == CONFLICT


def test_decision(x: Pair) -> None:
    r = x.c.runtime
    d = approve(x.c, r.scope, "price", decision=True)
    cp = x.checkpoint("d", decisions=[{"asset_id": str(d), "revision": 1}])
    key = x.sent(checkpoint_id=str(cp))
    approve(x.c, r.scope, "new", decision=True, target=d)
    assert (
        x.offer("next", checkpoint_id=str(cp))
        == x.accept(key)
        == x.run("get_handoff", offer_id=str(key))
        == DENIED
    )
    assert not x.page().items and isinstance(x.end(key), TaskReceipt)


@pytest.mark.parametrize("change", ["clock", "rotation", "grant", "evidence"])
def test_wait_accept(x: Pair, change: str) -> None:
    r = x.c.runtime
    event = r.event(b"original")
    version = r.artifact(event, b"table").artifact_version_id
    key = x.sent(checkpoint_id=str(x.checkpoint("data", artifacts=[str(version)])))
    started = Event()

    def run() -> object:
        started.set()
        return x.accept(key)

    with ThreadPoolExecutor(1) as pool:
        with transaction(x.path) as db:
            pending = pool.submit(run)
            assert started.wait(3)
            if change == "clock":
                x.now += timedelta(seconds=30)
            elif change == "rotation":
                x.ids.rotate(USER, x.w, x.dest.id, 1)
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
        result = pending.result()
        if change == "clock":
            assert isinstance(result, TaskReceipt) and result.outcome == "expired"
        else:
            assert result == DENIED
    assert x.state().revision == 3


def test_recovery_race(x: Pair) -> None:
    key = x.sent()
    x.now += timedelta(seconds=60)
    gate = Barrier(2)

    def run(recovery: bool) -> object:
        gate.wait(timeout=5)
        return x.recover() if recovery else x.accept(key)

    with ThreadPoolExecutor(2) as pool:
        recovery, accept = pool.map(run, [True, False])
    assert isinstance(recovery, Receipt) and x.state().revision == 4
    assert (
        accept == DENIED
        or isinstance(accept, TaskReceipt)
        and accept.outcome == "expired"
    )


def test_crash(x: Pair, monkeypatch: pytest.MonkeyPatch) -> None:
    if sys.platform != "linux":
        pytest.skip("Linux fork crash simulation")
    key = x.sent()
    before = dump(x.path)
    original = adapter._record  # pyright: ignore[reportPrivateUsage]

    def crash(db: sqlite3.Connection, receipt: Receipt) -> None:
        original(db, receipt)
        os._exit(71)

    pid = os.fork()
    if not pid:
        try:
            x.approve(x.all)
            x.grant(x.rights)
            monkeypatch.setattr(adapter, "_record", crash)
            x.accept(key)
        finally:
            os._exit(72)
    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 71
    assert dump(x.path) == before and isinstance(x.accept(key), TaskReceipt)
