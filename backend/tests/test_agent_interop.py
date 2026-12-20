"""Run with P3_CLIENT_BIN pointing at the pinned external npm bin directory."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import cast
from uuid import uuid4

import pytest
from test_agent_access import Client
from test_agent_cli import setup_profile
from test_agent_http import body, http
from test_agent_identity import USER, Rig

from zaevis.domain.core import Action, Grant
from zaevis.domain.knowledge import (
    Candidate,
    Proposal,
    ProposalOperation,
    ReviewChoice,
    TypedContent,
)

pytest_plugins = ("test_agent_access",)
pytestmark = pytest.mark.skipif(not os.getenv("P3_CLIENT_BIN"), reason="requires external MCP products")


def invoke(profile: Path, tool: str, raw: bytes) -> dict[str, object]:
    binary = Path(os.environ["P3_CLIENT_BIN"]) / tool
    server = Path(sys.executable).parent / "zaevis-mcp"
    if tool == "mcp-inspector":
        config = profile.with_suffix(".mcp.json")
        config.write_text(
            json.dumps(
                {"mcpServers": {"zaevis": {"command": str(server), "args": ["--profile", str(profile)]}}}
            )
        )
        args = [
            "--cli",
            "--config",
            str(config),
            "--server",
            "zaevis",
            "--method",
            "tools/call",
            "--tool-name",
            "zaevis_request",
            "--tool-arg",
            "request_json=" + raw.decode(),
        ]
    else:
        args = [
            "call",
            "--stdio",
            str(server),
            "--stdio-arg=--profile",
            "--stdio-arg",
            str(profile),
            "--tool",
            "zaevis_request",
            "--args",
            json.dumps({"request_json": raw.decode()}),
            "--output",
            "json",
        ]
    result = subprocess.run(
        [binary, *args],
        cwd=profile.parent,
        env={"HOME": str(profile.parent), "PATH": os.environ["PATH"]},
        capture_output=True,
        timeout=25,
        check=False,
    )
    obj = json.loads(result.stdout)
    if "content" in obj:
        obj = json.loads(obj["content"][0]["text"])
    return cast(dict[str, object], obj)


def test_products(client: Client, rig: Rig) -> None:
    r = client.runtime
    src = r.event(b"interop")
    asset = None
    for index in (1, 2):
        content = TypedContent(
            "semantic.fact", 2, json.dumps({"subject": "fixture", "predicate": "count", "value": index})
        )
        p = Proposal(
            uuid4(),
            r.scope,
            ProposalOperation.CREATE if asset is None else ProposalOperation.UPDATE,
            Candidate(content, (src,)),
            asset,
            None if asset is None else 1,
        )
        r.commands.submit_knowledge(r.user, str(uuid4()), p)
        asset = r.commands.review_knowledge(
            r.user, str(uuid4()), r.scope, p.id, ReviewChoice.APPROVE
        ).result.result_ref
        assert asset
    client.allow(client.read, client.propose)
    ids = client.api.identities
    q = ids.register(USER, r.scope.workspace_id)
    ids.replace_grants(USER, q, tuple(Grant(q.actor.id, r.scope, a) for a in (Action.READ, Action.PROPOSE)))
    other = Client(
        r,
        client.api,
        q,
        rig.client.read(q.id, 1),
        Grant(q.actor.id, r.scope, Action.READ),
        Grant(q.actor.id, r.scope, Action.PROPOSE),
    )
    with http(client, rig) as web:
        port = web.base_url.port
        assert port
        a = setup_profile(client, rig, port).rename(rig.path / "one.json")
        b = setup_profile(other, rig, port)
        profiles = {"mcp-inspector": a, "mcporter": b}
        current = body(client, "get_knowledge", asset_id=str(asset))
        previous = body(client, "get_knowledge", asset_id=str(asset), revision=1)
        for query, revision in ((current, 2), (previous, 1)):
            left, right = [invoke(path, tool, query) for tool, path in profiles.items()]
            assert left == right
            item = cast(dict[str, object], left["result"])
            assert (
                item["asset_id"] == str(asset)
                and item["revision"] == revision
                and str(src.event_id) in json.dumps(item["sources"])
            )

        def offer(key: str) -> bytes:
            return body(
                client,
                "propose_knowledge",
                request_key=key,
                proposal_id=str(uuid4()),
                fact={"subject": "fixture", "predicate": "value", "value": 3},
                source={"event_id": str(src.event_id), "observed_hash": src.observed_hash},
            )

        receipts: list[object] = []
        for tool, path in profiles.items():
            page = invoke(path, tool, body(client, limit=1))
            assert str(asset) in json.dumps(page["result"]) and "payload" not in json.dumps(page)
            request = offer("same")
            submitted = invoke(path, tool, request)
            before = client.state()
            receipt = invoke(path, tool, body(client, "get_receipt", request_key="same"))
            assert submitted["result"] == receipt["result"]
            receipts.append(receipt["result"])
            assert invoke(path, tool, request) == submitted
            assert invoke(path, tool, offer("same"))["code"] == "IDEMPOTENCY_CONFLICT"
            assert invoke(path, tool, body(client, "approve"))["code"] == "INVALID_REQUEST"
            assert client.state() == before
        assert receipts[0] != receipts[1]
        client.allow(client.propose)
        before = client.state()
        for query in (current, offer("after")):
            assert invoke(a, "mcp-inspector", query)["code"] == "UNAVAILABLE"
        assert client.state() == before
        assert "result" in invoke(b, "mcporter", current)
        assert "result" in invoke(b, "mcporter", offer("after"))
