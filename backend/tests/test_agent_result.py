import json
from typing import cast
from uuid import uuid4

import pytest
from test_agent_access import Client

from zaevis.domain.core import Scope
from zaevis.domain.knowledge import ReviewChoice
from zaevis.domain.work import TaskDetails
from zaevis.interfaces.agent_result import Response, respond

pytest_plugins = ("test_agent_access",)


def call(client: Client, op: str, **fields: object) -> Response:
    scope = client.runtime.scope
    return respond(
        client.api,
        client.profile.id,
        client.key,
        json.dumps(
            {
                "version": "1.0",
                "workspace_id": str(scope.workspace_id),
                "project_id": str(scope.project_id),
                "operation": op,
                **fields,
            }
        ).encode(),
    )


def result(response: Response) -> Response:
    assert set(response) == {"operation", "result", "version"}
    return cast(Response, response["result"])


def test_retry_and_read(client: Client) -> None:
    client.allow(client.read, client.propose)
    src = client.runtime.event(b"fixture")
    id = uuid4()
    fields: Response = {
        "proposal_id": str(id),
        "request_key": "retry",
        "source": {"event_id": str(src.event_id), "observed_hash": src.observed_hash},
        "fact": {"subject": "a", "predicate": "b", "value": 1},
    }
    first = call(client, "propose_knowledge", **fields)
    before = client.state()
    assert result(call(client, "get_receipt", request_key="retry")) == result(first)
    assert call(client, "propose_knowledge", **fields) == first
    fields["proposal_id"] = str(uuid4())
    assert call(client, "propose_knowledge", **fields)["code"] == "IDEMPOTENCY_CONFLICT"
    assert client.state() == before
    r = client.runtime
    saved = r.commands.review_knowledge(r.user, "approve", r.scope, id, ReviewChoice.APPROVE)
    asset = str(saved.result.result_ref)
    current = result(call(client, "get_knowledge", asset_id=asset))
    assert current["payload"] == fields["fact"] and current["revision"] == 1
    assert current == result(call(client, "get_knowledge", asset_id=asset, revision=1))
    assert asset in json.dumps(result(call(client, "list_knowledge")))
    assert str(r.user.id) not in json.dumps(current)
    missing = call(client, "get_knowledge", asset_id=str(uuid4()))
    client.allow()
    assert (
        call(client, "get_knowledge", asset_id=asset)
        == missing
        == {"version": "1.0", "code": "UNAVAILABLE", "retryable": False}
    )


def test_task_and_errors(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    client.allow(client.read)
    r = client.runtime
    task = Scope(r.scope.workspace_id, r.scope.project_id, uuid4())
    r.commands.create_task(r.user, "task", task, TaskDetails("synthetic"))
    assert result(call(client, "get_task", task_id=str(task.task_id)))["objective"] == "synthetic"
    assert result(call(client, "get_capabilities"))["actions"] == ["read"]
    assert call(client, "approve")["code"] == "INVALID_REQUEST"

    def fail(*args: object) -> None:
        raise OSError("private")

    monkeypatch.setattr(client.api, "execute", fail)
    assert call(client, "list_knowledge") == {
        "version": "1.0",
        "code": "TEMPORARY_FAILURE",
        "retryable": True,
    }


def test_capability_layers(client: Client) -> None:
    client.allow(client.read, client.propose)
    both = result(call(client, "get_capabilities"))
    assert both["transport"] == "loopback_http"
    assert both["adapters"] == ["zaevis-agent", "zaevis-mcp"]
    assert both["verified_clients"] == [
        {"product": "MCP Inspector CLI", "version": "2.20.0", "adapter": "zaevis-mcp", "platform": "linux"},
        {"product": "MCPorter", "version": "0.18.0", "adapter": "zaevis-mcp", "platform": "linux"},
    ]
    assert both["grant_eligible"] == both["server_operations"]
    client.allow(client.read)
    limited = result(call(client, "get_capabilities"))
    assert limited["server_operations"] == both["server_operations"]
    assert limited["grant_eligible"] == ["get_capabilities", "get_knowledge", "get_task", "list_knowledge"]
    client.allow()
    assert call(client, "get_capabilities")["code"] == "UNAVAILABLE"
