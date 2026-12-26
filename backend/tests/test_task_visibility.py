"""Synthetic revisions and handoffs in the real v11 ledger, never production handlers."""

import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from test_agent_access import Client
from test_task_adapter import DENIED, Case, dump

from zaevis.domain.command import CommandResult, Outcome
from zaevis.domain.evidence import SourceDisposition, SourceTarget
from zaevis.domain.work import (
    AcceptanceCriterion,
    CheckpointNotes,
    Result,
    TaskDetails,
    TaskState,
    TaskStatus,
)
from zaevis.infrastructure.managed_files import managed_path
from zaevis.infrastructure.sqlite import transaction
from zaevis.infrastructure.work import _write_revision  # pyright: ignore[reportPrivateUsage]
from zaevis.infrastructure.work_codec import dump_notes
from zaevis.interfaces import agent_contract_v12 as draft
from zaevis.interfaces import task_adapter_v12 as adapter
from zaevis.interfaces.agent_result_v12 import Failure, TaskReceipt
from zaevis.ports.work import WorkAccess

pytest_plugins = ("test_agent_access",)


@pytest.fixture
def x(client: Client) -> Case:
    case = Case(client)
    case.approve(case.all)
    return case


def revision(
    db: sqlite3.Connection, x: Case, n: int, refs: tuple[UUID, ...], other: bool = False
) -> None:
    criterion = AcceptanceCriterion(
        "ci", "run", Result.PASSED if refs else Result.NOT_RUN, refs
    )
    details = TaskDetails("do", criteria=(criterion,))
    _write_revision(
        db,
        TaskState(
            x.t,
            details,
            TaskStatus.IN_PROGRESS,
            n,
            uuid4() if other else x.p.actor.id,
            datetime.now(UTC) + timedelta(hours=-1 if other else 1),
            n - 2,
        ),
    )


def update(x: Case, *refs: UUID, name: str = "ci") -> TaskReceipt | Failure:
    return x.call(
        "update_task",
        expected_revision=3,
        expected_fence=1,
        criterion_results=[
            {
                "criterion_id": name,
                "result": "passed" if refs else "not_run",
                "evidence_artifact_version_ids": list(map(str, refs)),
            }
        ],
    )


def install(
    x: Case, mp: pytest.MonkeyPatch, forced: tuple[UUID, ...] | None = None
) -> None:
    def apply(
        db: sqlite3.Connection, req: draft.Mutation, access: WorkAccess
    ) -> CommandResult:
        assert isinstance(req, draft.Update)
        refs = req.criterion_results[0].evidence_artifact_version_ids
        revision(db, x, 4, refs if forced is None else forced)
        return CommandResult(
            req.task_id, before_revision=3, after_revision=4, aggregate_id=req.task_id
        )

    mp.setattr(adapter, "_apply", apply)


@pytest.mark.parametrize("damage", ["withdraw", "correct", "corrupt", "missing"])
@pytest.mark.parametrize("replace_old", [True, False])
def test_remove(
    x: Case, monkeypatch: pytest.MonkeyPatch, damage: str, replace_old: bool
) -> None:
    r = x.c.runtime
    origin = r.event(b"origin")
    old = r.artifact(origin, b"first")
    original = old.artifact_version_id
    new = r.artifact(r.event(b"other"), b"second").artifact_version_id
    assert original and new
    with transaction(x.path) as db:
        revision(db, x, 3, (original,))
        history = db.execute("SELECT * FROM task_revision WHERE revision=3").fetchall()
    if damage == "withdraw":
        r.retract(origin)
    elif damage == "correct":
        r.commands.change_source(
            r.user,
            "correct",
            r.scope,
            SourceDisposition(
                SourceTarget.from_ref(origin),
                SourceTarget.from_ref(r.event(b"corrected")),
            ),
        )
    else:
        file = r.root / managed_path(old.observed_hash)
        if damage == "missing":
            file.unlink()
        else:
            file.write_bytes(b"bad")
    install(x, monkeypatch)
    before = dump(x.path)
    assert (
        update(x, original) == update(x, uuid4()) == update(x, name="unknown") == DENIED
    )
    assert dump(x.path) == before
    refs = (new,) if replace_old else ()
    first = update(x, *refs)
    assert isinstance(first, TaskReceipt) and (
        first.before_revision,
        first.after_revision,
    ) == (3, 4)
    assert first == update(x, *refs) == x.call("get_receipt", command="update_task")
    with transaction(x.path) as db:
        assert (
            db.execute("SELECT * FROM task_revision WHERE revision=3").fetchall()
            == history
        )
    x.c.allow()
    assert update(x, *refs) == DENIED


def test_unrelated_revision(x: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    r = x.c.runtime
    source = r.event(b"original")
    ref = r.artifact(source, b"proof").artifact_version_id
    assert ref
    with transaction(x.path) as db:
        revision(db, x, 3, ())
    install(x, monkeypatch)
    first = update(x, ref)
    assert isinstance(first, TaskReceipt)
    with transaction(x.path) as db:
        revision(db, x, 5, (uuid4(),), True)
    before = dump(x.path)
    assert first == x.call("get_receipt", command="update_task") == update(x, ref)
    assert update(x) == Failure(
        version="1.2", code="IDEMPOTENCY_CONFLICT", retryable=False
    )
    assert dump(x.path) == before
    r.retract(source)
    assert (
        update(x, ref)
        == update(x)
        == x.call("get_receipt", command="update_task")
        == DENIED
    )


def offer(
    x: Case,
    target: bool,
    expired: bool,
    bad_current: bool,
    *,
    expires_at: datetime | None = None,
) -> UUID:
    actor = x.p.actor.id
    source, dest = (uuid4(), actor) if target else (actor, uuid4())
    key, cp = uuid4(), uuid4()
    with transaction(x.path) as db:
        revision(db, x, 3, (uuid4(),) if bad_current else ())
        notes = CheckpointNotes("hidden", artifacts=(uuid4(),))
        db.execute(
            "INSERT INTO task_checkpoint VALUES(?,?,?,?,?)",
            (str(cp), str(x.t.task_id), 3, str(source), dump_notes(notes)),
        )
        db.execute(
            """INSERT INTO task_handoff(id,task_id,expected_revision,checkpoint_id,source_id,target_id,fence,expires_at,status)
        VALUES(?,?,3,?,?,?,1,?,'offered')""",
            (
                str(key),
                str(x.t.task_id),
                str(cp),
                str(source),
                str(dest),
                (
                    expires_at
                    or datetime.now(UTC) + timedelta(minutes=-1 if expired else 1)
                ).isoformat(),
            ),
        )
    return key


@pytest.mark.parametrize("outcome", ["rejected", "revoked", "expired"])
@pytest.mark.parametrize("bad_current", [False, True])
def test_end(
    x: Case, monkeypatch: pytest.MonkeyPatch, outcome: str, bad_current: bool
) -> None:
    key = offer(x, outcome == "rejected", outcome == "expired", bad_current)

    def end(
        value: str = outcome, revision: int = 3, identity: UUID = key
    ) -> TaskReceipt | Failure:
        return x.call(
            "end_handoff",
            offer_id=str(identity),
            expected_revision=revision,
            outcome=value,
        )

    terminal = outcome

    def apply(
        db: sqlite3.Connection, req: draft.Mutation, access: WorkAccess
    ) -> CommandResult:
        db.execute("UPDATE task_handoff SET status=? WHERE id=?", (terminal, str(key)))
        return CommandResult(key, Outcome(terminal), aggregate_id=req.task_id)

    monkeypatch.setattr(adapter, "_apply", apply)
    before = dump(x.path)
    assert end(revision=2) == end(identity=uuid4()) == DENIED
    if outcome != "expired":
        terminal = "rejected" if outcome == "revoked" else "revoked"
        assert end(terminal) == DENIED
        terminal = "expired"
        assert end() == DENIED
    else:
        terminal = "revoked"
        assert end(terminal) == DENIED
    assert dump(x.path) == before
    terminal = outcome
    first = end()
    assert (
        isinstance(first, TaskReceipt)
        and first.result_ref is None
        and first.outcome == outcome
    )
    assert first == end() == x.call("get_receipt", command="end_handoff")
    x.c.allow()
    assert end() == DENIED


def test_cross_scope_and_substitution(x: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    r = x.c.runtime
    sibling = replace(r, scope=r.other)
    ref = sibling.artifact(sibling.event(b"peer"), b"other project").artifact_version_id
    valid = r.artifact(r.event(b"local"), b"proof").artifact_version_id
    assert ref and valid
    with transaction(x.path) as db:
        revision(db, x, 3, (uuid4(),))
    before = dump(x.path)
    install(x, monkeypatch)
    assert update(x, ref) == DENIED
    install(x, monkeypatch, ())
    assert update(x, valid) == DENIED
    assert dump(x.path) == before


@pytest.mark.parametrize("bad_current", [False, True])
def test_strict(x: Case, monkeypatch: pytest.MonkeyPatch, bad_current: bool) -> None:
    key = offer(x, True, False, bad_current)
    with transaction(x.path) as db:
        cp = db.execute(
            "SELECT checkpoint_id FROM task_handoff WHERE id=?", (str(key),)
        ).fetchone()[0]

    def forbidden(
        db: sqlite3.Connection, req: draft.Mutation, access: WorkAccess
    ) -> CommandResult:
        raise AssertionError("invalid evidence reached mutation")

    monkeypatch.setattr(adapter, "_apply", forbidden)
    before = dump(x.path)
    assert x.call("accept_handoff", offer_id=str(key), expected_revision=3) == DENIED
    assert x.call("offer_handoff", checkpoint_id=cp, expected_revision=3) == DENIED
    if bad_current:
        for op in ("renew_task", "finish_task", "create_checkpoint"):
            assert x.call(op, expected_revision=3) == DENIED
    assert dump(x.path) == before


@pytest.mark.parametrize("offset", [-1, 0, 1], ids=["before", "at", "after"])
@pytest.mark.parametrize(
    ("role", "requested", "before", "expired"),
    [
        ("source", "rejected", None, None),
        ("source", "revoked", "revoked", "expired"),
        ("source", "expired", None, "expired"),
        ("target", "rejected", "rejected", "expired"),
        ("target", "revoked", None, None),
        ("target", "expired", None, "expired"),
    ],
)
def test_end_expiry_role(
    x: Case,
    monkeypatch: pytest.MonkeyPatch,
    role: str,
    requested: str,
    before: str | None,
    expired: str | None,
    offset: int,
) -> None:
    boundary = datetime(2030, 1, 1, tzinfo=UTC)
    now = boundary + timedelta(seconds=offset)
    x.api = adapter.TaskAdapter(x.path, x.ids, lambda: now)
    key = offer(x, role == "target", False, True, expires_at=boundary)
    calls: list[str] = []

    def apply(
        db: sqlite3.Connection, req: draft.Mutation, access: WorkAccess
    ) -> CommandResult:
        assert isinstance(req, draft.End) and access.now == now
        calls.append(req.outcome)
        terminal = Outcome.EXPIRED if access.now >= boundary else Outcome(req.outcome)
        db.execute(
            "UPDATE task_handoff SET status=? WHERE id=?", (terminal, str(req.offer_id))
        )
        return CommandResult(req.offer_id, terminal, aggregate_id=req.task_id)

    def end(request_key: str = "same") -> TaskReceipt | Failure:
        return x.call(
            "end_handoff",
            request_key=request_key,
            offer_id=str(key),
            expected_revision=3,
            outcome=requested,
        )

    monkeypatch.setattr(adapter, "_apply", apply)
    initial = dump(x.path)
    result = end()
    expected = before if offset < 0 else expired
    if expected is None:
        assert calls == []
        assert result == DENIED
        assert dump(x.path) == initial
        return
    assert isinstance(result, TaskReceipt) and result.outcome == expected
    assert result.target_id == key and result.result_ref is None
    committed = dump(x.path)
    assert result == end() == x.call("get_receipt", command="end_handoff")
    assert end("another") == DENIED
    x.c.allow()
    assert end() == x.call("get_receipt", command="end_handoff") == DENIED
    assert calls == [requested]
    assert dump(x.path) == committed
