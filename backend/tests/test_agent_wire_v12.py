"""Exercise the public protocol with the real local registry, ledger and subprocesses."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from threading import Event
from typing import Any, cast
from uuid import uuid4

import httpx
import pytest
from test_agent_access import Client
from test_agent_cli import run, setup_profile
from test_agent_http import body, headers, http
from test_agent_identity import USER, Rig
from test_agent_mcp import Peer, peer
from test_task_adapter import dump
from test_task_lease import Env
from test_task_progress import CP, UPDATE, params, proof

from zaevis.domain.knowledge import ReviewChoice
from zaevis.domain.task_access import Permissions
from zaevis.infrastructure.sqlite import transaction
from zaevis.interfaces.agent_contract import operation_names

pytest_plugins = ("test_agent_access",)
URL = "/v2/agent"
type Json = dict[str, Any]


@pytest.fixture
def x(client: Client, rig: Rig) -> Env:
    x = Env(client, rig)
    client.api.clock = lambda: x.now
    x.grant(
        Permissions(
            x.dest_grants.legacy,
            tuple(replace(g, actor_id=x.dest.actor.id) for g in x.all.tasks),
        )
    )
    return x


def task(x: Env, op: str, **fields: object) -> bytes:
    return body(x.c, op, version="1.2", task_id=str(x.t.task_id), **fields)


def post(web: httpx.Client, c: Client, data: bytes, status: int = 200) -> Json:
    response = web.post(URL, headers=headers(c), content=data)
    assert response.status_code == status, response.text
    assert response.headers["cache-control"] == "no-store"
    assert c.key.value not in response.text
    doc = response.json()
    assert doc["version"] == "1.2"
    return doc


def call(p: Peer, data: bytes, error: bool = False) -> Json:
    p.write(
        "tools/call",
        3,
        name="zaevis_request",
        arguments={"request_json": data.decode()},
    )
    result = cast(Json, p.read()["result"])
    assert result["isError"] is error, result
    return json.loads(result["content"][0]["text"])


def test_all_transports(x: Env) -> None:
    a = x.c
    b = replace(a, profile=x.dest, key=x.token)
    version = proof(x, "가격표".encode())
    with http(a, x.rig) as web:
        assert web.base_url.port
        path = setup_profile(b, x.rig, web.base_url.port)

        def write(op: str, n: int, f: int, **fields: object) -> Json:
            return post(
                web,
                a,
                task(
                    x,
                    op,
                    expected_revision=n,
                    expected_fence=f,
                    request_key=op,
                    **fields,
                ),
            )["result"]

        assert write("claim_task", 2, 0, lease_seconds=1)["after_revision"] == 3
        assert write("renew_task", 3, 1, lease_seconds=2)["after_revision"] == 4
        x.now += timedelta(seconds=3)
        assert write("reacquire_task", 4, 1, lease_seconds=120)["after_revision"] == 5
        assert write(UPDATE, 5, 2, **params(UPDATE, version))["after_revision"] == 6
        cp = write(CP, 6, 2, **params(CP, version))["target_id"]
        offer = {
            "expected_revision": 6,
            "expected_fence": 2,
            "checkpoint_id": cp,
            "target_profile_id": str(x.dest.id),
            "offer_seconds": 60,
        }
        old = post(web, a, task(x, "offer_handoff", request_key="old", **offer))[
            "result"
        ]["target_id"]
        assert (
            post(
                web,
                a,
                task(
                    x,
                    "end_handoff",
                    request_key="end",
                    offer_id=old,
                    expected_revision=6,
                    outcome="revoked",
                ),
            )["result"]["outcome"]
            == "revoked"
        )
        key = post(web, a, task(x, "offer_handoff", request_key="offer", **offer))[
            "result"
        ]["target_id"]
        accept = task(
            x,
            "accept_handoff",
            request_key="take",
            offer_id=key,
            expected_revision=6,
            lease_seconds=120,
        )
        with peer(path) as p:
            p.initialize("2025-06-18")
            p.write("tools/list", 2)
            tools = json.dumps(p.read())
            assert "1.2" in tools and all(op in tools for op in operation_names("1.2"))
            for v in ("1.0", "1.1"):
                assert call(p, body(b, version=v))["version"] == v
            assert len(call(p, task(x, "list_handoffs"))["result"]["items"]) == 2
            assert (
                call(p, task(x, "get_handoff", offer_id=key))["result"]["checkpoint_id"]
                == cp
            )
            receipt = call(p, accept)
            assert receipt["result"]["outcome"] == "accepted"
            before = dump(x.path)
            assert post(web, b, accept) == receipt
            cli = run(path, accept)
            assert (
                cli.returncode == 0
                and not cli.stderr
                and json.loads(cli.stdout) == receipt
            )
            assert (
                call(
                    p,
                    task(
                        x, "get_receipt", command="accept_handoff", request_key="take"
                    ),
                )["result"]
                == receipt["result"]
            )
            assert (
                call(p, accept.replace(b'"take"', b'"new"'), True)["code"]
                == "UNAVAILABLE"
            )
            assert dump(x.path) == before
            assert call(p, task(x, "get_own_lease"))["result"]["fence"] == 3
            assert (
                call(p, task(x, "get_context", expected_task_revision=7))["result"][
                    "task_revision"
                ]
                == 7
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
            assert post(web, a, task(x, "get_own_lease"), 404)["code"] == "UNAVAILABLE"
            assert (
                call(
                    p,
                    task(
                        x,
                        "finish_task",
                        expected_revision=7,
                        expected_fence=3,
                        request_key="finish",
                    ),
                )["result"]["after_revision"]
                == 8
            )
            assert x.state().revision == 8 and call(p, accept) == receipt


def test_inherited_and_actions(x: Env) -> None:
    c = x.c
    r = c.runtime
    src = r.event(b"prices")
    uid = uuid4()
    x.approve(replace(x.all, legacy=(x.read, c.propose)))
    with http(c, x.rig) as web:

        def read(op: str, **fields: object) -> Json:
            return post(web, c, body(c, op, version="1.2", **fields))["result"]

        info = read("get_capabilities", task_id=str(x.t.task_id))
        assert info["verified_clients"] == [] and set(info["grant_eligible"]) == set(
            operation_names("1.2")
        ) == set(info["server_operations"])
        assert set(read("get_capabilities")["actions"]) == {"read", "propose"}
        assert read("get_task", task_id=str(x.t.task_id))["revision"] == 2
        raw = body(
            c,
            "propose_knowledge",
            version="1.2",
            proposal_id=str(uid),
            request_key="test",
            source={"event_id": str(src.event_id), "observed_hash": src.observed_hash},
            fact={"subject": "s", "predicate": "p", "value": 1},
        )
        proposal = post(web, c, raw)["result"]
        assert read("get_receipt", request_key="test") == proposal
        assert (
            web.post(
                URL, headers=headers(c), content=raw.replace(b'"1.2"', b'"1.1"')
            ).json()["result"]
            == proposal
        )
        assert (
            post(web, c, raw.replace(b'"value": 1', b'"value": 2'), 409)["code"]
            == "IDEMPOTENCY_CONFLICT"
        )
        saved = r.commands.review_knowledge(
            r.user, "approve", r.scope, uid, ReviewChoice.APPROVE
        )
        assert (
            read("get_knowledge", asset_id=str(saved.result.result_ref))["revision"]
            == 1
        )
        assert read("list_knowledge")["items"]
        x.approve(Permissions((x.read,), ()))
        info = read("get_capabilities", task_id=str(x.t.task_id))
        assert (
            info["actions"] == ["read"]
            and "get_evidence" in info["grant_eligible"]
            and "get_own_lease" not in info["grant_eligible"]
        )
        x.ids.rotate(USER, x.w, x.p.id, 1)
        assert post(web, c, raw, 401)["code"] == "UNAUTHENTICATED"


@pytest.mark.parametrize("size", [65535, 65536, 65537])
def test_read_only(x: Env, size: int) -> None:
    r = x.c.runtime
    source = r.event(b"source")
    v = r.artifact(source, b"x" * size).artifact_version_id
    x.approve(Permissions((x.read,), ()))
    raw = task(x, "get_evidence", artifact_version_id=str(v), locator="whole")
    with http(x.c, x.rig) as web:
        assert post(web, x.c, raw)["result"]["byte_length"] == size
        result = post(
            web, x.c, raw[:-1] + b',"mode":"content"}', 413 if size > 65536 else 200
        )
        assert (
            result["code"] == "RESPONSE_TOO_LARGE"
            if size > 65536
            else result["result"]["content_base64"]
        )
        r.retract(source)
        assert post(web, x.c, raw, 404)["code"] == "UNAVAILABLE"


@pytest.mark.parametrize("change", ["rotate", "expiry", "revoke", "evidence"])
def test_wait(x: Env, change: str, monkeypatch: pytest.MonkeyPatch) -> None:
    x.approve(
        replace(
            x.all,
            tasks=tuple(
                replace(g, expires_at=x.now + timedelta(seconds=1)) for g in x.all.tasks
            ),
        )
    )
    raw = task(
        x,
        "claim_task",
        request_key="wait",
        expected_revision=2,
        expected_fence=0,
        lease_seconds=1,
    )
    r = x.c.runtime
    event = r.event(b"original")
    if change == "evidence":
        version = r.artifact(event, b"proof").artifact_version_id
        assert version
        x.start()
        raw = task(
            x,
            UPDATE,
            request_key="pending",
            expected_revision=3,
            expected_fence=1,
            **params(UPDATE, version),
        )
    ready = Event()
    authenticate = x.ids.authenticate
    from uuid import UUID

    from zaevis.interfaces.agent_identity import Evidence
    from zaevis.interfaces.agent_secrets import Secret

    def notify(w: UUID, p: UUID, s: Secret) -> Evidence:
        result = authenticate(w, p, s)
        ready.set()
        return result

    monkeypatch.setattr(x.ids, "authenticate", notify)
    with http(x.c, x.rig) as web, ThreadPoolExecutor(1) as pool:
        with transaction(x.path) as db:
            future = pool.submit(post, web, x.c, raw, 404)
            assert ready.wait(4)
            if change == "evidence":
                from zaevis.domain.evidence import SourceDisposition, SourceTarget
                from zaevis.infrastructure.evidence import SQLiteEvidenceRepository

                SQLiteEvidenceRepository(x.path, connection=db).change_source(
                    r.scope,
                    SourceDisposition(SourceTarget.from_ref(event)),
                    r.user,
                    tuple(r.grants),
                    x.now,
                )
            elif change == "rotate":
                x.ids.rotate(USER, x.w, x.p.id, 1)
            elif change == "expiry":
                x.now += timedelta(seconds=1)
            else:
                x.c.allow()
        assert future.result()["code"] == "UNAVAILABLE"
        assert x.state().revision == (3 if change == "evidence" else 2)


def test_cli_rejects_false_responses(x: Env) -> None:
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from test_agent_v12 import request, result, wire

    from zaevis.interfaces.agent_cli import Settings, send
    from zaevis.interfaces.agent_result import failure

    raw = wire(request("claim_task"))
    good = wire(result("claim_task"))
    replies: list[tuple[int, bytes, str, int]] = []

    class Stub(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            assert self.rfile.read(int(self.headers["Content-Length"])) == raw
            status, data, media, delta = replies.pop()
            self.send_response_only(status)
            self.send_header("Content-Type", media)
            self.send_header("Content-Length", str(len(data) + delta))
            self.end_headers()
            self.wfile.write(data)

    with HTTPServer(("127.0.0.1", 0), Stub) as server, ThreadPoolExecutor(1) as pool:
        path = setup_profile(x.c, x.rig, server.server_port, 2)
        settings = Settings.load(path)
        server.timeout = 5

        def check(
            data: bytes,
            status: int = 200,
            media: str = "application/json",
            delta: int = 0,
            *,
            subprocess: bool = False,
            code: str = "INVALID_RESPONSE",
        ) -> None:
            replies.append((status, data, media, delta))
            job = pool.submit(server.handle_request)
            if subprocess:
                proc = run(path, raw)
                assert proc.stderr == (code + "\n").encode() and proc.returncode == (
                    2 if code == "UNSUPPORTED_VERSION" else 5
                )
                assert (
                    len(proc.stdout.splitlines()) == 1
                    and x.c.key.value.encode() not in proc.stdout
                )
                reply = json.loads(proc.stdout)
            else:
                reply = send(settings, raw)
            job.result()
            assert reply == failure(code, "1.2") and not replies

        check(
            wire(failure("UNSUPPORTED_VERSION", "1.0")),
            400,
            subprocess=True,
            code="UNSUPPORTED_VERSION",
        )
        check(wire(result("claim_task", request_key="wrong")), subprocess=True)
        for bad in (
            {"target_id": str(uuid4())},
            {"aggregate_id": str(uuid4())},
            {"after_revision": 33},
            {"result_ref": str(uuid4())},
            {"extra": 1},
            {"status": "unknown"},
            {"command": "renew_task"},
        ):
            check(wire(result("claim_task", **bad)))
        for invalid in (
            good[:-1],
            good + b"\xff",
            good[:-1] + b',"version":"1.2"}',
            good[:-1] + b',"x":NaN}',
            good.ljust(1048577),
            wire(result("claim_task", request_key=x.c.key.value)),
        ):
            check(invalid)
        check(good, 302)
        check(good, media="text/html")
        check(good, delta=1)
        check(wire(failure("UNAVAILABLE", "1.2")), 401)
        check(wire(failure("UNKNOWN", "1.2")), 404)


def test_failures(x: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    import sqlite3

    from zaevis.interfaces import agent_wire_v12 as wire
    from zaevis.interfaces import task_adapter_v12 as adapter

    raw = task(
        x,
        "claim_task",
        request_key="k",
        expected_revision=2,
        expected_fence=0,
        lease_seconds=1,
    )
    with http(x.c, x.rig) as web:
        before = dump(x.path)
        assert (
            post(web, x.c, raw[:-1] + b',"actor_id":"x"}', 400)["code"]
            == "INVALID_REQUEST"
        )
        for bad in (
            raw[:-1] + b',"version":"1.2"}',
            raw.replace(b'"k"', b'{"n":1,"n":2}'),
            raw.replace(
                b'"expected_revision": 2', b'"expected_revision": 9007199254740993'
            ),
        ):
            assert web.post(URL, headers=headers(x.c), content=bad).status_code == 400
        assert (
            web.post(
                URL, headers=headers(x.c), content=raw.replace(b'"1.2"', b'"9.1"')
            ).json()["code"]
            == "UNSUPPORTED_VERSION"
        )

        def fail(*args: object) -> None:
            raise error

        busy = sqlite3.OperationalError("private")
        busy.sqlite_errorcode = sqlite3.SQLITE_BUSY
        with monkeypatch.context() as m:
            m.setattr(adapter, "_record", fail)
            for error, status, code in (
                (busy, 503, "TEMPORARY_FAILURE"),
                (sqlite3.IntegrityError("private"), 404, "UNAVAILABLE"),
                (RuntimeError("private"), 500, "INTERNAL_ERROR"),
            ):
                assert post(web, x.c, raw, status) == {
                    "version": "1.2",
                    "code": code,
                    "retryable": status == 503,
                }
        assert before == dump(x.path)
        with monkeypatch.context() as m:
            m.setattr(wire, "MAX_RESPONSE", 100)
            assert post(web, x.c, raw, 413)["code"] == "RESPONSE_TOO_LARGE"
        assert post(web, x.c, raw)["result"]["after_revision"] == 3
        assert x.state().revision == 3


def test_claim_race_and_restart(x: Env) -> None:
    from threading import Barrier

    from test_agent_identity import OWNER

    from zaevis.interfaces.agent_identity import AgentIdentities
    from zaevis.interfaces.local_auth import LocalIdentities

    raw = task(
        x,
        "claim_task",
        request_key="first",
        expected_revision=2,
        expected_fence=0,
        lease_seconds=1,
    )
    cap = task(x, "get_capabilities")
    c = x.c
    barrier = Barrier(2)
    with http(c, x.rig) as web, ThreadPoolExecutor(2) as pool:

        def send(key: bytes) -> httpx.Response:
            barrier.wait(timeout=5)
            return web.post(URL, headers=headers(c), content=raw.replace(b"first", key))

        responses = list(pool.map(send, [b"first", b"second"]))
        assert sorted(r.status_code for r in responses) == [200, 404]
        winner = next(r for r in responses if r.status_code == 200)
        assert x.state().revision == 3
    before = dump(x.path)
    x.ids = c.api.identities = AgentIdentities(
        x.rig.path / "server",
        x.rig.client,
        LocalIdentities(x.rig.path / "users"),
        {x.w: OWNER},
    )
    with http(c, x.rig) as web:
        assert post(web, c, cap)["result"]["actions"] == ["read"]
        assert post(web, c, winner.request.content, 404)["code"] == "UNAVAILABLE"
        x.approve(x.all)
        assert post(web, c, winner.request.content) == winner.json()
        assert dump(x.path) == before
