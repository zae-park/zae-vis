import asyncio
import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from typing import cast
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response

from zaevis.application.commands import CommandService
from zaevis.domain.core import Action, Actor, ActorKind, Scope, new_id
from zaevis.domain.registry import BUILTIN_TYPES, Registry
from zaevis.domain.work import ProjectState
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.managed_files import DATABASE_FILE
from zaevis.infrastructure.schema import JsonSchemaValidator
from zaevis.infrastructure.settings import initialize_runtime
from zaevis.infrastructure.sqlite import transaction
from zaevis.interfaces.http import create_app
from zaevis.interfaces.local_auth import LocalIdentities
from zaevis.ports.workspace import Workspace

_NOW = datetime(2026, 11, 30, tzinfo=UTC)
_USER_TOKEN = "synthetic-user-credential-for-api-test-only"
_AGENT_TOKEN = "synthetic-agent-credential-for-api-test-only"
_NO_READ_TOKEN = "synthetic-unprivileged-token-for-api-test"


@dataclass(frozen=True)
class AsgiClient:
    app: FastAPI

    def get(self, path: str, *, headers: dict[str, str] | None = None) -> Response:
        return self.request("GET", path, headers)

    def post(self, path: str, *, json: object, headers: dict[str, str]) -> Response:
        return self.request("POST", path, headers, json)

    def request(
        self, method: str, path: str, headers: dict[str, str] | None, body: object = None,
    ) -> Response:
        async def request() -> Response:
            transport = ASGITransport(app=self.app, client=("127.0.0.1", 40000))
            async with AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
                return await client.request(method, path, headers=headers, json=body)

        return asyncio.run(request())


@dataclass
class Api:
    client: AsgiClient
    path: Path
    workspace: UUID
    project: UUID
    other_project: UUID
    user: Actor
    agent: Actor
    now: datetime = _NOW

    @property
    def base(self) -> str:
        return f"/v2/workspaces/{self.workspace}"

    def post(self, path: str, key: str, body: object, token: str = _USER_TOKEN) -> Response:
        return self.client.post(path, json=body, headers={
            "Authorization": f"Bearer {token}", "Idempotency-Key": key,
        })

    def get(self, path: str, token: str = _USER_TOKEN) -> Response:
        return self.client.get(path, headers={"Authorization": f"Bearer {token}"})


@pytest.fixture
def api(tmp_path: Path) -> Api:
    root = tmp_path.resolve()
    data = root / "v2"
    data.mkdir()
    db = data / DATABASE_FILE
    initialize_runtime(db)
    workspace, project, other_project = new_id(), new_id(), new_id()
    user = Actor(new_id(), workspace, ActorKind.USER)
    agent = Actor(new_id(), workspace, ActorKind.AGENT)
    no_read = Actor(new_id(), workspace, ActorKind.AGENT)

    def config(actor: Actor, token: str, actions: tuple[Action, ...], project_scope: UUID | None) -> dict[str, object]:
        return {"actor_id": str(actor.id), "workspace_id": str(workspace), "kind": actor.kind,
                "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                "grants": [{"action": action, "project_id": str(project_scope) if project_scope else None}
                           for action in actions]}

    identity_file = root / "identities.json"
    identity_file.write_text(json.dumps([
        config(user, _USER_TOKEN, (Action.READ, Action.WRITE, Action.PROPOSE, Action.APPROVE_KNOWLEDGE, Action.MANAGE_EVIDENCE), None),
        config(agent, _AGENT_TOKEN, (Action.READ, Action.WRITE, Action.PROPOSE, Action.APPROVE_KNOWLEDGE, Action.MANAGE_EVIDENCE), project),
        config(no_read, _NO_READ_TOKEN, (Action.WRITE,), project),
    ]), encoding="utf-8")
    identity_file.chmod(0o600)
    identities = LocalIdentities(identity_file)
    registry = Registry(JsonSchemaValidator(), BUILTIN_TYPES)
    clock: list[Api] = []
    executor = SQLiteCommandExecutor(db, registry, identities.grants,
                                     clock=lambda: clock[0].now if clock else _NOW)
    service = CommandService(executor)
    service.create_workspace(user, "setup", Workspace(workspace, "Synthetic"))
    for scope in (Scope(workspace, project), Scope(workspace, other_project)):
        service.create_project(user, str(scope.project_id), ProjectState(scope, "Synthetic"))
    app = create_app(executor, identities, registry)
    api = Api(AsgiClient(app), db, workspace, project, other_project, user, agent)
    clock.append(api)
    return api


def _result(response: Response) -> dict[str, object]:
    return cast(dict[str, object], response.json())


def _code(response: Response) -> str:
    return cast(dict[str, str], _result(response)["error"])["code"]


def _event() -> dict[str, object]:
    return {"source_instance": "synthetic", "external_id": "event-1", "event_kind": "note",
            "occurred_at": _NOW.isoformat(), "payload_ref": "opaque:synthetic", "payload_hash": "a" * 64}


def test_http_event_replay_scope_and_openapi(api: Api) -> None:
    path = f"{api.base}/events?project_id={api.project}"
    assert api.client.get("/v2/health").status_code == 200
    assert api.client.get("/v2/readiness").status_code == 200
    assert api.get("/v2/taxonomy").status_code == 200
    assert api.client.get(api.base).status_code == 401
    assert api.get(f"{api.base}/projects/{api.project}", _NO_READ_TOKEN).status_code == 403
    assert api.get(f"{api.base}/projects/{api.other_project}", _AGENT_TOKEN).status_code == 403

    first = api.post(path, "event", _event())
    assert first.status_code == 200, first.text
    assert _result(api.post(path, "event", dict(reversed(tuple(_event().items()))))) == _result(first)
    changed = api.post(path, "event", {**_event(), "event_kind": "changed"})
    assert changed.status_code == 409 and _code(changed) == "IDEMPOTENCY_CONFLICT"
    id_ = _result(first)["target_id"]
    visible = api.get(f"{api.base}/events/{id_}?project_id={api.project}", _AGENT_TOKEN)
    assert visible.status_code == 200 and "opaque:synthetic" not in visible.text
    assert api.get(f"{api.base}/events/{id_}?project_id={api.other_project}").status_code == 404
    assert api.get(f"/v2/workspaces/{new_id()}/events/{id_}").status_code == 403
    receipt = api.get(f"{api.base}/receipts/event.ingest/event?project_id={api.project}")
    assert _result(receipt) == _result(first)
    assert api.get(f"{api.base}/receipts/event.ingest/event?project_id={api.project}", _AGENT_TOKEN).status_code == 404
    assert api.get("/v2/backup").status_code == api.get("/v2/restore").status_code == 404
    paths = cast(dict[str, object], _result(api.client.get("/openapi.json"))["paths"])
    assert "/v2/workspaces/{workspace_id}/events" in paths


def test_http_forged_identity_schema_and_missing_managed_object(api: Api) -> None:
    path = f"{api.base}/events?project_id={api.project}"
    for field in ("actor_id", "actor_kind", "grants", "workspace_id"):
        forbidden = api.post(path, "bad", {**_event(), field: "synthetic"}, _AGENT_TOKEN)
        assert forbidden.status_code == 422 and _code(forbidden) == "INVALID_REQUEST"
    missing = api.post(path, "missing", {**_event(), "payload_ref": "managed:sha256:" + "a" * 64})
    assert missing.status_code == 422
    with transaction(api.path) as connection:
        assert connection.execute("SELECT count(*) FROM event").fetchone() == (0,)
    event = api.post(path, "event", _event())
    assert event.status_code == 200
    resource = _result(event)["target_id"]
    proposal = str(new_id())
    content = {"id": proposal, "operation": "create", "candidate": {
        "type_id": "semantic.fact", "schema_version": 99,
        "payload": {"subject": "sample", "predicate": "test", "value": "yes"},
        "sources": [{"locator": "whole", "observed_hash": "a" * 64, "event_id": resource}],
    }}
    endpoint = f"{api.base}/proposals?project_id={api.project}"
    assert _code(api.post(endpoint, "unknown-schema", content, _AGENT_TOKEN)) == "UNSUPPORTED_SCHEMA_VERSION"
    candidate = cast(dict[str, object], content["candidate"])
    candidate["schema_version"] = 1
    assert api.post(endpoint, "proposal", content, _AGENT_TOKEN).status_code == 200
    review = f"{api.base}/proposals/{proposal}/review?project_id={api.project}"
    assert api.post(review, "approve", {"choice": "approve"}, _AGENT_TOKEN).status_code == 403
    allowed = api.post(review, "approve", {"choice": "approve"})
    assert allowed.status_code == 200
    id_ = _result(allowed)["result_ref"]
    assert api.get(f"{api.base}/knowledge/{id_}?project_id={api.project}", _AGENT_TOKEN).status_code == 200
    assert api.get(f"{api.base}/knowledge?project_id={api.project}&limit=1").status_code == 200


def test_task_errors_and_atomic_failure(api: Api) -> None:
    parent = f"{api.base}/projects/{api.project}/tasks"
    task = str(new_id())
    details = {"objective": "Synthetic", "criteria": [{"id": "a", "description": "test"}]}
    assert api.post(parent, "task", {"task_id": task, "details": details}, _AGENT_TOKEN).status_code == 200
    endpoint = f"{parent}/{task}/commands"
    body = {"expected_revision": 1, "fence": 0, "status": "ready", "details": details}
    assert api.post(endpoint, "ready", body, _AGENT_TOKEN).status_code == 200
    assert _code(api.post(endpoint, "stale", body, _AGENT_TOKEN)) == "REVISION_CONFLICT"
    acquire = {**body, "expected_revision": 2, "status": "in_progress", "lease_seconds": 60}
    assert api.post(endpoint, "start", acquire, _AGENT_TOKEN).status_code == 200
    update = {**body, "expected_revision": 3, "fence": 1, "status": "in_progress"}
    assert _code(api.post(endpoint, "fence", {**update, "fence": 2}, _AGENT_TOKEN)) == "STALE_FENCE"
    wrong_project = f"{api.base}/projects/{api.other_project}/tasks/{task}"
    assert api.get(wrong_project).status_code == 404
    api.now += timedelta(minutes=1)
    assert _code(api.post(endpoint, "expired", update, _AGENT_TOKEN)) == "LEASE_EXPIRED"
    api.now = _NOW
    assert _code(api.post(endpoint, "state", {**update, "status": "ready"}, _AGENT_TOKEN)) == "INVALID_STATE_TRANSITION"
    checkpoint = api.post(f"{parent}/{task}/checkpoints", "checkpoint",
                          {"task_revision": 3, "fence": 1, "summary": "Synthetic"}, _AGENT_TOKEN)
    assert checkpoint.status_code == 200
    assert api.get(f"{parent}/{task}/checkpoints/{_result(checkpoint)['target_id']}").status_code == 200

    def history() -> tuple[int, ...]:
        with transaction(api.path) as connection:
            row = connection.execute("""
                SELECT (SELECT count(*) FROM task_revision),
                       (SELECT count(*) FROM command_receipt),
                       (SELECT count(*) FROM command_audit),
                       (SELECT count(*) FROM outbox_event)
            """).fetchone()
            assert row is not None
            return tuple(int(value) for value in row)

    before = history()
    with transaction(api.path) as connection:
        connection.execute("""
            CREATE TRIGGER test_fail BEFORE INSERT ON outbox_event
            BEGIN SELECT RAISE(ABORT, 'synthetic-sensitive-error'); END
        """)
    failed = api.post(endpoint, "fail", update, _AGENT_TOKEN)
    assert failed.status_code == 500 and "synthetic-sensitive-error" not in failed.text
    assert history() == before


def test_http_handoff_uses_configured_target_principal(api: Api) -> None:
    parent = f"{api.base}/projects/{api.project}/tasks"
    task = str(new_id())
    details = {"objective": "Synthetic", "criteria": [{"id": "a", "description": "test"}]}
    assert api.post(parent, "task", {"task_id": task, "details": details}, _AGENT_TOKEN).status_code == 200
    root = f"{parent}/{task}"
    change = {"expected_revision": 1, "fence": 0, "details": details}
    assert api.post(f"{root}/commands", "ready", {**change, "status": "ready"}, _AGENT_TOKEN).status_code == 200
    assert api.post(f"{root}/commands", "start", {
        **change, "expected_revision": 2, "status": "in_progress", "lease_seconds": 200,
    }, _AGENT_TOKEN).status_code == 200
    point = api.post(f"{root}/checkpoints", "point", {
        "task_revision": 3, "fence": 1, "summary": "Synthetic",
    }, _AGENT_TOKEN)
    offer = api.post(f"{root}/handoffs", "offer", {
        "checkpoint_id": _result(point)["target_id"], "expected_revision": 3, "fence": 1,
        "target_id": str(api.user.id), "expires_at": (_NOW + timedelta(seconds=100)).isoformat(),
    }, _AGENT_TOKEN)
    assert offer.status_code == 200, offer.text
    endpoint = f"{root}/handoffs/{_result(offer)['target_id']}/accept"
    assert api.post(endpoint, "wrong-actor", {"lease_seconds": 200}, _AGENT_TOKEN).status_code == 404
    accepted = api.post(endpoint, "accept", {"lease_seconds": 200})
    assert accepted.status_code == 200 and _result(accepted)["after_revision"] == 4
    result = api.get(root)
    assert str(api.user.id) in result.text and result.status_code == 200


def test_http_busy_is_retryable(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    def busy(*_: object) -> None:
        error = sqlite3.OperationalError("synthetic sqlite busy")
        error.sqlite_errorcode = sqlite3.SQLITE_BUSY
        raise error

    monkeypatch.setattr(SQLiteCommandExecutor, "execute", busy)
    response = api.post(f"{api.base}/events?project_id={api.project}", "busy", _event())
    assert response.status_code == 503 and _code(response) == "TEMPORARY_DATABASE_FAILURE"
    assert "synthetic sqlite" not in response.text and "true" in response.text


def test_architecture_static_registry_and_private_navigation_lists(api: Api) -> None:
    index = api.client.get("/architecture/")
    assert index.status_code == 200 and "Architecture Explorer" in index.text
    assert "default-src 'self'" in index.headers["content-security-policy"]
    bundled = _result(api.client.get("/architecture/taxonomy.json"))
    live = _result(api.get("/v2/taxonomy"))
    assert bundled == {key: live[key] for key in ("revision", "views", "types")}
    assert _result(api.get("/v2/workspaces", _AGENT_TOKEN)) == {"items": [], "next": None}
    allowed = _result(api.get("/v2/workspaces"))
    assert str(api.workspace) in json.dumps(allowed)
    result = _result(api.get(f"{api.base}/projects?limit=1"))
    ids = sorted((str(api.project), str(api.other_project)))
    assert result["next"] == ids[0] and ids[1] not in json.dumps(result)
    next_page = _result(api.get(f"{api.base}/projects?after={result['next']}"))
    assert next_page["next"] is None and ids[1] in json.dumps(next_page)
    denied = api.get(f"{api.base}/projects", _AGENT_TOKEN)
    assert denied.status_code == 403 and all(id_ not in denied.text for id_ in ids)


def _evidence_inputs(api: Api) -> tuple[str, str, str]:
    query = f"?project_id={api.project}"
    path = f"{api.base}/events{query}"
    ids = tuple(str(_result(api.post(path, key, {**_event(), "external_id": key}))["target_id"])
                for key in ("first", "second"))
    first, second = ids
    return query, first, second


def _evidence_proposal(*ids: str) -> dict[str, object]:
    return {"id": str(new_id()), "operation": "create", "candidate": {
        "type_id": "semantic.fact", "schema_version": 2,
        "payload": {"subject": "sample", "predicate": "test", "value": True},
        "sources": [{"locator": "whole", "observed_hash": "a" * 64, "event_id": id_} for id_ in ids],
    }}


def test_source_validity_in_fallback_and_history(api: Api) -> None:
    query, first, second = _evidence_inputs(api)
    proposals = f"{api.base}/proposals"
    first_proposal = _evidence_proposal(first, second)
    assert api.post(proposals + query, "initial", first_proposal, _AGENT_TOKEN).status_code == 200
    review = {"choice": "approve", "evidence_support_confirmed": True}
    approved = api.post(f"{proposals}/{first_proposal['id']}/review{query}", "initial", review)
    assert approved.status_code == 200, approved.text
    asset = _result(approved)["result_ref"]
    knowledge = f"{api.base}/knowledge/{asset}{query}"
    assert _result(api.get(knowledge))["epistemic_state"] == "verified"
    revised = _evidence_proposal(first, second)
    candidate = cast(dict[str, object], revised["candidate"])
    candidate["valid_from"] = (api.now + timedelta(days=7)).isoformat()
    revised.update(operation="update", target_id=asset, expected_revision=1)
    assert api.post(proposals + query, "future", revised, _AGENT_TOKEN).status_code == 200
    future = api.post(f"{proposals}/{revised['id']}/review{query}", "future", review)
    assert future.status_code == 200, future.text

    decisions = f"{api.base}/source-decisions{query}"
    assert _result(api.get(f"{decisions}&event_id={first}")) == {"status": "active", "decision": None}
    request = {"target": {"event_id": first}, "replacement": {"event_id": second}}
    assert api.post(decisions, "denied", request, _AGENT_TOKEN).status_code == 403
    assert api.post(f"{api.base}/source-decisions?project_id={api.other_project}", "cross", request).status_code == 404
    decision = api.post(decisions, "correct", request)
    assert decision.status_code == 200, decision.text
    assert _result(api.post(decisions, "correct", request)) == _result(decision)
    assert _code(api.post(decisions, "correct", {"target": request["target"]})) == "IDEMPOTENCY_CONFLICT"
    assert _code(api.post(decisions, "fresh", request)) == "SOURCE_INACTIVE"
    assert _result(api.get(f"{decisions}&event_id={first}"))["status"] == "corrected"
    assert api.get(f"{api.base}/events/{first}{query}").status_code == 200
    assert api.get(f"{decisions}&event_id={first}", _NO_READ_TOKEN).status_code == 403
    assert _code(api.post(proposals + query, "blocked", _evidence_proposal(first), _AGENT_TOKEN)) == "SOURCE_INACTIVE"
    assert api.post(proposals + query, "usable", _evidence_proposal(second), _AGENT_TOKEN).status_code == 200

    # Even asking for an old valid time applies today's evidence status.
    current = _result(api.get(knowledge + f"&valid_at={api.now:%Y-%m-%d}T00:00:00Z"))
    revision = cast(dict[str, object], current["revision"])
    assert revision["revision"] == 1
    assert current["recorded_epistemic_state"] == "verified"
    assert current["epistemic_state"] == "asserted"
    assert current["current_evidence"] == {
        "availability": "partial", "source_statuses": ["corrected", "active"],
    }
    history = _result(api.get(knowledge + "&revision=1"))
    assert history["revision"] == revision
    assert history["epistemic_state"] == "verified" and history["current_epistemic_state"] == "asserted"
    assert api.post(decisions, "retract", {"target": {"event_id": second}}).status_code == 200
    assert _result(api.get(knowledge))["current_evidence"] == {
        "availability": "none_active", "source_statuses": ["corrected", "retracted"],
    }


def test_source_disposition_and_approval_are_serialized(api: Api) -> None:
    query, first, second = _evidence_inputs(api)
    proposals = f"{api.base}/proposals"
    decisions = f"{api.base}/source-decisions{query}"
    command = {"choice": "approve", "evidence_support_confirmed": True}
    for source in (first, second):
        proposal = _evidence_proposal(source)
        assert api.post(proposals + query, source, proposal).status_code == 200
        review = f"{proposals}/{proposal['id']}/review{query}"
        retract = {"target": {"event_id": source}}
        if source == first:
            assert api.post(decisions, source, retract).status_code == 200
            assert _code(api.post(review, source, command)) == "SOURCE_INACTIVE"
        else:
            barrier = Barrier(2)

            def submit(path: str, body: object, sync: Barrier, key: str) -> Response:
                sync.wait(timeout=10)
                return api.post(path, key, body)

            with ThreadPoolExecutor(2) as pool:
                approval = pool.submit(submit, review, command, barrier, source)
                retraction = pool.submit(submit, decisions, retract, barrier, source)
                result = approval.result(timeout=15)
                assert retraction.result(timeout=15).status_code == 200
            if result.status_code == 200:
                asset = _result(result)["result_ref"]
                assert _result(api.get(f"{api.base}/knowledge/{asset}{query}"))["epistemic_state"] == "asserted"
            else:
                assert _code(result) == "SOURCE_INACTIVE"
        with transaction(api.path) as connection:
            stored = connection.execute(
                "SELECT count(*) FROM knowledge_revision WHERE proposal_id = ?", (proposal["id"],),
            ).fetchone()
            reviewed = connection.execute(
                "SELECT count(*) FROM command_receipt WHERE operation = 'knowledge.review' AND request_key = ?",
                (source,),
            ).fetchone()
        assert stored == reviewed and (source != first or stored == (0,))


def test_source_disposition_rolls_back_with_command_metadata(api: Api) -> None:
    query, first, _ = _evidence_inputs(api)
    decisions = f"{api.base}/source-decisions{query}"
    request = {"target": {"event_id": first}}
    with transaction(api.path) as connection:
        connection.execute("""
            CREATE TRIGGER injected_failure BEFORE INSERT ON outbox_event
            WHEN NEW.event_type = 'evidence.disposition'
            BEGIN SELECT RAISE(ABORT, 'injected'); END
        """)
    assert api.post(decisions, "atomic", request).status_code == 500
    assert _result(api.get(f"{decisions}&event_id={first}"))["status"] == "active"
    with transaction(api.path) as connection:
        for table in ("command_receipt", "command_audit"):
            assert connection.execute(
                f"SELECT count(*) FROM {table} WHERE operation = 'evidence.disposition'",
            ).fetchone() == (0,)
        connection.execute("DROP TRIGGER injected_failure")
    assert api.post(decisions, "atomic", request).status_code == 200
    with transaction(api.path) as connection:
        row = connection.execute("""
            SELECT count(*) FROM command_receipt r
            JOIN source_decision s ON s.id = r.result_ref
            JOIN command_audit a ON a.receipt_id = r.id
            JOIN outbox_event e ON e.receipt_id = r.id
            JOIN outbox_delivery d ON d.event_id = e.id
        """).fetchone()
        assert row == (1,)
        for sql in ("UPDATE source_decision SET actor_id = 'changed'",
                    "DELETE FROM source_decision",
                    "INSERT OR REPLACE INTO source_decision SELECT * FROM source_decision"):
            with pytest.raises(sqlite3.IntegrityError, match="immutable"):
                connection.execute(sql)


def test_task_rejects_unverified_evidence(api: Api) -> None:
    from zaevis.domain.evidence import Artifact, ArtifactVersion
    from zaevis.infrastructure.evidence import SQLiteEvidenceRepository

    repo = SQLiteEvidenceRepository(api.path)
    scope = Scope(api.workspace, api.project)
    artifact = Artifact(new_id(), scope)
    repo.create_artifact(artifact)
    version = ArtifactVersion(new_id(), artifact.id, "a"*64, "text/plain", "opaque")
    repo.append_version(version, scope)
    parent = f"{api.base}/projects/{api.project}/tasks"
    task = str(new_id())
    criterion = {"id": "a", "description": "review"}
    details = {"objective": "Synthetic", "criteria": [criterion]}
    assert api.post(parent, "task", {"task_id": task, "details": details}).status_code == 200
    root = f"{parent}/{task}"
    change = {"expected_revision": 1, "fence": 0, "details": details}
    assert api.post(f"{root}/commands", "ready", {**change, "status": "ready"}).status_code == 200
    assert api.post(f"{root}/commands", "start", {
        **change, "expected_revision": 2, "status": "in_progress", "lease_seconds": 200,
    }).status_code == 200
    invalid = {**criterion, "result": "passed", "evidence": [str(version.id)]}
    finish = {"expected_revision": 3, "fence": 1, "status": "completed",
              "details": {**details, "criteria": [invalid]}}
    notes = {"task_revision": 3, "fence": 1, "summary": "test", "artifacts": [str(version.id)]}
    for route, body in (("commands", finish), ("checkpoints", notes)):
        response = api.post(f"{root}/{route}", route, body)
        assert response.status_code == 404 and str(version.id) not in response.text
