"""Internal handoff operations. All reads and writes share TaskAdapter's two locks."""

import sqlite3
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path
from uuid import UUID

from zaevis.domain.command import CommandResult, Outcome
from zaevis.domain.core import Scope, new_id
from zaevis.domain.task_access import Permissions, TaskOperation
from zaevis.domain.work import (
    Checkpoint,
    Handoff,
    HandoffStatus,
    TaskState,
    lease_expiration,
)
from zaevis.infrastructure.work import (
    _checkpoint,  # pyright: ignore[reportPrivateUsage]
    _close,  # pyright: ignore[reportPrivateUsage]
    _insert_offer,  # pyright: ignore[reportPrivateUsage]
    _require_offer,  # pyright: ignore[reportPrivateUsage]
    _required_task,  # pyright: ignore[reportPrivateUsage]
    _validate_evidence,  # pyright: ignore[reportPrivateUsage]
    _write_checkpoint,  # pyright: ignore[reportPrivateUsage]
    _write_revision,  # pyright: ignore[reportPrivateUsage]
)
from zaevis.interfaces import agent_contract_v12 as draft
from zaevis.interfaces import agent_result_v12 as result
from zaevis.interfaces.agent_contract import MAX_INTEGER
from zaevis.interfaces.agent_identity import PeerLookup
from zaevis.interfaces.agent_secrets import IdentityDenied
from zaevis.ports.work import WorkAccess


def close(
    db: sqlite3.Connection, scope: Scope, request: draft.End, access: WorkAccess
) -> CommandResult:
    # The requested role has already been checked independently of expiry in _admit.
    offer = _require_offer(db, scope, request.offer_id)
    status = (
        HandoffStatus.EXPIRED
        if access.now >= offer.expires_at
        else HandoffStatus(request.outcome)
    )
    closed = _close(db, offer, status)
    if _require_offer(db, scope, offer.id) != closed:
        raise PermissionError
    return CommandResult(offer.id, Outcome(status.value), aggregate_id=request.task_id)


@dataclass(frozen=True)
class Handoffs:
    path: Path
    db: sqlite3.Connection
    scope: Scope
    access: WorkAccess
    peer: PeerLookup

    def _other(
        self, key: UUID, op: TaskOperation, *, by_actor: bool = True
    ) -> WorkAccess:
        actor, grants = self.peer(key, by_actor)
        grants.require(actor, self.scope, op, self.access.now)
        return WorkAccess(actor, grants.legacy, self.access.now)

    def _linked(self, offer: Handoff) -> Checkpoint:
        cp = _checkpoint(self.db, self.scope, offer.checkpoint_id)
        if (
            cp is None
            or cp.created_by != offer.source_id
            or cp.task.revision != offer.expected_revision
            or cp.task.owner_id != offer.source_id
            or cp.task.fence != offer.fence
        ):
            raise PermissionError
        _validate_evidence(
            self.path, self.db, self.scope, cp.task.details, self.access, cp.notes
        )
        if offer.accepted_checkpoint_id:
            successor = _checkpoint(self.db, self.scope, offer.accepted_checkpoint_id)
            if (
                successor is None
                or successor.created_by != offer.target_id
                or successor.task.revision != offer.expected_revision + 1
                or successor.task.owner_id != offer.target_id
                or successor.task.fence != offer.fence + 1
                or successor.task.details != cp.task.details
                or successor.notes != cp.notes
            ):
                raise PermissionError
        return cp

    def offer(self, request: draft.Offer) -> CommandResult:
        task = _required_task(self.db, self.scope)
        task.require_current(request.expected_revision)
        task.require_owner(
            self.access.principal.id, request.expected_fence, self.access.now
        )
        expires = lease_expiration(
            self.access.now, timedelta(seconds=request.offer_seconds)
        )
        if task.lease_until is None or expires > task.lease_until:
            raise PermissionError
        target = self._other(
            request.target_profile_id, TaskOperation.ACCEPT, by_actor=False
        )
        offer = Handoff(
            new_id(),
            self.scope,
            request.checkpoint_id,
            task.revision,
            self.access.principal.id,
            target.principal.id,
            task.fence,
            expires,
        )
        cp = self._linked(offer)
        if cp.task != task:
            raise PermissionError
        _validate_evidence(
            self.path, self.db, self.scope, task.details, target, cp.notes
        )
        _insert_offer(self.db, offer)
        if (
            _require_offer(self.db, self.scope, offer.id) != offer
            or _required_task(self.db, self.scope) != task
        ):
            raise PermissionError
        return CommandResult(
            offer.id, Outcome.OFFERED, result_ref=cp.id, aggregate_id=request.task_id
        )

    def accept(self, request: draft.Accept) -> CommandResult:
        offer = _require_offer(self.db, self.scope, request.offer_id)
        if (
            offer.status is not HandoffStatus.OFFERED
            or offer.target_id != self.access.principal.id
            or request.expected_revision != offer.expected_revision
        ):
            raise PermissionError
        source = self._other(offer.source_id, TaskOperation.OFFER)
        task = _required_task(self.db, self.scope)
        task.require_current(offer.expected_revision)
        cp = self._linked(offer)
        if cp.task != task:
            raise PermissionError
        _validate_evidence(
            self.path, self.db, self.scope, task.details, source, cp.notes
        )
        if self.access.now >= offer.expires_at:
            closed = _close(self.db, offer, HandoffStatus.EXPIRED)
            if (
                _require_offer(self.db, self.scope, offer.id) != closed
                or _required_task(self.db, self.scope) != task
            ):
                raise PermissionError
            return CommandResult(
                offer.id, Outcome.EXPIRED, aggregate_id=request.task_id
            )
        task.require_owner(offer.source_id, offer.fence, self.access.now)
        if max(task.revision, task.fence) >= MAX_INTEGER:
            raise PermissionError
        updated = replace(
            task,
            owner_id=offer.target_id,
            revision=task.revision + 1,
            fence=task.fence + 1,
            lease_until=lease_expiration(
                self.access.now, timedelta(seconds=request.lease_seconds)
            ),
        )
        _write_revision(self.db, updated)
        successor = _write_checkpoint(
            self.path, self.db, updated, cp.notes, self.access
        )
        closed = _close(self.db, offer, HandoffStatus.ACCEPTED, successor)
        if (
            _required_task(self.db, self.scope) != updated
            or _require_offer(self.db, self.scope, offer.id) != closed
            or successor.task != updated
            or successor.created_by != offer.target_id
            or successor.notes != cp.notes
            or _checkpoint(self.db, self.scope, successor.id) != successor
        ):
            raise PermissionError
        return CommandResult(
            offer.id,
            Outcome.ACCEPTED,
            task.revision,
            updated.revision,
            successor.id,
            request.task_id,
        )

    def _availability(self, offer: Handoff, current: TaskState) -> str:
        if offer.status is not HandoffStatus.OFFERED:
            return "closed"
        if self.access.now >= offer.expires_at:
            return "expired"
        try:
            current.require_current(offer.expected_revision)
            current.require_owner(offer.source_id, offer.fence, self.access.now)
            if max(current.fence, current.revision) >= MAX_INTEGER:
                return "stale"
            if offer.source_id == self.access.principal.id:
                self._other(offer.target_id, TaskOperation.ACCEPT)
            else:
                self._other(offer.source_id, TaskOperation.OFFER)
        except (IdentityDenied, ValueError, PermissionError):
            return "stale"
        return "available"

    def _project(
        self, offer: Handoff, current: TaskState, detail: bool
    ) -> result.Handoff:
        cp = self._linked(offer)
        data: dict[str, object] = {
            "offer_id": str(offer.id),
            "task_id": str(self.scope.task_id),
            "expected_revision": offer.expected_revision,
            "checkpoint_id": str(cp.id),
            "status": offer.status.value,
            "expires_at": offer.expires_at.isoformat(),
            "accepted_checkpoint_id": str(offer.accepted_checkpoint_id)
            if offer.accepted_checkpoint_id
            else None,
            "availability": self._availability(offer, current),
        }
        if not detail:
            return result.Handoff.model_validate(data)
        notes = cp.notes
        data["checkpoint"] = {
            "checkpoint_id": str(cp.id),
            "task_revision": cp.task.revision,
            "notes": {
                "summary": notes.summary,
                "completed": notes.completed,
                "remaining": notes.remaining,
                "decisions": tuple(
                    {"asset_id": str(d.asset_id), "revision": d.revision}
                    for d in notes.decisions
                ),
                "artifacts": tuple(map(str, notes.artifacts)),
                "tests": tuple(
                    {"name": t.name, "result": t.result.value} for t in notes.tests
                ),
            },
        }
        return result.Detail.model_validate(data)

    def read(
        self, request: draft.GetOffer | draft.ListOffers, grants: Permissions
    ) -> result.Handoff | result.Offers:
        actor = self.access.principal
        task = _required_task(self.db, self.scope)
        if isinstance(request, draft.GetOffer):
            offer = _require_offer(self.db, self.scope, request.offer_id)
            if actor.id not in (offer.target_id, offer.source_id):
                raise PermissionError
            op = (
                TaskOperation.OFFER
                if actor.id == offer.source_id
                else TaskOperation.ACCEPT
            )
            grants.require(actor, self.scope, op, self.access.now)
            return self._project(offer, task, True)
        grants.require(actor, self.scope, TaskOperation.ACCEPT, self.access.now)
        if request.after:
            cursor = _require_offer(self.db, self.scope, request.after)
            if cursor.target_id != actor.id:
                raise PermissionError
            self._project(cursor, task, False)
        rows = self.db.execute(
            """SELECT id FROM task_handoff WHERE task_id=? AND target_id=?
                                AND id>? ORDER BY id""",
            (str(request.task_id), str(actor.id), str(request.after or "")),
        )
        items: list[result.Handoff] = []
        next_id = None
        for (key,) in rows:
            try:
                offer = _require_offer(self.db, self.scope, UUID(key))
                item = self._project(offer, task, False)
            except (ValueError, PermissionError, OSError, LookupError, OverflowError):
                continue
            if len(items) == request.limit:
                next_id = str(items[-1].offer_id)
                break
            items.append(item)
        return result.Offers.model_validate({"items": tuple(items), "next": next_id})
