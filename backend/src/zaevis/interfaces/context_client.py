"""Single-event-loop reference caller. Network access occurs only on explicit steps."""

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from enum import StrEnum
from uuid import UUID

from zaevis.application.context import ContextPackage, ContextRequest, History
from zaevis.application.context_budget import content_bytes
from zaevis.domain.core import Scope
from zaevis.domain.work import ProjectStatus, TaskStatus
from zaevis.interfaces.agent_cli import Settings, send
from zaevis.interfaces.agent_result import Response
from zaevis.interfaces.agent_secrets import IdentityDenied
from zaevis.interfaces.context_recovery import Selection, SelectionStore, Window

type Transport = Callable[[Settings, bytes], Awaitable[Response]]


class Phase(StrEnum):
    UNBOUND = "unbound"
    LOADING = "loading"
    READY = "ready"
    REVIEW = "review"
    BLOCKED = "blocked"


async def local(settings: Settings, raw: bytes) -> Response:
    return await asyncio.to_thread(send, settings, raw)


def mandatory(p: ContextPackage) -> tuple[object, ...]:
    return (
        p.scope,
        p.project_revision,
        p.task_revision,
        p.state,
        tuple(sorted(p.mandatory_rules, key=lambda r: r.ref.asset_id)),
        tuple(sorted(p.decisions, key=lambda d: d.ref.asset_id)),
    )


def validate(reply: Response, request: ContextRequest) -> ContextPackage:
    if (
        reply.get("version") != "1.1"
        or reply.get("operation") != "get_context"
        or set(reply) != {"version", "operation", "result"}
    ):
        raise ValueError
    package = ContextPackage.model_validate_json(
        json.dumps(reply["result"], allow_nan=False)
    )
    if (
        package.model_dump(mode="json") != reply["result"]
        or any(
            item.checkpoint_id != request.checkpoint_id
            if isinstance(item, History)
            else request.query is None
            for item in package.optional_evidence
        )
        or package.scope != request.scope
        or package.budget.limit != request.budget_bytes
        or package.budget.used != len(content_bytes(package))
        or request.expected_task_revision not in (None, package.task_revision)
    ):
        raise ValueError
    return package


class ContextClient:
    def __init__(
        self,
        transport: Transport = local,
        clock: Callable[[], float] = time.monotonic,
        *,
        store: SelectionStore | None = None,
    ) -> None:
        self.store = store
        self.transport = transport
        self.clock = clock
        self.settings: Settings | None = None
        self.scope: Scope | None = None
        self.phase = Phase.UNBOUND
        self.current: ContextPackage | None = None
        self.error: str | None = None
        self._sequence = 0
        self._last = 0.0
        self._review_required = False
        self._baseline: tuple[object, ...] | None = None
        self._pending: asyncio.Task[ContextPackage | None] | None = None
        self._action: tuple[object, ...] | None = None

    def unbind(self) -> None:
        self._sequence += 1
        self.settings = self.scope = self.current = self.error = self._baseline = None
        self._pending = self._action = None
        self.phase = Phase.UNBOUND
        self._review_required = False
        if self.store:
            self.store.forget()

    def remember(self) -> None:
        if (
            not self.store
            or not self.settings
            or not self.current
            or self.phase != Phase.READY
        ):
            raise ValueError("confirmed selection required")
        self.store.save(
            Selection(
                profile_id=self.settings.profile_id,
                generation=self.settings.generation,
                scope=self.current.scope,
                task_revision=self.current.task_revision,
            )
        )

    async def resume(self, settings: Settings) -> None:
        if not self.store or self.settings:
            raise ValueError("resume requires a fresh client and a private store")
        try:
            saved = self.store.read()
        except (IdentityDenied, OSError, ValueError):
            return
        if (saved.profile_id, saved.generation) != (
            settings.profile_id,
            settings.generation,
        ):
            self.unbind()
            return
        self.settings, self.scope = settings, saved.scope
        self._review_required = True
        generation = self._sequence + 1
        await self.recover()
        if (
            self._sequence == generation
            and self.current
            and saved.task_revision != self.current.task_revision
        ):
            self.error = "TASK_CHANGED"

    async def recover(self) -> ContextPackage | None:
        return await self.step(refresh=True)

    async def render(
        self, window: Window | None, *, query: str | None = None
    ) -> str | None:
        if window and window.remaining <= 0:
            self._block_capacity()
            return None
        for search in (query, None) if query and window else (None,):
            package = await self.step(refresh=True, query=search)
            if not package or self.current is not package or self.phase != Phase.READY:
                return None
            rendered = package.model_dump_json()
            if window is None:
                return rendered
            try:
                size = window.count(rendered)
                if type(size) is not int or size <= 0:
                    raise ValueError
            except Exception:  # noqa: BLE001 - tokenizer plugins must fail closed
                self._block_capacity()
                return None
            if self.current is not package:
                return None
            if size <= window.remaining:
                return rendered
        self._block_capacity()
        return None

    def _block_capacity(self) -> None:
        self._sequence += 1
        self._pending = self._action = self.current = None
        self.phase = Phase.BLOCKED
        self.error = "CONTEXT_BUDGET_EXCEEDED"

    def select(self, settings: Settings, scope: Scope) -> None:
        self.unbind()
        self.settings, self.scope = settings, scope

    def confirm(self, shown: ContextPackage) -> None:
        if self.phase != Phase.REVIEW or self.current is not shown:
            raise ValueError("review the current package")
        self._review_required = False
        self._baseline = mandatory(shown)
        self.phase = Phase.READY

    async def step(
        self,
        *,
        refresh: bool = False,
        action: str | None = None,
        query: str | None = None,
        checkpoint_id: UUID | None = None,
        expected: int | None = None,
        limit: int = 8192,
    ) -> ContextPackage | None:
        if self.scope is None or self.settings is None:
            return None
        if self._baseline is None and (query is not None or checkpoint_id is not None):
            return None
        identity = (
            action,
            query,
            checkpoint_id,
            expected,
            type(expected),
            limit,
            type(limit),
        )
        if (
            action
            and self._action == identity
            and self._pending
            and not self._pending.done()
        ):
            generation = self._sequence
            shared = await asyncio.shield(self._pending)
            return shared if generation == self._sequence else None
        if (
            not refresh
            and action is None
            and query is None
            and checkpoint_id is None
            and expected is None
            and self.phase == Phase.READY
            and self.current
            and self.current.budget.limit == limit
            and self.clock() - self._last < 300
        ):
            return self.current
        self._sequence += 1
        sequence = self._sequence
        self.phase = Phase.LOADING
        self.current = self.error = None
        scope = self.scope
        self._action = identity
        job = asyncio.create_task(
            self._load(
                sequence, self.settings, scope, query, checkpoint_id, expected, limit
            )
        )
        self._pending = job
        try:
            result = await asyncio.shield(job)
            return result if sequence == self._sequence else None
        except asyncio.CancelledError:
            if self._sequence == sequence:
                self.unbind()
            job.cancel()
            raise
        finally:
            if self._pending is job:
                self._pending = self._action = None

    async def _load(
        self,
        seq: int,
        settings: Settings,
        scope: Scope,
        query: str | None,
        checkpoint: UUID | None,
        expected: int | None,
        limit: int,
    ) -> ContextPackage | None:
        failure = "UNAVAILABLE"
        try:
            request = ContextRequest(
                workspace_id=scope.workspace_id,
                project_id=scope.project_id,
                task_id=scope.task_id,
                query=query,
                checkpoint_id=checkpoint,
                expected_task_revision=expected,
                budget_bytes=limit,
            )
            raw = json.dumps(
                {
                    "version": "1.1",
                    "operation": "get_context",
                    **request.model_dump(mode="json", exclude_none=True),
                }
            ).encode()
            reply: Response = {}
            for attempt in range(2):
                if seq != self._sequence:
                    return None
                reply = await self.transport(settings, raw)
                if seq != self._sequence:
                    return None
                if attempt or reply != {
                    "version": "1.1",
                    "code": "TEMPORARY_FAILURE",
                    "retryable": True,
                }:
                    break
            if reply.get("code") in ("UNSUPPORTED_VERSION", "CONTEXT_BUDGET_EXCEEDED"):
                failure = str(reply["code"])
            package = validate(reply, request)
        except (ValueError, TypeError, OSError, RuntimeError, RecursionError):
            if seq == self._sequence:
                self.phase = Phase.BLOCKED
                self._baseline = None
                self._review_required = True
                self.error = failure
            return None
        self.current = package
        self._last = self.clock()
        values = mandatory(package)
        if self._review_required or (
            self._baseline is not None and self._baseline != values
        ):
            self._review_required = True
            self.phase = Phase.REVIEW
            return None
        self._baseline = values
        self.phase = Phase.READY
        return package

    async def for_action(self, name: str) -> ContextPackage | None:
        if not name.strip():
            raise ValueError("action required")
        package = await self.step(action=name)
        if package is None or self.current is not package or self.phase != Phase.READY:
            return None
        t, p = package.state.task, package.state.project
        if (p and p.status == ProjectStatus.ARCHIVED) or (
            t
            and (
                t.blockers
                or t.status
                in (TaskStatus.BLOCKED, TaskStatus.CANCELLED, TaskStatus.COMPLETED)
            )
        ):
            return None
        return package
