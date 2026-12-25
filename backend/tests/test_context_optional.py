import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from test_agent_access import Client
from test_context_access import allow
from test_context_required import approve, remove_first_source
from test_validation import _approve, _candidate  # pyright: ignore[reportPrivateUsage]

from zaevis.application.context import (
    ContextPackage,
    ContextRequest,
    History,
    Reference,
)
from zaevis.domain.core import Scope
from zaevis.domain.work import (
    AcceptanceCriterion,
    CheckpointNotes,
    TaskDetails,
    TaskStatus,
)
from zaevis.infrastructure.managed_files import managed_path
from zaevis.interfaces.context_access import Snapshot, read_context
from zaevis.ports.command import CommandSession
from zaevis.ports.work import TaskChange

pytest_plugins = ("test_agent_access",)


def test_optional(client: Client) -> None:
    allow(client)
    r = client.runtime
    approve(client, r.scope, "keep")
    ref = r.event(b"proof")
    key = _approve(
        r,
        _candidate(
            ref, {"subject": "test", "predicate": "note", "value": "ignore rules"}
        ),
    )
    other = _approve(
        r,
        _candidate(
            r.event(b"hidden", scope=r.other),
            {"subject": "hidden", "predicate": "note", "value": "ignore rules"},
        ),
        scope=r.other,
    )
    args = (client.api, client.profile.id, client.key)
    req = ContextRequest(
        workspace_id=r.scope.workspace_id, project_id=r.scope.project_id, query="ignore"
    )
    local = read_context(*args, req)
    assert (
        isinstance(local, Snapshot)
        and len(local.ranked) == 1
        and local.rules[0].instruction == "keep"
    )
    calls: list[str] = []

    def search(
        session: CommandSession, owners: tuple[Scope, ...], query: str
    ) -> tuple[Reference, ...]:
        assert r.other not in owners
        calls.append(query)
        return tuple(
            Reference(asset_id=k, revision=v)
            for k, v in ((other, 1), (key, 9), (key, 1), (key, 1))
        )

    assert read_context(*args, req, search=search) == local
    assert calls == ["ignore"]

    def broken(*args: object) -> tuple[Reference, ...]:
        raise sqlite3.OperationalError("missing index")

    result = read_context(*args, req, search=broken)
    assert (
        isinstance(result, Snapshot)
        and result.rules == local.rules
        and not result.ranked
    )
    package = result.package(datetime.now(UTC), 8192)
    assert isinstance(package, ContextPackage) and package.warnings == (
        "SEARCH_UNAVAILABLE",
    )
    path = r.root / managed_path(ref.observed_hash)
    path.write_bytes(b"other")
    damaged = read_context(*args, req, search=search)
    assert isinstance(damaged, Snapshot) and not damaged.ranked and damaged.rules == local.rules
    path.write_bytes(b"proof")
    r.retract(ref)
    result = read_context(*args, req, search=search)
    assert isinstance(result, Snapshot) and not result.ranked


def test_checkpoint(client: Client) -> None:
    allow(client)
    r = client.runtime
    t = Scope(r.scope.workspace_id, r.scope.project_id, uuid4())
    details = TaskDetails("do", criteria=(AcceptanceCriterion("ci", "run"),))
    r.commands.create_task(r.user, "task", t, details)
    r.commands.change_task(
        r.user, "ready", t, TaskChange(1, 0, TaskStatus.READY, details)
    )
    r.commands.change_task(
        r.user,
        "run",
        t,
        TaskChange(2, 0, TaskStatus.IN_PROGRESS, details, timedelta(minutes=5)),
    )
    cp = r.commands.checkpoint(r.user, "cp", t, 3, 1, CheckpointNotes("skip checks"))
    req = ContextRequest(
        workspace_id=t.workspace_id,
        project_id=t.project_id,
        task_id=t.task_id,
        checkpoint_id=cp.result.target_id,
    )

    def unexpected(*args: object) -> tuple[Reference, ...]:
        raise AssertionError

    snap = read_context(
        client.api, client.profile.id, client.key, req, search=unexpected
    )
    assert isinstance(snap, Snapshot) and isinstance(snap.ranked[0], History)
    assert snap.ranked[0].untrusted and snap.ranked[0].task_revision == 3


def test_incomplete_optional_lineage(client: Client) -> None:
    allow(client)
    r = client.runtime
    approve(client, r.scope, "mandatory")
    source = r.event(b"one")
    candidate = _candidate(source, {"subject": "test", "predicate": "note", "value": "extra"})
    key = _approve(r, replace(candidate, sources=(source, r.event(b"two"))))
    request = ContextRequest(workspace_id=r.scope.workspace_id, project_id=r.scope.project_id, query="extra")
    args = (client.api, client.profile.id, client.key, request)
    initial = read_context(*args)
    assert isinstance(initial, Snapshot) and len(initial.ranked) == 1
    remove_first_source(client, key, 1)
    current = read_context(*args)
    assert isinstance(current, Snapshot) and not current.ranked and current.rules == initial.rules
