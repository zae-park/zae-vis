import asyncio
import json
from pathlib import Path
from uuid import UUID

from test_context_contract import P, T, W, package

from zaevis.application.context import ContextPackage
from zaevis.application.context_budget import assemble
from zaevis.domain.core import Scope
from zaevis.interfaces.agent_cli import Settings
from zaevis.interfaces.agent_result import Response
from zaevis.interfaces.context_client import ContextClient, Phase

SETTINGS = Settings(profile_id=UUID(int=50), generation=1, secrets=Path("/synthetic"))
SCOPE = Scope(W, P)


def response(scope: Scope = SCOPE, extra: bool = False, revision: int = 8) -> Response:
    p = package(scope, revision, extra)
    value = assemble(
        scope=p.scope,
        generated_at=p.generated_at,
        project_revision=p.project_revision,
        task_revision=p.task_revision,
        state=p.state,
        rules=p.mandatory_rules,
        decisions=(),
        limit=8192,
    )
    assert isinstance(value, ContextPackage)
    return {
        "version": "1.1",
        "operation": "get_context",
        "result": value.model_dump(mode="json"),
    }


def test_clock_and_review() -> None:
    async def scenario() -> None:
        calls: list[bytes] = []
        now = 0
        change = False

        async def fetch(settings: Settings, data: bytes) -> Response:
            calls.append(data)
            return response(extra=change)

        c = ContextClient(fetch, lambda: float(now))
        assert await c.step() is None and not calls
        c.select(SETTINGS, SCOPE)
        p = await c.step()
        assert p and len(calls) == 1 and "query" not in json.loads(calls[0])
        now = 299
        assert await c.step() is p
        now = 300
        await c.step()
        assert len(calls) == 2
        now += 3600
        assert len(calls) == 2
        change = True
        assert (
            await c.for_action("edit") is None and c.phase == Phase.REVIEW and c.current
        )
        c.confirm(c.current)
        assert await c.for_action("edit")
        assert len(calls) == 4

    asyncio.run(scenario())


def test_switch_and_concurrency() -> None:
    async def scenario() -> None:
        hold = asyncio.Event()
        started = asyncio.Event()
        calls: list[bytes] = []

        async def fetch(settings: Settings, data: bytes) -> Response:
            calls.append(data)
            started.set()
            await hold.wait()
            return response()

        c = ContextClient(fetch)
        c.select(SETTINGS, SCOPE)
        old = asyncio.create_task(c.for_action("edit"))
        await started.wait()
        c.select(SETTINGS, Scope(W, P, T))
        hold.set()
        assert await old is None and c.current is None
        assert await c.step() is None and c.phase == Phase.BLOCKED
        c.select(SETTINGS, SCOPE)
        assert all(await asyncio.gather(c.for_action("edit"), c.for_action("edit")))
        assert len(calls) == 3

    asyncio.run(scenario())


def test_initial_and_cancel() -> None:
    async def scenario() -> None:
        started = asyncio.Event()

        async def delayed(settings: Settings, data: bytes) -> Response:
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                return response()
            raise AssertionError

        c = ContextClient(delayed)
        c.select(SETTINGS, SCOPE)
        assert await c.step(query="search") is None and not started.is_set()
        job = asyncio.create_task(c.for_action("edit"))
        await started.wait()
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)
        assert c.current is None and c.phase == Phase.UNBOUND

    asyncio.run(scenario())
