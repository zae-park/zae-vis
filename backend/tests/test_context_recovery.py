import asyncio
import json
import os
from pathlib import Path

import pytest
from test_context_client import SETTINGS, response
from test_context_contract import TARGET

from zaevis.interfaces.agent_cli import Settings
from zaevis.interfaces.agent_result import Response
from zaevis.interfaces.context_client import ContextClient, Phase
from zaevis.interfaces.context_recovery import SelectionStore, Window


@pytest.mark.skipif(os.name != "posix", reason="private POSIX directory")
def test_consent_restart_and_logout(tmp_path: Path) -> None:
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
