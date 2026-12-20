import sqlite3
from contextlib import closing
from uuid import uuid4

import pytest
from test_agent_access import Client

from zaevis.application.context import ContextFailure, ContextRequest
from zaevis.domain.core import Action, Grant, Scope
from zaevis.domain.work import AcceptanceCriterion, Result, TaskDetails
from zaevis.interfaces import context_access as access
from zaevis.ports.command import CommandSession

pytest_plugins = ("test_agent_access",)
DENIED = ContextFailure(code="UNAVAILABLE")


def allow(client: Client) -> None:
    client.allow(
        Grant(
            client.profile.actor.id,
            Scope(client.runtime.scope.workspace_id),
            Action.READ,
        )
    )


def read(
    client: Client, scope: Scope, revision: int | None = None
) -> access.Snapshot | ContextFailure:
    request = ContextRequest(
        workspace_id=scope.workspace_id,
        project_id=scope.project_id,
        task_id=scope.task_id,
        expected_task_revision=revision,
    )
    value = access.read_context(client.api, client.profile.id, client.key, request)
    assert isinstance(value, (access.Snapshot, ContextFailure))
    return value


def test_scopes(client: Client) -> None:
    r = client.runtime
    w = Scope(r.scope.workspace_id)
    t = Scope(w.workspace_id, r.scope.project_id, uuid4())
    r.commands.create_task(r.user, "task", t, TaskDetails("synthetic"))
    before = client.state()
    client.allow(client.read)
    assert (
        read(client, t)
        == read(client, r.other)
        == read(client, Scope(w.workspace_id, uuid4()))
        == DENIED
    )
    allow(client)
    assert read(client, w) == access.Snapshot(w, None, None)
    assert read(client, Scope(w.workspace_id, r.other.project_id, t.task_id)) == DENIED
    assert read(client, t, 2) == DENIED
    result = read(client, t, 1)
    assert (
        isinstance(result, access.Snapshot) and result.task and result.task.scope == t
    )
    assert result.project and result.project.scope == r.scope
    assert client.state() == before


def test_revoked(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    allow(client)
    original = access.read_snapshot

    def revoke(session: CommandSession, req: ContextRequest) -> access.Snapshot:
        value = original(session, req)
        client.allow()
        return value

    monkeypatch.setattr(access, "read_snapshot", revoke)
    assert read(client, client.runtime.scope) == DENIED


def test_cycle(client: Client) -> None:
    allow(client)
    r = client.runtime
    source = r.artifact(r.event(b"initial"), b"proof")
    v = source.artifact_version_id
    assert v
    t = Scope(r.scope.workspace_id, r.scope.project_id, uuid4())
    criterion = AcceptanceCriterion("test", "test", Result.PASSED, (v,))
    r.commands.create_task(
        r.user, "task", t, TaskDetails("test", criteria=(criterion,))
    )
    assert isinstance(read(client, t), access.Snapshot)
    with closing(sqlite3.connect(client.api.path)) as db, db:
        # Simulate corruption only in the isolated test database. Restore its schema.
        name = "evidence_artifact_version_source_update"
        ddl = db.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone()[0]
        db.execute("DROP TRIGGER evidence_artifact_version_source_update")
        db.execute(
            "UPDATE artifact_version_source SET event_id=NULL, artifact_version_id=?, observed_hash=? WHERE version_id=?",
            (str(v), source.observed_hash, str(v)),
        )
        db.execute(ddl)
    assert read(client, t) == DENIED
