"""Explicit, single-event-loop reference caller. Only the public 1.2 wire is used."""

import asyncio
import json
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from hashlib import sha256
from uuid import UUID

from zaevis.application.context import ContextPackage, History
from zaevis.domain.core import Scope
from zaevis.domain.work import ProjectStatus, TaskStatus
from zaevis.interfaces import agent_contract_v12 as req
from zaevis.interfaces import agent_result_v12 as res
from zaevis.interfaces.agent_cli import Settings
from zaevis.interfaces.agent_secrets import IdentityDenied
from zaevis.interfaces.context_client import Transport, local, mandatory
from zaevis.interfaces.context_recovery import Selection, SelectionStore, Window


class Phase(StrEnum):
    UNBOUND = "unbound"
    SELECTED = "selected"
    LOADING = "loading"
    REVIEW = "review"
    APPROVED = "approved"
    OWNED = "owned"
    BLOCKED = "blocked"
    PENDING = "pending"
    UNCERTAIN = "uncertain"
    COMMITTED_BUT_UNCONFIRMED = "committed_but_unconfirmed"
    READ_ONLY = "read_only"


class Stopped(Exception):
    """A safe reason for stopping. Never includes response or exception text."""


def require(condition: bool, code: str = "INVALID_RESPONSE") -> None:
    if not condition:
        raise Stopped(code)


def encode(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


@dataclass(frozen=True)
class Observation:
    package: ContextPackage
    capabilities: res.Capabilities
    lease: res.Lease | None
    offer: res.Detail | None
    deadline: float

    def fingerprint(self) -> bytes:
        # Keep only a comparison digest while a response is uncertain.
        return sha256(
            encode(
                [
                    self.package.model_dump(mode="json", exclude={"generated_at"}),
                    self.capabilities.model_dump(mode="json"),
                    self.lease.model_dump(mode="json") if self.lease else None,
                    self.offer.model_dump(mode="json") if self.offer else None,
                ]
            )
        ).digest()

    def matches(self, other: "Observation") -> bool:
        return (mandatory(self.package), self.capabilities, self.lease, self.offer) == (
            mandatory(other.package),
            other.capabilities,
            other.lease,
            other.offer,
        )


@dataclass(frozen=True)
class Intent:
    profile_id: UUID
    generation: int
    request: req.Mutation
    payload: bytes
    digest: str


class TaskClient:
    def __init__(
        self,
        transport: Transport = local,
        clock: Callable[[], float] = time.monotonic,
        *,
        store: SelectionStore | None = None,
        window: Window | None = None,
        budget: int = 8192,
    ):
        self._transport = transport
        self._clock = clock
        self._store = store
        self._window = window
        self._budget = budget
        self._seq = 0
        self._settings: Settings | None = None
        self._scope: Scope | None = None
        self._phase = Phase.UNBOUND
        self.error: str | None = None
        self._current: Observation | None = None
        self.receipt: res.TaskReceipt | None = None
        self._plan: Intent | None = None
        self._pending: Intent | None = None
        self._before: bytes | None = None
        self._sent = False
        self._retry = False
        self._checkpoint: tuple[UUID, int] | None = None
        self._used: set[bytes] = set()
        self._delivering: bytes | None = None
        self._checks: set[bytes] = set()
        self._looked_up: res.TaskReceipt | None = None

    @property
    def manual_check(self) -> bool:
        return bool(self._checks)

    def acknowledge(self, shown: res.TaskReceipt) -> None:
        """Confirm one exact receipt explicitly retrieved on this selection."""
        require(
            self._looked_up is not None and shown is self._looked_up, "LOOKUP_REQUIRED"
        )
        key = self._key(shown.command, shown.request_key)
        require(key in self._checks, "NO_MATCHING_WARNING")
        self._checks.remove(key)
        self._looked_up = None

    def _missed_delivery(self) -> None:
        if self._delivering is not None:
            self._checks.add(self._delivering)
            self._delivering = None

    @property
    def phase(self) -> Phase:
        return self._phase

    @property
    def current(self) -> Observation | None:
        return self._current

    def unbind(self) -> None:
        self._seq += 1
        if self._pending and self._sent:
            cmd = self._pending.request
            self._checks.add(self._key(cmd.operation, cmd.request_key))
        self._missed_delivery()
        self._looked_up = None
        self._scope = self._settings = self._current = None
        self._before = self.receipt = None
        self._plan = self._pending = self._checkpoint = None
        self._retry = self._sent = False

        self._phase = Phase.UNBOUND
        self.error = "CHECK_RECEIPT_MANUALLY" if self.manual_check else None
        if self._store:
            self._store.forget()

    def select(self, settings: Settings, scope: Scope) -> None:
        self.unbind()
        require(
            scope.task_id is not None and scope.project_id is not None, "TASK_REQUIRED"
        )
        self._settings, self._scope = settings, scope
        self._phase = Phase.SELECTED

    def remember(self) -> None:
        if (
            not self._store
            or not self._settings
            or not self._current
            or self._clock() >= self._current.deadline
            or self._phase not in (Phase.APPROVED, Phase.OWNED)
        ):
            raise Stopped("REVIEW_REQUIRED")
        self._store.save(
            Selection(
                profile_id=self._settings.profile_id,
                generation=self._settings.generation,
                scope=self._current.package.scope,
                task_revision=self._current.package.task_revision,
            )
        )

    async def resume(self, settings: Settings) -> None:
        if not self._store or self._settings:
            raise Stopped("FRESH_CLIENT_REQUIRED")
        try:
            saved = self._store.read()
        except (OSError, ValueError, IdentityDenied):
            raise Stopped("SELECT_MANUALLY") from None
        require(
            (settings.profile_id, settings.generation)
            == (saved.profile_id, saved.generation)
            and saved.scope.task_id is not None,
            "SELECT_MANUALLY",
        )
        self._settings, self._scope = settings, saved.scope
        shown = await self.step()
        if shown.package.task_revision != saved.task_revision:
            self.error = "TASK_CHANGED"

    def _check(self, seq: int) -> None:
        require(seq == self._seq, "SUPERSEDED")
        job = asyncio.current_task()
        if job and job.cancelling():
            raise asyncio.CancelledError

    def _clear(self, phase: Phase, code: str | None = None) -> None:
        self._current = self._plan = self._looked_up = None
        self._phase, self.error = phase, code

    @contextmanager
    def _run(self, *, writing: bool = False, recovery: bool = False) -> Generator[int]:
        require(self._settings is not None, "SELECT_TASK")
        require(
            self._phase != Phase.PENDING and (self._pending is None or recovery),
            "CHECK_PENDING",
        )
        self._seq += 1
        seq = self._seq
        self._clear(Phase.PENDING if writing or recovery else Phase.LOADING)
        try:
            yield seq
            self._check(seq)
        except (Exception, asyncio.CancelledError) as exc:
            code = str(exc) if isinstance(exc, Stopped) else "INTERRUPTED"
            if seq == self._seq:
                if self._pending and self._sent:
                    if writing:
                        self._retry = False
                    self._clear(Phase.UNCERTAIN, code)
                elif self._delivering is not None:
                    self._missed_delivery()
                    self._clear(Phase.COMMITTED_BUT_UNCONFIRMED, code)
                else:
                    self._clear(Phase.BLOCKED, code)
            if isinstance(exc, asyncio.CancelledError):
                raise
            raise Stopped(code) from None
        else:
            # No suspension remains between this point and returning the receipt.
            self._delivering = None

    def _request(self, op: str, **fields: object) -> req.Request:
        if not self._scope:
            raise Stopped("SELECT_TASK")
        s = self._scope
        require(
            not fields.keys()
            & {"version", "workspace_id", "project_id", "task_id", "operation"},
            "INVALID_REQUEST",
        )
        return req.parse_request(
            encode(
                dict(
                    version="1.2",
                    operation=op,
                    workspace_id=str(s.workspace_id),
                    project_id=str(s.project_id),
                    task_id=str(s.task_id),
                    **fields,
                )
            )
        )

    async def _exchange(self, seq: int, request: req.Request) -> object:
        settings = self._settings
        if settings is None:
            raise Stopped("SELECT_TASK")
        raw = encode(request.model_dump(mode="json", exclude_unset=True))
        req.parse_request(raw)
        writing = isinstance(request, req.Mutation)
        for attempt in range(2):
            self._check(seq)
            reply = await self._transport(settings, raw)
            self._check(seq)
            try:
                response = res.parse_result(encode(reply))
                res.check_pair(request, response)
            except (ValueError, TypeError, RecursionError):
                raise Stopped("INVALID_RESPONSE") from None
            if isinstance(response, res.Temporary):
                if not writing and not attempt:
                    continue
                raise Stopped(response.code)
            if isinstance(response, res.Failure):
                if (
                    writing
                    and response.code
                    in (
                        "UNAVAILABLE",
                        "UNAUTHENTICATED",
                        "IDEMPOTENCY_CONFLICT",
                        "UNSUPPORTED_VERSION",
                        "INVALID_REQUEST",
                    )
                    and (not self._retry or response.code == "IDEMPOTENCY_CONFLICT")
                ):
                    self._pending = self._before = None
                    self._sent = False
                raise Stopped(response.code)
            return response.result
        raise Stopped("TEMPORARY_FAILURE")

    async def _read[T](self, seq: int, model: type[T], op: str, **fields: object) -> T:
        request = self._request(op, **fields)
        require(not isinstance(request, req.Mutation))
        item = await self._exchange(seq, request)
        self._check(seq)
        if not isinstance(item, model):
            raise Stopped("INVALID_RESPONSE")
        return item

    async def _caps(self, seq: int, *operations: str) -> res.Capabilities:
        caps = await self._read(seq, res.Capabilities, "get_capabilities")
        require(set(operations) <= set(caps.server_operations), "UNSUPPORTED_VERSION")
        require(set(operations) <= set(caps.grant_eligible), "UNAVAILABLE")
        return caps

    async def _context(
        self, seq: int, revision: int, checkpoint: UUID | None = None
    ) -> ContextPackage:
        package = await self._read(
            seq,
            ContextPackage,
            "get_context",
            expected_task_revision=revision,
            budget_bytes=self._budget,
            checkpoint_id=str(checkpoint) if checkpoint else None,
        )
        require(all(isinstance(item, History) for item in package.optional_evidence))
        if self._window:
            count = self._window.count(package.model_dump_json())
            self._check(seq)
            require(
                type(count) is int and 0 < count <= self._window.remaining,
                "CONTEXT_BUDGET_EXCEEDED",
            )
        return package

    async def _observe(self, seq: int, offer_id: UUID | None = None) -> Observation:
        start = self._clock()
        caps = await self._caps(seq, "get_task", "get_context")
        task = await self._read(seq, res.Task, "get_task")
        package = await self._context(seq, task.revision)
        t = package.state.task
        if not t or not package.state.project:
            raise Stopped("INVALID_RESPONSE")
        require(
            t.model_dump(mode="json")
            == task.model_dump(mode="json", exclude={"task_id", "revision"}),
            "TASK_CHANGED",
        )
        lease = None
        offer = None
        deadline = start + 300
        if offer_id is not None:
            require("get_handoff" in caps.grant_eligible, "UNAVAILABLE")
            offer = await self._read(
                seq, res.Detail, "get_handoff", offer_id=str(offer_id)
            )
            if offer.availability == "available":
                remaining = (
                    datetime.fromisoformat(offer.expires_at) - package.generated_at
                ).total_seconds()
                require(remaining > 0, "OFFER_UNAVAILABLE")
                deadline = min(deadline, start + remaining)
        elif t.status == TaskStatus.IN_PROGRESS:
            require("get_own_lease" in caps.grant_eligible, "USER_RECOVERY_REQUIRED")
            lease = await self._read(seq, res.Lease, "get_own_lease")
            require(lease.revision == task.revision, "TASK_CHANGED")
            if lease.lease_active:
                remaining = (
                    datetime.fromisoformat(lease.lease_until) - package.generated_at
                ).total_seconds()
                require(remaining > 0, "LEASE_EXPIRED")
                deadline = min(deadline, start + remaining)
        self._check(seq)
        require(self._clock() < deadline, "REFRESH_REQUIRED")
        return Observation(package, caps, lease, offer, deadline)

    def _show(self, obs: Observation) -> None:
        self._current = obs
        self._phase = Phase.REVIEW
        if self._checkpoint and self._checkpoint[1] != obs.package.task_revision:
            self._checkpoint = None
            self.error = "CHECKPOINT_STALE"
        t, p = obs.package.state.task, obs.package.state.project
        if (
            not t
            or not p
            or t.blockers
            or p.status == ProjectStatus.ARCHIVED
            or t.status not in (TaskStatus.READY, TaskStatus.IN_PROGRESS)
        ):
            self._phase = Phase.READ_ONLY
        elif obs.offer and (
            obs.offer.availability != "available"
            or obs.offer.expected_revision != obs.package.task_revision
            or t.status != TaskStatus.IN_PROGRESS
        ):
            self._phase = Phase.READ_ONLY
            self.error = "OFFER_UNAVAILABLE"
        elif obs.lease and not obs.lease.lease_active:
            self.error = "REACQUIRE_REQUIRED"

    async def step(
        self, *, refresh: bool = False, offer_id: UUID | None = None
    ) -> Observation:
        old = self._current
        approved = self._phase in (Phase.OWNED, Phase.APPROVED)
        if (
            approved
            and old
            and not refresh
            and not offer_id
            and not old.offer
            and self._clock() < old.deadline
        ):
            return old
        with self._run() as seq:
            obs = await self._observe(seq, offer_id)
            self._show(obs)
            if approved and old and old.matches(obs) and self._phase == Phase.REVIEW:
                self.confirm(obs)
            return obs

    def confirm(self, shown: Observation) -> None:
        require(
            self._phase == Phase.REVIEW
            and self._current is shown
            and self._clock() < shown.deadline,
            "REVIEW_REQUIRED",
        )
        self._phase = (
            Phase.OWNED if shown.lease and shown.lease.lease_active else Phase.APPROVED
        )

    async def for_action(self) -> ContextPackage:
        obs = await self.step(refresh=True)
        require(self._phase == Phase.OWNED and self._current is obs, "REVIEW_REQUIRED")
        return obs.package

    async def inbox(self, *, after: UUID | None = None, limit: int = 25) -> res.Offers:
        with self._run() as seq:
            await self._caps(seq, "list_handoffs")
            items = await self._read(
                seq,
                res.Offers,
                "list_handoffs",
                limit=limit,
                **({"after": str(after)} if after else {}),
            )
            self._phase = Phase.READ_ONLY
            return items

    async def evidence(
        self,
        version: UUID,
        locator: str,
        *,
        observed_hash: str | None = None,
        content: bool = False,
    ) -> res.Evidence:
        with self._run() as seq:
            require(
                type(content) is bool and (not content or observed_hash is not None),
                "OBSERVATION_REQUIRED",
            )
            await self._caps(seq, "get_evidence")
            item = await self._read(
                seq,
                res.Evidence,
                "get_evidence",
                artifact_version_id=str(version),
                locator=locator,
                mode="content" if content else "metadata",
                **(
                    {"observed_hash": observed_hash}
                    if observed_hash is not None
                    else {}
                ),
            )
            self._phase = Phase.READ_ONLY
            return item

    async def history(self, checkpoint: UUID) -> ContextPackage:
        with self._run() as seq:
            await self._caps(seq, "get_task", "get_context")
            task = await self._read(seq, res.Task, "get_task")
            package = await self._context(seq, task.revision, checkpoint)
            self._phase = Phase.READ_ONLY
            return package

    def _key(self, command: str, key: str) -> bytes:
        if not self._settings or not self._scope:
            raise Stopped("SELECT_TASK")
        return sha256(
            encode(
                [
                    str(self._settings.profile_id),
                    str(self._scope.workspace_id),
                    str(self._scope.project_id),
                    str(self._scope.task_id),
                    command,
                    key,
                ]
            )
        ).digest()

    def prepare(self, operation: str, request_key: str, **fields: object) -> Intent:
        """Build exactly one reviewable mutation. No I/O and no implicit approval."""
        self._plan = None
        settings = self._settings
        if (
            not settings
            or self._pending
            or self._phase in (Phase.LOADING, Phase.PENDING)
        ):
            raise Stopped("NOT_READY")
        require(
            operation in req.COMMANDS
            and self._key(operation, request_key) not in self._used,
            "INVALID_COMMAND",
        )
        obs = self._current
        if operation != "end_handoff":
            if (
                not obs
                or self._phase not in (Phase.APPROVED, Phase.OWNED)
                or self._clock() >= obs.deadline
            ):
                raise Stopped("REVIEW_REQUIRED")
            require(operation in obs.capabilities.grant_eligible, "UNAVAILABLE")
            require("expected_revision" not in fields, "INVALID_REQUEST")
            fields["expected_revision"] = obs.package.task_revision
            if obs.offer:
                require(
                    operation == "accept_handoff"
                    and fields.get("offer_id") == str(obs.offer.offer_id),
                    "OFFER_REQUIRED",
                )
            elif not obs.lease:
                require(
                    operation == "claim_task" and "expected_fence" in fields,
                    "TRUSTED_FENCE_REQUIRED",
                )
            else:
                require(
                    operation not in ("claim_task", "accept_handoff")
                    and "expected_fence" not in fields,
                    "INVALID_REQUEST",
                )
                require(
                    (operation == "reacquire_task") != obs.lease.lease_active,
                    "LEASE_STATE",
                )
                fields["expected_fence"] = obs.lease.fence
        command = self._request(operation, request_key=request_key, **fields)
        if not isinstance(command, req.Mutation):
            raise Stopped("INVALID_COMMAND")
        if isinstance(command, req.Offer):
            require(
                self._checkpoint == (command.checkpoint_id, command.expected_revision),
                "NEW_CHECKPOINT_REQUIRED",
            )
        if isinstance(command, (req.Update, req.Finish)):
            if not obs or not obs.package.state.task:
                raise Stopped("REVIEW_REQUIRED")
            criteria = obs.package.state.task.criteria
            if isinstance(command, req.Update):
                require(
                    [i.criterion_id for i in command.criterion_results]
                    == [i.id for i in criteria],
                    "CRITERIA_CHANGED",
                )
            else:
                require(
                    bool(criteria)
                    and all(
                        i.result.value == "passed" and i.evidence for i in criteria
                    ),
                    "EVIDENCE_REQUIRED",
                )
        payload = encode(command.model_dump(mode="json", exclude_unset=True))
        self._plan = Intent(
            settings.profile_id,
            settings.generation,
            command,
            payload,
            req.request_hash(command),
        )
        return self._plan

    async def commit(self, shown: Intent) -> res.TaskReceipt:
        """Explicit approval of the exact displayed intent, including key and payload."""
        require(self._plan is not None and self._plan is shown, "STALE_INTENT")
        retry = self._pending is shown and self._retry
        old = (
            self._before
            if retry
            else self._current.fingerprint()
            if self._current
            else None
        )
        cmd = shown.request
        with self._run(writing=True, recovery=retry) as seq:
            if isinstance(cmd, req.End):
                await self._caps(seq, cmd.operation)
            else:
                if old is None:
                    raise Stopped("REVIEW_REQUIRED")
                fresh = await self._observe(
                    seq, cmd.offer_id if isinstance(cmd, req.Accept) else None
                )
                require(old == fresh.fingerprint(), "REVIEW_REQUIRED")
            self._check(seq)
            require(
                req.request_hash(cmd) == shown.digest
                and encode(cmd.model_dump(mode="json", exclude_unset=True))
                == shown.payload,
                "STALE_INTENT",
            )
            self._used.add(self._key(cmd.operation, cmd.request_key))
            self._before = None if isinstance(cmd, req.End) else old
            self._pending = shown
            self._sent = True
            self.receipt = None
            result = await self._exchange(seq, cmd)
            self._check(seq)
            if not isinstance(result, res.TaskReceipt):
                raise Stopped("INVALID_RESPONSE")
            return await self._settle(seq, result)

    async def _settle(self, seq: int, receipt: res.TaskReceipt) -> res.TaskReceipt:
        self._check(seq)
        intent = self._pending
        self._delivering = self._key(receipt.command, receipt.request_key)
        self._pending = self._before = None
        self._sent = self._retry = False
        self.receipt = receipt
        self._clear(Phase.PENDING)
        if receipt.outcome in ("expired", "rejected", "revoked"):
            self._phase = Phase.READ_ONLY
            self.error = receipt.outcome.upper()
            return receipt
        cmd = intent.request if intent else None
        obs = await self._observe(seq)
        require(
            obs.package.task_revision
            == (
                receipt.after_revision
                if not isinstance(cmd, req.Offer)
                else cmd.expected_revision
            ),
            "TASK_CHANGED",
        )
        task = obs.package.state.task
        if isinstance(cmd, req.Finish):
            require(
                task is not None
                and task.status == TaskStatus.COMPLETED
                and not task.blockers
                and bool(task.criteria)
                and all(
                    c.result.value == "passed" and c.evidence for c in task.criteria
                )
            )
        elif isinstance(cmd, req.Update) and cmd.status == "blocked":
            require(task is not None and task.status == TaskStatus.BLOCKED)
        else:
            lease = obs.lease
            if not lease or not lease.lease_active:
                raise Stopped("LEASE_REQUIRED")
            if isinstance(cmd, (req.Claim, req.Fenced)):
                increment = int(cmd.operation in ("claim_task", "reacquire_task"))
                require(lease.fence == cmd.expected_fence + increment, "FENCE_CHANGED")
            if isinstance(cmd, req.Accept):
                require(lease.fence >= 2 and receipt.result_ref is not None)
                detail = await self._read(
                    seq, res.Handoff, "get_handoff", offer_id=str(cmd.offer_id)
                )
                require(
                    detail.status == "accepted"
                    and detail.expected_revision == cmd.expected_revision
                    and detail.accepted_checkpoint_id == receipt.result_ref
                )
                require(
                    await self._read(seq, res.Lease, "get_own_lease") == lease,
                    "FENCE_CHANGED",
                )
        self._check(seq)
        require(self._clock() < obs.deadline, "REFRESH_REQUIRED")
        self._show(obs)
        if isinstance(cmd, req.Checkpoint):
            self._checkpoint = (receipt.target_id, cmd.expected_revision)
        return receipt

    async def recover(self) -> res.TaskReceipt:
        """Resolve an ambiguous send before any explicit same-payload retry."""
        pending = self._pending
        if not pending:
            raise Stopped("NO_PENDING")
        with self._run(recovery=True) as seq:
            cmd = pending.request
            self._retry = False
            try:
                receipt = await self._read(
                    seq,
                    res.TaskReceipt,
                    "get_receipt",
                    command=cmd.operation,
                    request_key=cmd.request_key,
                )
            except Stopped as exc:
                if seq == self._seq and str(exc) == "UNAVAILABLE":
                    self._retry = True
                raise
            res.check_pair(
                cmd,
                res.Committed(version="1.2", operation=cmd.operation, result=receipt),
            )
            return await self._settle(seq, receipt)

    def prepare_retry(self) -> Intent:
        if not self._pending or not self._retry or self._phase != Phase.UNCERTAIN:
            raise Stopped("CHECK_RECEIPT_FIRST")
        self._pending = replace(self._pending)
        self._plan = self._pending
        return self._plan

    async def lookup(self, command: str, key: str) -> res.TaskReceipt:
        """Manual historical lookup only. Missing payloads cannot be retried here."""
        with self._run() as seq:
            self.receipt = None
            self._used.add(self._key(command, key))
            receipt = await self._read(
                seq, res.TaskReceipt, "get_receipt", command=command, request_key=key
            )
            self.receipt = self._looked_up = receipt
            self._phase = Phase.READ_ONLY
            return receipt
