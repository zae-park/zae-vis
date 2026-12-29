"""Pure validation of proposed snapshots. No scheduler or persistence."""

from datetime import timedelta
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from zaevis.domain.command import canonical_hash
from zaevis.ports.collector import (
    Approval,
    Code,
    Contract,
    Current,
    Digest,
    Envelope,
    Number,
    Plan,
    Principal,
    Revision,
    Selection,
    Stamp,
    Value,
    require,
    unavailable,
)

State = Literal[
    "preview-ready",
    "approved",
    "queued",
    "running",
    "succeeded",
    "partial",
    "failed-retryable",
    "blocked",
    "cancelled",
]
_EDGES: dict[State, set[State]] = {
    "preview-ready": {"approved", "cancelled", "blocked"},
    "approved": {"queued", "cancelled", "blocked"},
    "queued": {"running", "cancelled", "blocked"},
    "running": {
        "running",
        "succeeded",
        "partial",
        "failed-retryable",
        "blocked",
        "cancelled",
    },
    "failed-retryable": {"queued", "cancelled", "blocked"},
    "succeeded": set(),
    "partial": set(),
    "blocked": set(),
    "cancelled": set(),
}


class Receipt(Value):
    id: UUID
    effect: Digest
    operation: Literal["collect", "skip"]
    job: UUID
    command: Digest
    plan_hash: Digest


class Result(Value):
    identity: Digest
    status: Literal["pending", "committed", "replayed", "skipped", "failed"]
    receipt: Receipt | None = None
    error: Code | None = None
    skipped_by: UUID | None = None

    @model_validator(mode="after")
    def outcome(self) -> Self:
        require(
            (self.receipt is not None)
            == (self.status in ("committed", "replayed", "skipped"))
        )
        require((self.error is not None) == (self.status == "failed"))
        require((self.skipped_by is not None) == (self.status == "skipped"))
        return self


class Lease(Value):
    job: UUID
    plan_hash: Digest
    worker: UUID
    fence: Revision
    until: Stamp


class Observation(Value):
    identity: Digest
    outcome: Literal["found", "absent", "uncertain"]
    receipt: Receipt | None = None

    @model_validator(mode="after")
    def paired(self) -> Self:
        require((self.outcome == "found") == (self.receipt is not None))
        return self


class Recovery(Value):
    """Server-only lookup results bound to the exact pre-recovery snapshot."""

    snapshot: Digest
    lease: Lease
    observations: Annotated[tuple[Observation, ...], Field(max_length=64)]
    jitter_ms: Annotated[int, Field(ge=0, le=1000)] = 0


class Job(Contract):
    id: UUID
    plan: Plan
    state: State
    approval: Approval | None = None
    results: Annotated[tuple[Result, ...], Field(min_length=1, max_length=64)]
    fence: Number = 0
    lease: Lease | None = None
    retry_count: Annotated[int, Field(ge=0, le=5)] = 0
    backoff_ms: Annotated[int, Field(ge=0, le=60000)] = 0
    jitter_ms: Annotated[int, Field(ge=0, le=1000)] = 0
    retry_at: Stamp | None = None

    @property
    def cursor(self) -> int:
        for i, r in enumerate(self.results):
            if not r.receipt:
                return i
        return len(self.results)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.approval:
            require(
                self.state != "preview-ready"
                and self.approval.plan_hash == self.plan.fingerprint()
                and self.approval.reviewer == self.plan.reviewer
                and self.plan.stage.received_at
                <= self.approval.consent_at
                < self.approval.expires_at
                <= self.plan.stage.expires_at
            )
        else:
            require(
                self.state in ("preview-ready", "cancelled", "blocked")
                and not self.fence
            )
        require((self.state == "running") == (self.lease is not None))
        if self.lease:
            require(
                self.lease.fence == self.fence
                and self.lease.job == self.id
                and self.lease.plan_hash == self.plan.fingerprint()
                and self.approval is not None
                and self.approval.consent_at
                < self.lease.until
                <= self.approval.expires_at
            )
        if self.state == "queued":
            require(self.retry_count == self.fence)
        if self.state in ("running", "failed-retryable", "partial", "succeeded"):
            require(self.retry_count + 1 == self.fence)
        command = replay_key(self.plan, self.approval) if self.approval else None
        receipts: set[UUID] = set()
        for result, selection in zip(self.results, self.plan.selections, strict=True):
            require(result.identity == selection.identity)
            if result.receipt:
                proof = result.receipt
                require(proof.id not in receipts)
                receipts.add(proof.id)
                require(proof.effect == self.plan.item_key(selection))
                if self.approval is None:
                    raise ValueError("missing approval")
                if result.status == "replayed":
                    require(
                        selection.disposition == "duplicate"
                        and proof.operation == "collect"
                        and proof.job != self.id
                        and proof.command != command
                        and proof.plan_hash != self.approval.plan_hash
                    )
                else:
                    require(
                        proof.job == self.id
                        and proof.command == command
                        and proof.plan_hash == self.approval.plan_hash
                    )
                    if result.status == "skipped":
                        require(
                            selection.disposition == "excluded"
                            and proof.operation == "skip"
                            and result.skipped_by == self.plan.reviewer.actor
                        )
                    else:
                        require(
                            selection.disposition == "collect"
                            and proof.operation == "collect"
                        )
        counts = self.counts
        pending, failed = counts["pending"], counts["failed"]
        if self.state in ("preview-ready", "approved"):
            require(not self.fence and not self.retry_count)
        if not self.fence:
            require(pending == len(self.results))
        if self.state == "succeeded":
            require(not failed and not pending)
        if self.state == "partial":
            require(bool(receipts) and failed > 0 and not pending)
        if self.state == "failed-retryable":
            require(
                self.retry_count < 5
                and self.retry_at is not None
                and self.approval is not None
                and self.retry_at < self.approval.expires_at
                and self.backoff_ms == 1000 * 2**self.retry_count
                and any(r.error == "TEMPORARY" for r in self.results)
            )
        else:
            require(
                self.retry_at is None and not self.backoff_ms and not self.jitter_ms
            )
        if any(r.error == "UNCERTAIN" for r in self.results):
            require(self.state == "blocked")
        return self

    @property
    def counts(self) -> dict[str, int]:
        return {
            status: sum(r.status == status for r in self.results)
            for status in ("committed", "replayed", "skipped", "failed", "pending")
        }

    def reconcile(self, recovery: Recovery, current: Current) -> Self:
        """Propose a CAS replacement. Only a trusted server can certify absence."""
        if self.state != "running" or not self.lease or not self.approval:
            raise ValueError("no running lease")
        current.authorize(self.plan, self.approval)
        unavailable(
            recovery.snapshot == self.fingerprint()
            and recovery.lease == self.lease
            and current.now >= self.lease.until
        )
        rows = list(self.results)
        unresolved = (
            i
            for i, r in enumerate(rows)
            if not r.receipt and r.error in (None, "TEMPORARY")
        )
        for i, reading in zip(unresolved, recovery.observations, strict=True):
            selection = self.plan.selections[i]
            require(reading.identity == selection.identity)
            if reading.receipt:
                skip = selection.disposition == "excluded"
                rows[i] = Result(
                    identity=reading.identity,
                    receipt=reading.receipt,
                    status="skipped"
                    if skip
                    else "replayed"
                    if selection.disposition == "duplicate"
                    else "committed",
                    skipped_by=self.plan.reviewer.actor if skip else None,
                )
            else:
                rows[i] = Result(
                    identity=reading.identity,
                    status="failed",
                    error="TEMPORARY" if reading.outcome == "absent" else "UNCERTAIN",
                )
        fields = self.model_dump()
        fields.update(results=tuple(rows), lease=None, state="blocked")
        errors = {r.error for r in rows if r.error}
        if not errors:
            fields.update(state="succeeded")
        elif "UNCERTAIN" not in errors:
            if "TEMPORARY" in errors:
                delay = 1000 * 2**self.retry_count
                at = current.now + timedelta(milliseconds=delay + recovery.jitter_ms)
                if self.retry_count < 5 and at < self.approval.expires_at:
                    fields.update(
                        state="failed-retryable",
                        backoff_ms=delay,
                        jitter_ms=recovery.jitter_ms,
                        retry_at=at,
                    )
            elif any(r.receipt for r in rows):
                fields.update(state="partial")
        return type(self).model_validate(fields)

    def visible(self, viewer: Principal) -> tuple[Result, ...]:
        viewer.allow("read", self.plan.target)
        unavailable(viewer == self.plan.reviewer)
        return self.results

    def check_next(
        self,
        new: Self,
        current: Current,
        *,
        worker: Lease | None = None,
        confirmed: tuple[Receipt, ...] = (),
        canceller: Principal | None = None,
        envelope: Envelope | None = None,
    ) -> None:
        require(
            new.id == self.id
            and new.plan == self.plan
            and new.state in _EDGES[self.state]
        )
        now = current.now
        unavailable(current.operational)
        if self.lease and worker is not None:
            unavailable(worker == self.lease and now < self.lease.until)
        if new.state == "approved":
            if new.approval is None or envelope is None:
                raise ValueError("reviewed input required")
            new.approval.check_current(self.plan, envelope, current)
        if (
            new.approval
            and new.state != "cancelled"
            and not (new.state == "blocked" and self.results == new.results)
        ):
            current.authorize(self.plan, new.approval)
        if new.state == "cancelled":
            unavailable(
                canceller is not None
                and canceller == self.plan.reviewer == current.reviewer
                and "cancel" in canceller.rights
            )
        if new.state != "approved":
            require(self.approval == new.approval)
        retry = self.state == "failed-retryable" and new.state == "queued"
        require(new.retry_count == self.retry_count + int(retry))
        if retry:
            require(self.retry_at is not None and now >= self.retry_at)
        if new.retry_at:
            require(
                new.retry_at
                == now + timedelta(milliseconds=new.backoff_ms + new.jitter_ms)
            )
        claim = self.state == "queued" and new.state == "running"
        require(new.fence == self.fence + int(claim))
        if claim:
            unavailable(worker == new.lease)
        if new.lease:
            require(
                new.approval is not None
                and now < new.lease.until <= new.approval.expires_at
            )
            if not claim:
                require(new.lease == self.lease)
        if (
            self.lease
            and new.state != "cancelled"
            and not (new.state == "blocked" and self.results == new.results)
        ):
            unavailable(worker == self.lease and now < self.lease.until)
        if not self.lease or new.state == "cancelled":
            require(new.results == self.results)
        # Independent server lookup, never populated from the proposed snapshot.
        unavailable(
            confirmed
            == tuple(
                r.receipt
                for old, r in zip(self.results, new.results, strict=True)
                if r.receipt and not old.receipt
            )
        )
        for old, result in zip(self.results, new.results, strict=True):
            if old.receipt or old.error not in (None, "TEMPORARY"):
                require(result == old)


def replay_key(plan: Plan, approval: Approval) -> str:
    require(
        approval.plan_hash == plan.fingerprint() and approval.reviewer == plan.reviewer
    )
    return canonical_hash(
        (
            approval.reviewer.actor,
            plan.target.model_dump(mode="json"),
            "collector.apply.v1",
            approval.request_key,
        )
    )


def compare_item(
    old: Selection, new: Selection, previous: Plan, current: Plan
) -> Literal["new", "conflict", "replay"]:
    unavailable(previous.target == current.target)
    require(old in previous.selections and new in current.selections)
    if old.identity != new.identity:
        return "new"
    if previous.item_key(old) != current.item_key(new):
        return "conflict"
    return "replay"


def replay(
    previous: Job, plan: Plan, approval: Approval, current: Current
) -> Literal["lookup", "conflict"]:
    current.authorize(plan, approval)
    unavailable(previous.plan.target == plan.target)
    if previous.approval is None:
        raise PermissionError("UNAVAILABLE")
    unavailable(
        replay_key(previous.plan, previous.approval) == replay_key(plan, approval)
    )
    return "lookup" if previous.approval.plan_hash == approval.plan_hash else "conflict"
