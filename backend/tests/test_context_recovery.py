import asyncio
import json
import os
from unittest.mock import MagicMock

import pytest
from test_agent_access import Client
from test_agent_cli import setup_profile
from test_agent_http import body
from test_agent_identity import Rig
from test_context_client import SCOPE, SETTINGS, response
from test_context_contract import TARGET, package

from zaevis.application.context import ContextPackage
from zaevis.application.context_budget import assemble
from zaevis.interfaces import agent_cli
from zaevis.interfaces.agent_cli import Settings
from zaevis.interfaces.agent_result import Response
from zaevis.interfaces.context_client import ContextClient, Phase
from zaevis.interfaces.context_recovery import Selection, SelectionStore, Window

pytest_plugins = ("test_agent_access",)


@pytest.mark.skipif(os.name != "posix", reason="private POSIX directory")
def test_consent_restart_and_logout(rig: Rig) -> None:
    tmp_path = rig.path / "selection"
    tmp_path.mkdir(mode=0o700)

    async def scenario() -> None:
        calls: list[bytes] = []

        async def fetch(settings: Settings, data: bytes) -> Response:
            calls.append(data)
            return response(TARGET, revision=8 if len(calls) == 1 else 9)

        store = SelectionStore(tmp_path)
        c = ContextClient(fetch, store=store)
        await c.resume(SETTINGS)
        assert await c.recover() is None and not calls
        c.select(SETTINGS, TARGET)
        assert await c.step() and not list(tmp_path.iterdir())
        c.remember()
        path = tmp_path / store.name
        assert path.stat().st_mode & 0o777 == 0o600
        assert set(json.loads(path.read_bytes())) == {
            "profile_id",
            "generation",
            "scope",
            "task_revision",
        }
        assert await c.recover() is None and c.phase == Phase.REVIEW
        fresh = ContextClient(fetch, store=store)
        await fresh.resume(SETTINGS)
        assert (
            fresh.error == "TASK_CHANGED"
            and fresh.current
            and fresh.current.task_revision == 9
        )
        assert all(
            json.loads(raw)["task_id"] == str(TARGET.task_id)
            and b"expected_task_revision" not in raw
            for raw in calls
        )
        assert await fresh.render(None) is None
        assert fresh.current
        fresh.confirm(fresh.current)
        fresh.remember()
        other = ContextClient(fetch, store=store)
        await other.resume(SETTINGS.model_copy(update={"generation": 2}))
        assert not path.exists() and len(calls) == 4
        fresh.remember()
        fresh.unbind()
        assert not list(tmp_path.iterdir())

    asyncio.run(scenario())


def test_window_and_retry() -> None:
    async def scenario() -> None:
        calls: list[bytes] = []
        reply: Response = response(TARGET)

        async def fetch(settings: Settings, data: bytes) -> Response:
            calls.append(data)
            return reply

        c = ContextClient(fetch)
        c.select(SETTINGS, TARGET)
        window = Window(
            total=10, conversation=3, system=2, tools=1, reserve=4, count=len
        )
        assert await c.render(window) is None and not calls
        assert await c.render(None, query="무시") and b"query" not in calls[-1]
        seen: list[str] = []

        def count(raw: str) -> int:
            seen.append(raw)
            return 12 if len(seen) == 1 else 10

        assert (
            await c.render(
                window.model_copy(update={"total": 20, "count": count}), query='한글🙂"'
            )
            == seen[-1]
        )
        assert (
            len(seen) == 2
            and json.loads(calls[-2])["query"] == '한글🙂"'
            and b"query" not in calls[-1]
        )
        assert (
            await c.render(window.model_copy(update={"total": 11})) is None
            and c.current is None
        )
        reply = {"version": "1.0", "code": "UNSUPPORTED_VERSION", "retryable": False}
        assert await c.render(None) is None and c.error == "UNSUPPORTED_VERSION"
        reply = {"version": "1.1", "operation": "get_context", "result": {}}
        assert await c.render(None) is None and c.current is None
        reply = {"version": "1.1", "code": "TEMPORARY_FAILURE", "retryable": True}
        assert await c.render(None) is None and len(calls) == 8

    asyncio.run(scenario())


def test_switched_resume(rig: Rig) -> None:
    async def scenario() -> None:
        started = asyncio.Event()
        release = asyncio.Event()

        async def fetch(settings: Settings, data: bytes) -> Response:
            if b"task_id" in data:
                started.set()
                await release.wait()
                return response(TARGET)
            return response(SCOPE)

        store = SelectionStore(rig.path)
        store.save(
            Selection(
                profile_id=SETTINGS.profile_id,
                generation=1,
                scope=TARGET,
                task_revision=8,
            )
        )
        client = ContextClient(fetch, store=store)
        pending = asyncio.create_task(client.resume(SETTINGS))
        await started.wait()
        client.select(SETTINGS, SCOPE)
        assert await client.step()
        release.set()
        await pending
        assert client.error is None

    asyncio.run(scenario())


def test_unsolicited_evidence() -> None:
    p = package(TARGET, extra=True)
    value = assemble(
        scope=p.scope,
        generated_at=p.generated_at,
        project_revision=p.project_revision,
        task_revision=p.task_revision,
        state=p.state,
        rules=p.mandatory_rules,
        decisions=(),
        ranked=p.optional_evidence,
        limit=8192,
    )
    assert isinstance(value, ContextPackage) and value.optional_evidence
    reply = response(TARGET)
    reply["result"] = value.model_dump(mode="json")

    async def fetch(settings: Settings, data: bytes) -> Response:
        return reply

    c = ContextClient(fetch)
    c.select(SETTINGS, TARGET)
    assert asyncio.run(c.render(None)) is None and c.current is None


def test_legacy_version(
    client: Client, rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = MagicMock()
    reply = connection.return_value.getresponse.return_value
    reply.status = 400
    reply.getheader.return_value = "application/json"
    reply.read.return_value = (
        b'{"version":"1.0","code":"UNSUPPORTED_VERSION","retryable":false}'
    )
    monkeypatch.setattr(agent_cli, "HTTPConnection", connection)
    result = agent_cli.send(
        Settings.load(setup_profile(client, rig, 18881)),
        body(client, "get_context", version="1.1"),
    )
    assert result == {
        "version": "1.1",
        "code": "UNSUPPORTED_VERSION",
        "retryable": False,
    }
