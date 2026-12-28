"""Synthetic local actors and evidence, no model or external service."""

import asyncio
import json
import os
import subprocess
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from test_agent_cli import run, setup_profile
from test_agent_http import body, headers, http
from test_agent_identity import USER
from test_agent_mcp import peer
from test_agent_wire_v12 import call, task
from test_agent_wire_v12 import x as x_fixture
from test_p5_probe import audit
from test_task_client_v12 import claim, review, settings
from test_task_lease import Env
from test_task_progress import CP, UPDATE, params, proof

from zaevis.domain.command import Receipt
from zaevis.domain.core import Scope
from zaevis.domain.task_access import Permissions
from zaevis.domain.work import TaskDetails
from zaevis.interfaces.agent_result_v12 import TaskReceipt
from zaevis.interfaces.task_client_v12 import Stopped, TaskClient

pytest_plugins = ("test_agent_access",)
x = x_fixture
URL = "/v2/task-operations"
AUTH = {"Authorization": "Bearer " + USER.value}


def page(
    x: Env, web: httpx.Client, view: str = "tasks", **args: object
) -> httpx.Response:
    return web.post(
        URL,
        headers=AUTH,
        json={
            "workspace_id": str(x.w),
            "project_id": str(x.t.project_id),
            "view": view,
            **args,
        },
    )


def test_visibility(x: Env) -> None:
    with http(x.c, x.rig) as web:
        shell = web.get("/tasks/")
        assert (
            shell.status_code == 200
            and "frame-ancestors 'none'" in shell.headers["content-security-policy"]
        )
        assert shell.headers["referrer-policy"] == "no-referrer"
        data = {
            "workspace_id": str(x.w),
            "project_id": str(x.t.project_id),
            "view": "tasks",
        }
        for h in (
            {},
            headers(x.c),
            AUTH,
            {**AUTH, "Origin": "https://invalid.example"},
        ):
            denied = web.post(URL, json=data, headers=h)
            assert denied.status_code == 403 and str(x.t.task_id) not in denied.text
        x.user("read")
        assert page(x, web, limit=26).status_code == 422
        assert page(x, web, project_id=str(uuid4())).status_code == 403
        assert page(x, web, after=str(uuid4())).status_code == 403
        query = {"task_id": str(x.t.task_id)}
        rev = page(x, web, "revisions", **query, limit=1)
        assert rev.headers["cache-control"] == "no-store" and rev.json()["after"] == "2"
        assert (
            page(x, web, "revisions", **query, after="2").json()["items"][0]["task"][
                "revision"
            ]
            == 1
        )
        req, good = x.damaged()
        browser(web, x, "empty")
        r = x.c.runtime
        other = Scope(x.w, x.t.project_id, uuid4())
        r.commands.create_task(r.user, "other", other, TaskDetails("visible"))
        result = page(x, web, limit=1)
        assert str(x.t.task_id) not in result.text and result.json()["after"] is None
        assert str(other.task_id) in result.text
        assert page(x, web, after=str(x.t.task_id)).status_code == 403
        for view in ("tasks", "revisions", "checkpoints", "handoffs"):
            assert page(x, web, view, **query).status_code == 403
        x.user("read", "write")
        until = x.state().lease_until
        assert until
        x.now = until - timedelta(seconds=1)
        assert not isinstance(x.admin.execute(USER, x.t, "fix", req), Receipt)
        x.now = until
        assert isinstance(x.admin.execute(USER, x.t, "fix", req), Receipt)
        result = page(x, web, **query)
        assert (
            str(good) in result.text
            and result.json()["current"]["task"]["status"] == "blocked"
        )
        assert "withdrawn" not in result.text
        browser(web, x, "차단")
        x.user("write")
        assert page(x, web, **query).status_code == 403


def test_management_cas(x: Env) -> None:
    with http(x.c, x.rig) as web:

        def manage(**args: object) -> httpx.Response:
            return web.post(
                "/v2/connections", headers=AUTH, json={"workspace_id": str(x.w), **args}
            )

        grants = next(
            p["grants"]
            for p in manage(operation="list").json()["connections"]
            if p["id"] == str(x.p.id)
        )
        assert len(grants) == 7
        req: dict[str, object] = {
            "operation": "replace",
            "profile_id": str(x.p.id),
            "generation": 1,
            "expected": grants[:1],
            "grants": [],
        }
        assert manage(**req).status_code == 409
        assert manage(**req, expected_tasks=[], tasks=[]).status_code == 409
        assert (
            manage(
                **req,
                expected_tasks=grants[1:],
                tasks=[{**grants[1], "task_id": str(uuid4())}],
            ).status_code
            != 200
        )
        assert len(x.snapshot().tasks) == 6
        assert manage(**req, expected_tasks=grants[1:], tasks=[]).status_code == 200
        assert x.snapshot() == Permissions()
        assert (
            manage(**req, expected_tasks=grants[1:], tasks=grants[1:]).status_code
            == 409
        )


def browser(web: httpx.Client, x: Env, state: str) -> None:
    if os.getenv("PHASE1_BROWSER_SCREENSHOTS"):
        subprocess.run(
            ["node", "tasks.cjs"],
            cwd=Path(__file__).parent / "browser",
            check=True,
            timeout=40,
            env={
                **os.environ,
                "BASE": str(web.base_url).rstrip("/"),
                "USER_TOKEN": USER.value,
                "WORKSPACE": str(x.w),
                "PROJECT": str(x.t.project_id),
                "STATE": state,
            },
        )


def test_operations_browser(x: Env) -> None:
    version = proof(x, b"synthetic evidence")
    with http(x.c, x.rig) as web:
        x.user("read")
        port = web.base_url.port
        assert port
        a, b = TaskClient(), TaskClient()
        a.select(settings(x, port), x.t)
        b.select(settings(x, port, True), x.t)

        receipts: list[tuple[UUID, TaskReceipt]] = []

        async def scenario() -> None:
            await claim(a)
            # Observe the initial receipt via the existing public protocol;
            # subsequent mutations are still committed through TaskClient.
            raw = task(x, "get_receipt", command="claim_task", request_key="start")
            response = web.post("/v2/agent", headers=headers(x.c), content=raw)
            assert response.status_code == 200
            receipts.append(
                (x.p.actor.id, TaskReceipt.model_validate(response.json()["result"]))
            )
            progress = await a.commit(
                a.prepare(UPDATE, "progress", **params(UPDATE, version))
            )
            receipts.append((x.p.actor.id, progress))
            await review(a)
            cp = await a.commit(a.prepare(CP, "record", **params(CP, version)))
            receipts.append((x.p.actor.id, cp))
            await review(a)
            offer = await a.commit(
                a.prepare(
                    "offer_handoff",
                    "send",
                    checkpoint_id=str(cp.target_id),
                    target_profile_id=str(x.dest.id),
                    offer_seconds=40,
                )
            )

            receipts.append((x.p.actor.id, offer))

            def availability() -> str:
                reply = page(x, web, "handoffs", task_id=str(x.t.task_id))
                return str(reply.json()["items"][0]["availability"])

            assert availability() == "available"
            x.now += timedelta(seconds=40)
            assert availability() == "expired"
            x.now -= timedelta(seconds=40)
            snapshot = x.ids.permission_snapshot(USER, x.dest)
            x.grant(Permissions(snapshot.legacy))
            assert availability() == "stale"
            x.grant(snapshot)
            assert (await b.inbox()).items[0].offer_id == offer.target_id
            b.confirm(await b.step(offer_id=offer.target_id))
            taken = await b.commit(
                b.prepare(
                    "accept_handoff",
                    "take",
                    offer_id=str(offer.target_id),
                    lease_seconds=60,
                )
            )
            assert (
                taken.result_ref
                and b.current
                and b.current.lease
                and b.current.lease.fence == 2
            )
            receipts.append((x.dest.actor.id, taken))
            # Same Task, same B credential and same immutable evidence via
            # independent executable CLI and MCP adapters.
            account = replace(x.c, profile=x.dest, key=x.token)
            path = setup_profile(account, x.rig, port)
            raw = task(x, "get_receipt", command="accept_handoff", request_key="take")
            cli = run(path, raw)
            assert cli.returncode == 0 and not cli.stderr
            assert json.loads(cli.stdout)["result"]["receipt_id"] == str(
                taken.receipt_id
            )
            with peer(path) as p:
                p.initialize("2025-06-18")
                for v in ("1.0", "1.1"):
                    assert call(p, body(account, version=v))["version"] == v
                assert (
                    call(
                        p,
                        task(
                            x,
                            "get_context",
                            expected_task_revision=taken.after_revision,
                        ),
                    )["result"]["task_revision"]
                    == taken.after_revision
                )
                assert call(
                    p,
                    task(
                        x,
                        "get_evidence",
                        artifact_version_id=str(version),
                        locator="whole",
                        mode="content",
                    ),
                )["result"]["content_base64"]
            with pytest.raises(Stopped):
                await a.for_action()
            assert availability() == "closed"
            await review(b)
            verified = await b.commit(
                b.prepare(UPDATE, "verify", **params(UPDATE, version))
            )
            receipts.append((x.dest.actor.id, verified))
            await review(b)
            finished = await b.commit(b.prepare("finish_task", "done"))
            receipts.append((x.dest.actor.id, finished))

        asyncio.run(scenario())
        audit(x.path, x.t, receipts)
        assert len(receipts) == 7
        result = page(x, web, "handoffs", task_id=str(x.t.task_id))
        assert result.json()["items"][0]["successor"]["task"]["fence"] == 2
        assert result.json()["current"]["task"]["status"] == "completed"
        assert "synthetic evidence" not in result.text
        browser(web, x, "완료")


def test_expired_recovery(x: Env) -> None:
    with http(x.c, x.rig) as web:
        x.user("read", "write")
        x.start()
        assert not isinstance(x.recover(), Receipt)
        x.now += timedelta(seconds=1)
        browser(web, x, "만료")
        assert isinstance(x.recover(), Receipt)
        current = page(x, web, task_id=str(x.t.task_id)).json()["current"]["task"]
        assert current["owner_id"] == str(x.dest.actor.id) and current["fence"] == 2


@pytest.mark.skipif(
    not os.getenv("PHASE1_BROWSER_SCREENSHOTS"), reason="requires Chromium"
)
def test_manager_delivery(x: Env) -> None:
    with http(x.c, x.rig) as web:
        subprocess.run(
            ["node", "manager.cjs"],
            cwd=Path(__file__).parent / "browser",
            check=True,
            timeout=60,
            env={
                **os.environ,
                "BASE": str(web.base_url).rstrip("/"),
                "USER_TOKEN": USER.value,
                "WORKSPACE": str(x.w),
                "OTHER": str(uuid4()),
                "PROFILE": str(x.p.id),
                "SECOND": str(x.dest.id),
            },
        )
        assert x.snapshot() == Permissions()
        records = x.ids.connections(USER, x.w)
        assert len(records) == 3
        assert x.ids.inspect(USER, x.w, x.dest.id).generation == 2
        assert not x.ids.inspect(USER, x.w, x.dest.id).active
