import json
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from test_activation_corrections import setup_activation
from test_extraction import Runtime, manual_facts
from test_phase1_integration import serve_runtime

from zaevis.adapters.providers.offline import FakeProvider
from zaevis.domain.core import Action, Scope
from zaevis.domain.knowledge import Candidate, Proposal, ProposalOperation, TypedContent
from zaevis.infrastructure.llm_preview import OfflineFixture
from zaevis.interfaces.local_auth import LocalIdentities
from zaevis.ports.llm import ModelResponse

pytest_plugins = ("test_extraction",)


def identities(runtime: Runtime, token: str) -> LocalIdentities:
    path = runtime.root / "review-identities.json"
    path.write_text(
        json.dumps(
            [
                {
                    "token_sha256": sha256(token.encode()).hexdigest(),
                    "actor_id": str(runtime.user.id),
                    "workspace_id": str(runtime.user.workspace_id),
                    "kind": "user",
                    "grants": [],
                }
            ]
        )
    )
    path.chmod(0o600)
    return LocalIdentities(path)


def test_review_http(runtime: Runtime) -> None:
    scope, _, _, _ = setup_activation(runtime)
    token = str(uuid4())
    runtime.event(b"example", scope=scope)
    runtime.event(b"private", scope=scope, protected=True)
    runtime.event(manual_facts({"subject": "example", "predicate": "size", "value": 42}))
    with (
        serve_runtime(runtime.executor, identities(runtime, token), runtime.registry) as url,
        httpx.Client(
            base_url=f"{url}/v2/workspaces/{scope.workspace_id}/",
            trust_env=False,
            headers={"Authorization": "Bearer " + token},
        ) as client,
    ):
        project = {"project_id": str(runtime.scope.project_id)}

        def post(
            path: str, body: object, status: int = 200, *, scoped: bool = False, key: str | None = None
        ) -> httpx.Response:
            response = client.post(
                path, json=body, params=project if scoped else {}, headers={"Idempotency-Key": key or str(uuid4())}
            )
            assert response.status_code == status, (path, response.text)
            return response

        sources = client.get("review/sources").json()["items"]
        assert len(sources) == 1 and sources[0]["excerpt"] == "example"
        assert client.get("evolution/proposals", params=project).status_code == 403
        assert client.get("review/proposals?after=invalid").status_code == 422
        source = client.get("review/sources", params=project).json()["items"][0]["ref"]
        request = {"source": source, "id": str(uuid4())}
        preview = post("review/preview", request, scoped=True).json()
        proposal = str(uuid4())
        selection = {
            "proposal_id": proposal,
            "fingerprint": preview["draft"]["report"]["candidates"][0]["fingerprint"],
        }
        post("review/submit", {**request, "digest": "wrong", "selection": selection}, 409, scoped=True)
        post("review/submit", {**request, "digest": preview["digest"], "selection": selection}, scoped=True)
        assert client.get("review/proposals").json()["items"] == []
        assert client.get("review/proposals/" + proposal, params=project).json()["actions"]
        result = post(f"proposals/{proposal}/review", {"choice": "approve"}, scoped=True).json()
        assert result["after_revision"] == 1
        duplicate = post("review/preview", request, scoped=True).json()
        assert duplicate["draft"]["report"]["candidates"][0]["recommendation"] == "no_change"
        post("review/submit", {**request, "selection": selection, "digest": duplicate["digest"]}, 409, scoped=True)
        archive = {
            "asset_id": client.get("knowledge", params=project).json()["items"][0]["id"],
            "revision": 1,
            "proposal_id": str(uuid4()),
            "reason": "No longer required",
        }
        post("review/archive", archive, scoped=True)
        post("proposals/" + str(archive["proposal_id"]) + "/review", {"choice": "reject"}, scoped=True)
        runtime.event(b"second", scope=scope)
        first_page = client.get("review/sources?limit=1").json()
        assert first_page["next"]
        assert client.get("review/sources", params={**project, "after": first_page["next"]}).status_code == 422
        assert client.get("review/sources", params={"after": first_page["next"]}).json()["next"] is None
        definitions = client.get("evolution/definitions").json()
        ref = definitions["items"][0]["concept"]["ref"]
        pid = str(uuid4())
        post(
            "evolution/proposals",
            {
                "id": pid,
                "definition": ref,
                "revision": definitions["revision"],
                "source": sources[0]["ref"],
                "reason": "Add sample",
            },
        )
        path = "evolution/proposals/" + pid
        plan = {"id": str(uuid4())}
        digest = post(path + "/preview", plan).json()["plan"]["hash"]
        post(path + "/prepare", plan)
        uri = "evolution/plans/" + plan["id"]
        assert client.get(path).json()["plans"][0]["state"] == "awaiting_execution_approval"
        post(uri + "/apply", {"digest": digest}, 422)
        post(uri + "/approve", {"digest": digest})
        assert client.get(uri).json()["workflow"]["state"] == "ready_to_apply"
        assert client.get("evolution/proposals").json()["items"][0]["status"] == "ready_to_apply"
        grants = runtime.grants[:]
        runtime.grants[:] = [g for g in grants if g.action != Action.APPROVE_EVOLUTION]
        post(uri + "/apply", {"digest": digest}, 403)
        assert "apply" not in client.get(path).json()["actions"]
        runtime.grants[:] = grants
        competing = {"id": str(uuid4())}
        old = post(path + "/preview", competing).json()["plan"]["hash"]
        post(path + "/prepare", competing)
        key = str(uuid4())
        first = post(uri + "/apply", {"digest": digest}, key=key)
        assert post(uri + "/apply", {"digest": digest}, key=key).json() == first.json()
        assert client.get("evolution/proposals").json()["items"][0]["status"] == "applied"
        outdated = "evolution/plans/" + competing["id"]
        assert client.get(outdated).json()["workflow"]["state"] == "stale"
        post(outdated + "/approve", {"digest": old}, 422)
        runtime.grants[:] = [g for g in runtime.grants if g.action != Action.READ]
        assert client.get(path).status_code == 404
        assert client.get("review/proposals").status_code == 403


@pytest.mark.skipif(not os.getenv("PHASE1_BROWSER_SCREENSHOTS"), reason="requires Chromium")
def test_review_browser(runtime: Runtime) -> None:
    scope, _, _, _ = setup_activation(runtime)
    fact: dict[str, object] = {"subject":"sample","predicate":"size","value":42}
    source = runtime.event(manual_facts(fact),scope=scope)
    output = {"version":1,"candidates":[{**fact,"quote":json.dumps(fact)}],"abstain":None}
    fixture = OfflineFixture(scope,source,FakeProvider(ModelResponse(json.dumps(output).encode())))
    token = str(uuid4())
    with serve_runtime(runtime.executor, identities(runtime, token), runtime.registry, offline_fixture=fixture) as url:
        subprocess.run(
            ["node", "review.cjs"],
            cwd=Path(__file__).parent / "browser",
            check=True,
            timeout=120,
            env={**os.environ, "REVIEW_URL": url, "REVIEW_TOKEN": token},
        )


def submit_fact(runtime: Runtime, value: int) -> UUID:
    scope = Scope(runtime.user.workspace_id)
    source = runtime.event(b"synthetic note", scope=scope)
    content = TypedContent(
        "semantic.fact", 2, json.dumps({"subject": "room", "predicate": "size", "value": value})
    )
    proposal = Proposal(uuid4(), scope, ProposalOperation.CREATE, Candidate(content, (source,)))
    runtime.commands.submit_knowledge(runtime.user, f"submit-{value}", proposal)
    return proposal.id


@pytest.mark.parametrize("case", ["http", "conflict", "list", "detail", "denied"])
def test_decision_feedback(runtime: Runtime, case: str) -> None:
    if case != "http" and not os.getenv("PHASE1_BROWSER_SCREENSHOTS"):
        pytest.skip("requires Chromium")
    token = str(uuid4())
    with (
        serve_runtime(runtime.executor, identities(runtime, token), runtime.registry) as url,
        httpx.Client(
            base_url=f"{url}/v2/workspaces/{runtime.user.workspace_id}/",
            headers={"Authorization": "Bearer " + token},
            trust_env=False,
        ) as client,
    ):

        def approve(proposal_id: UUID) -> httpx.Response:
            result = client.post(
                f"proposals/{proposal_id}/review",
                json={"choice": "approve"},
                headers={"Idempotency-Key": str(uuid4())},
            )
            return result.raise_for_status()

        approved = approve(submit_fact(runtime, 1)).json()
        assert approved["outcome"] == "approved" and approved["after_revision"] == 1
        asset = "knowledge/" + approved["result_ref"]
        second = submit_fact(runtime, 2)
        if case == "http":
            receipt = approve(second).json()
            assert receipt["outcome"] == "conflict" and receipt["after_revision"] is None
            record = client.get(f"review/proposals/{second}").json()["view"]["record"]
            assert record["status"] == "conflict" and record["conflict"]["kind"] == "conflict"
        else:
            subprocess.run(
                ["node", "feedback.cjs"],
                cwd=Path(__file__).parent / "browser",
                check=True,
                timeout=45,
                env={**os.environ, "REVIEW_URL": url, "REVIEW_TOKEN": token, "CASE": case},
            )
        current = client.get(asset).raise_for_status().json()
        assert current["asset"]["current_revision"] == 1
        assert json.loads(current["revision"]["candidate"]["content"]["payload_json"])["value"] == 1
