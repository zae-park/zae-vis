"""Public 1.2 semantic response checks, including real CLI and MCP processes."""

import json
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from typing import cast
from uuid import UUID

import pytest
from test_agent_access import Client
from test_agent_cli import run, setup_profile
from test_agent_http import body, headers, http
from test_agent_identity import Rig
from test_agent_mcp import peer
from test_agent_v12 import Obj, P, T, V, request, result, wire

from zaevis.application.context import ContextPackage
from zaevis.application.context_budget import content_bytes
from zaevis.interfaces import agent_wire_v12 as public
from zaevis.interfaces.agent_contract_v12 import parse_request
from zaevis.interfaces.agent_result import failure

pytest_plugins = ("test_agent_access",)
type Case = tuple[str, Obj, Obj, bool]


def size(doc: Obj) -> int:
    return len(content_bytes(ContextPackage.model_validate_json(wire(doc["result"]))))


def context_cases() -> Iterator[Case]:
    op = "get_context"
    req = request(op, project_id=P, task_id=T, expected_task_revision=5)
    task: Obj = {
        "objective": '가격 "한글" 🌏\n\\',
        "status": "in_progress",
        "next_action": "검토",
        "blockers": [],
        "criteria": [],
    }

    def answer(*ids: str, objective: str = task["objective"]) -> Obj:
        doc = result(
            op,
            scope={k: req[k] for k in ("workspace_id", "project_id", "task_id")},
            task_revision=5,
            project_revision=1,
            state={
                "project": {"objective": "가격", "status": "active"},
                "task": {**task, "objective": objective},
            },
            optional_evidence=[
                {
                    "checkpoint_id": key,
                    "task_id": T,
                    "task_revision": 4,
                    "summary": "과거",
                    "untrusted": True,
                }
                for key in ids
            ],
            budget={"limit": 8192, "used": 1, "method": "utf8_bytes_v1"},
        )
        doc["result"]["budget"]["used"] = size(doc)
        return doc

    bad = answer(objective="a")
    bad["result"]["state"]["task"]["objective"] = "a" * (10517 - size(bad))
    bad["result"]["budget"]["used"] = 1
    assert size(bad) == 10516
    yield "F01", req, bad, False
    for offset in (-1, 0, 1):
        doc = answer()
        limit = size(doc) + offset
        doc["result"]["budget"]["limit"] = limit
        if offset < 0:
            doc["result"]["budget"]["used"] = limit
        yield f"limit-{offset}", {**req, "budget_bytes": limit}, doc, offset >= 0
    for delta in (-1, 1):
        doc = answer()
        doc["result"]["budget"]["used"] += delta
        yield f"used-{delta}", req, doc, False
    asked = {**req, "checkpoint_id": V}
    other = str(UUID(int=20))
    yield "F02", asked, answer(other), False
    yield "unsolicited", req, answer(V), False
    yield "two-history", asked, answer(V, V), False
    yield "history", asked, answer(V), True
    yield "omitted", asked, answer(), True
    yield (
        "budget-omitted",
        asked,
        result(op, **{**answer()["result"], "omitted": ["BUDGET"]}),
        True,
    )


def pages() -> Iterator[Case]:
    a, b, c = (str(UUID(int=i)) for i in (20, 21, 22))
    for op, key in (("list_knowledge", "asset_id"), ("list_handoffs", "offer_id")):
        item = result(op)["result"]["items"][0]
        for label, ids, cursor, limit, after, valid in (
            ("F03", (a, b), c, 1, None, False),
            ("count", (a, b), None, 1, None, False),
            ("duplicate", (a, a), None, 2, None, False),
            ("reverse", (b, a), None, 2, None, False),
            ("before", (a,), None, 2, b, False),
            ("equal", (a,), None, 2, a, False),
            ("wrong-next", (a, b), a, 2, None, False),
            ("empty-next", (), a, 2, None, False),
            ("short-next", (a,), a, 2, None, False),
            ("empty", (), None, 2, c, True),
            ("last", (b,), None, 2, a, True),
            ("full", (b, c), None, 2, a, True),
            ("more", (b, c), c, 2, a, True),
        ):
            req = request(op, limit=limit)
            if after:
                req["after"] = after
            yield (
                f"{label}-{op}",
                req,
                result(op, items=[{**item, key: id_} for id_ in ids], next=cursor),
                valid,
            )


CASES = [*context_cases(), *pages()]


@pytest.mark.parametrize(
    ("name", "req", "doc", "valid"), CASES, ids=[case[0] for case in CASES]
)
def test_pair(name: str, req: Obj, doc: Obj, valid: bool) -> None:
    parsed = parse_request(wire(req))
    if valid:
        assert public.validate(parsed, wire(doc), 200) == doc
    else:
        with pytest.raises(ValueError):
            public.validate(parsed, wire(doc), 200)


@pytest.mark.parametrize(
    ("name", "req", "doc", "valid"),
    [
        c
        for c in CASES
        if not c[3] or c[0] in ("history", "more-list_knowledge", "budget-omitted")
    ],
    ids=lambda v: v if isinstance(v, str) else None,
)
def test_processes(
    client: Client, rig: Rig, name: str, req: Obj, doc: Obj, valid: bool
) -> None:
    raw = wire(req)
    reply = wire(doc)
    calls: list[bytes] = []

    class Stub(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            calls.append(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response_only(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

    with HTTPServer(("127.0.0.1", 0), Stub) as server:
        path = setup_profile(client, rig, server.server_port)
        thread = Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        try:
            cli = run(path, raw)
            with peer(path) as p:
                p.initialize("2025-06-18")
                p.write(
                    "tools/call",
                    3,
                    name="zaevis_request",
                    arguments={"request_json": raw.decode()},
                )
                mcp = cast(Obj, p.read()["result"])
        finally:
            server.shutdown()
            thread.join()
    assert calls == [raw, raw]
    expected = doc if valid else failure("INVALID_RESPONSE", "1.2")
    assert (cli.returncode, mcp["isError"]) == ((0, False) if valid else (5, True))
    assert cli.stderr == (b"" if valid else b"INVALID_RESPONSE\n")
    assert len(cli.stdout.splitlines()) == 1
    assert json.loads(cli.stdout) == json.loads(mcp["content"][0]["text"]) == expected


@pytest.mark.parametrize(
    ("req", "doc"),
    [
        (req, doc)
        for name, req, doc, _ in CASES
        if name in ("F01", "F02", "F03-list_knowledge")
    ],
)
def test_server_projection(
    client: Client, rig: Rig, monkeypatch: pytest.MonkeyPatch, req: Obj, doc: Obj
) -> None:
    from zaevis.interfaces import agent_result

    calls: list[int] = []

    def invalid(*args: object) -> Obj:
        calls.append(1)
        return doc

    monkeypatch.setattr(agent_result, "_inherited", invalid)
    with http(client, rig) as web:
        response = web.post("/v2/agent", headers=headers(client), content=wire(req))
        assert response.status_code == 404 and response.json() == failure(
            "UNAVAILABLE", "1.2"
        )
    assert calls == [1]


def test_live_history_budget(client: Client, rig: Rig) -> None:
    from test_task_adapter import dump
    from test_task_handoff import Pair

    x = Pair(client, rig)
    client.api.clock = lambda: x.now
    before = dump(x.path)
    with http(client, rig) as web:

        def read(**fields: object) -> Obj:
            raw = body(
                client, "get_context", version="1.2", task_id=str(x.t.task_id), **fields
            )
            response = web.post("/v2/agent", headers=headers(client), content=raw)
            assert response.status_code == 200, response.text
            doc = response.json()
            assert size(doc) == doc["result"]["budget"]["used"]
            return doc["result"]

        base = read()
        assert not base["optional_evidence"]
        cp = str(x.cp)
        (history,) = read(checkpoint_id=cp)["optional_evidence"]
        assert history["checkpoint_id"] == cp and history["untrusted"] is True
        small = read(checkpoint_id=cp, budget_bytes=base["budget"]["used"])
        assert small["optional_evidence"] == [] and small["omitted"] == ["BUDGET"]
    assert dump(x.path) == before
