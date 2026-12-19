import json
from collections.abc import Generator
from contextlib import contextmanager
from uuid import uuid4

import httpx
from test_agent_access import Client
from test_agent_identity import OWNER, SECOND, USER, Rig, entry
from test_phase1_integration import serve_runtime

from zaevis.interfaces.agent_result import respond
from zaevis.interfaces.local_auth import LocalIdentities

pytest_plugins = ("test_agent_access",)


def headers(c: Client) -> dict[str, str]:
    return {
        "Authorization": "Bearer " + c.key.value,
        "X-Zaevis-Profile": str(c.profile.id),
        "Content-Type": "application/json",
    }


def body(c: Client, op: str = "list_knowledge", **kwargs: object) -> bytes:
    s = c.runtime.scope
    return json.dumps(
        {
            "version": "1.0",
            "operation": op,
            "workspace_id": str(s.workspace_id),
            "project_id": str(s.project_id),
            **kwargs,
        }
    ).encode()


@contextmanager
def http(c: Client, rig: Rig) -> Generator[httpx.Client]:
    r = c.runtime
    users = rig.path / "users"
    users.write_text(
        json.dumps([entry(USER, OWNER, r.scope.workspace_id), entry(SECOND, r.user.id, r.scope.workspace_id)])
    )
    with (
        serve_runtime(r.executor, LocalIdentities(users), r.registry, agent_access=c.api) as url,
        httpx.Client(base_url=url, trust_env=False) as web,
    ):
        yield web


def test_http_lifecycle(client: Client, rig: Rig) -> None:
    client.allow(client.read, client.propose)
    h = headers(client)
    r = client.runtime
    src = r.event(b"source")
    raw = body(
        client,
        "propose_knowledge",
        request_key="one",
        proposal_id=str(uuid4()),
        source={"event_id": str(src.event_id), "observed_hash": src.observed_hash},
        fact={"subject": "s", "predicate": "p", "value": 1},
    )
    with http(client, rig) as web:
        response = web.post("/v2/agent", content=raw, headers=h)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert response.json() == respond(client.api, client.profile.id, client.key, raw)
        before = client.state()
        client.api.identities.revoke(USER, r.scope.workspace_id, client.profile.id, 1)
        assert web.post("/v2/agent", content=raw, headers=h).status_code == 401
        assert before == client.state()
    with http(client, rig) as web:
        assert web.post("/v2/agent", content=raw, headers=h).status_code == 401


def test_limits(client: Client, rig: Rig) -> None:
    client.allow(client.read)
    before = client.state()
    h = headers(client)
    raw = body(client)
    with http(client, rig) as web:
        assert web.post("/v2/agent", content=raw.ljust(65536), headers=h).status_code == 200
        assert web.post("/v2/agent", content=iter([raw, b" " * 65536]), headers=h).status_code == 413
        for invalid in (
            body(client, limit=101),
            raw.replace(b"{", b'{"version":"1.0",'),
            body(client, "approve"),
        ):
            assert web.post("/v2/agent", content=invalid, headers=h).status_code == 400
        for key in ("Authorization", "X-Zaevis-Profile"):
            assert web.post("/v2/agent", content=raw, headers=[*h.items(), (key, h[key])]).status_code == 401
        assert (
            web.post(
                "/v2/agent", content=raw, headers={**h, "Authorization": "Bearer " + USER.value}
            ).status_code
            == 401
        )
        legacy = web.get(
            f"/v2/workspaces/{client.runtime.scope.workspace_id}/knowledge",
            params={"project_id": str(client.runtime.scope.project_id)},
            headers={"Authorization": "Bearer " + SECOND.value},
        )
        assert legacy.status_code == 200
        assert web.post("/v2/agent", content=raw, headers=h).json()["result"] == legacy.json()
        assert web.post("/v2/agent", content=raw, headers={**h, "Host": "example.invalid"}).status_code == 400
    assert before == client.state()
