import json
from pathlib import Path

import pytest
from test_agent_access import Client
from test_agent_cli import run, setup_profile
from test_agent_http import body, headers, http
from test_agent_identity import Rig
from test_agent_mcp import peer
from test_context_access import allow
from test_context_required import approve

from zaevis.application.context import ContextPackage
from zaevis.interfaces.agent_contract import (
    ContractError,
    negotiate,
    operation_names,
    parse_request,
    request_schema,
)

pytest_plugins = ("test_agent_access",)


def test_schema(client: Client) -> None:
    assert negotiate(("1.0", "1.1")) == "1.1"
    assert set(operation_names("1.1")) - set(operation_names()) == {"get_context"}
    assert request_schema("1.1") == json.loads(
        (Path(__file__).parent / "fixtures/agent-v1.1.schema.json").read_text()
    )
    for bad in (
        {"budget_bytes": True},
        {"query": "한" * 342},
        {"budget_tokens": 42},
        {"actor": "x"},
        {"expected_task_revision": 1},
    ):
        with pytest.raises(ContractError):
            parse_request(body(client, "get_context", version="1.1", **bad))


def test_three_transports(client: Client, rig: Rig) -> None:
    client.allow(client.read)
    req = body(client, "get_context", version="1.1")
    with http(client, rig) as web:

        def post(raw: bytes):
            return web.post("/v2/agent", content=raw, headers=headers(client))

        caps = body(client, "get_capabilities", version="1.1")
        assert "get_context" not in post(caps).json()["result"]["grant_eligible"]
        assert post(req).status_code == 404
        allow(client)
        assert "get_context" in post(caps).json()["result"]["grant_eligible"]
        approve(client, client.runtime.scope, "테스트")
        assert web.base_url.port
        path = setup_profile(client, rig, web.base_url.port)
        tiny = body(client, "get_context", version="1.1", budget_bytes=1)
        error = post(tiny)
        assert error.status_code == 413 and error.json() == json.loads(
            run(path, tiny).stdout
        )
        assert error.json() == {
            "version": "1.1",
            "code": "CONTEXT_BUDGET_EXCEEDED",
            "retryable": False,
        }
        direct = post(req).json()
        cli = json.loads(run(path, req).stdout)
        with peer(path) as m:
            m.initialize("2025-06-18")
            m.write(
                "tools/call",
                2,
                name="zaevis_request",
                arguments={"request_json": req.decode()},
            )
            mcp = json.loads(
                json.loads(json.dumps(m.read()))["result"]["content"][0]["text"]
            )
        for obj in (direct, cli, mcp):
            value = ContextPackage.model_validate_json(json.dumps(obj["result"]))
            assert value.mandatory_rules[0].instruction == "테스트"
            del obj["result"]["generated_at"]
        assert direct == cli == mcp
