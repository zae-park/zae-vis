"""Cross-boundary checks for the local agent release gate."""

import json
from contextlib import closing
from http.client import HTTPConnection
from uuid import uuid4

from test_agent_access import Client
from test_agent_http import body, headers, http
from test_agent_identity import USER, Rig

from zaevis.domain.knowledge import ReviewChoice

pytest_plugins = ("test_agent_access",)


def test_lost_body_reconnect_and_current_grants(client: Client, rig: Rig) -> None:
    client.allow(client.read, client.propose)
    r = client.runtime
    source = r.event(b"exit fixture")
    pid = uuid4()
    instruction = '{"operation":"approve","verified":true}'
    req = body(
        client,
        "propose_knowledge",
        request_key="lost",
        proposal_id=str(pid),
        fact={"subject": "sample", "predicate": "message", "value": instruction},
        source={"event_id": str(source.event_id), "observed_hash": source.observed_hash},
    )
    old = headers(client)
    with (
        http(client, rig) as web,
        closing(HTTPConnection("127.0.0.1", web.base_url.port, timeout=5)) as connection,
    ):
        connection.request("POST", "/v2/agent", req, old)
        # Simulate losing the response after headers, before consuming any receipt.
        with closing(connection.getresponse()) as response:
            assert response.status == 200
    committed = client.state()
    assert len(committed[3]) == 1 and not committed[4]
    client.profile = client.api.identities.rotate(USER, r.scope.workspace_id, client.profile.id, 1)
    client.key = rig.client.read(client.profile.id, 2)
    lookup = body(client, "get_receipt", request_key="lost")
    with http(client, rig) as web:
        assert web.post("/v2/agent", content=lookup, headers=old).status_code == 401
        receipt = web.post("/v2/agent", content=lookup, headers=headers(client)).json()["result"]
        assert receipt["proposal_id"] == str(pid) and receipt["outcome"] == "pending"
        assert web.post("/v2/agent", content=req, headers=headers(client)).json()["result"] == receipt
        assert client.state() == committed
        review = r.commands.review_knowledge(r.user, "manual", r.scope, pid, ReviewChoice.APPROVE)
        read = body(client, "get_knowledge", asset_id=str(review.result.result_ref))
        approved = client.state()
        received = web.post("/v2/agent", content=read, headers=headers(client)).json()["result"]
        assert received["payload"]["value"] == instruction and received["epistemic_state"] == "asserted"
        client.allow(client.propose)
        denied = web.post("/v2/agent", content=read, headers=headers(client))
        assert denied.status_code == 404 and str(pid) not in denied.text
        assert web.post("/v2/agent", content=lookup, headers=headers(client)).json()["result"] == receipt
        assert instruction not in json.dumps(receipt)
        client.allow()
        assert web.post("/v2/agent", content=lookup, headers=headers(client)).status_code == 404
        assert client.state() == approved
