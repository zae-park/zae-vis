"""Local USER projection. Never issue an agent credential or command."""

import sqlite3
from contextlib import ExitStack
from ipaddress import ip_address
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import JSONResponse

from zaevis.domain.core import Action, Scope, authorize
from zaevis.domain.task_access import TaskOperation
from zaevis.domain.work import Checkpoint, TaskState
from zaevis.infrastructure.current_evidence import Selection, observe_version
from zaevis.infrastructure.evidence import SQLiteEvidenceRepository, check_scope_parent
from zaevis.infrastructure.settings import require_runtime_database
from zaevis.infrastructure.sqlite import transaction
from zaevis.infrastructure.work import (
    SQLiteWorkRepository,
    _validate_evidence,  # pyright: ignore[reportPrivateUsage]
)
from zaevis.interfaces.agent_access import AgentAccess
from zaevis.interfaces.agent_secrets import IdentityDenied, Secret, check
from zaevis.interfaces.handoff_v12 import Handoffs
from zaevis.ports.work import WorkAccess


class Page(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace_id: UUID
    project_id: UUID
    task_id: UUID | None = None
    view: Literal["tasks", "revisions", "checkpoints", "handoffs"]
    after: str | None = Field(None, max_length=36)
    limit: int = Field(10, ge=1, le=25, strict=True)


_QUERIES = {
    "tasks": "SELECT id FROM work_task WHERE workspace_id=? AND project_id=? ORDER BY id",
    "revisions": "SELECT revision FROM task_revision WHERE task_id=? ORDER BY revision DESC",
    "checkpoints": "SELECT id FROM task_checkpoint WHERE task_id=? ORDER BY task_revision DESC,id",
    "handoffs": "SELECT id FROM task_handoff WHERE task_id=? ORDER BY expected_revision DESC,id",
}


def _page(api: AgentAccess, body: Page, user: Secret) -> JSONResponse:
    require_runtime_database(api.path)
    w, p, t = body.workspace_id, body.project_id, body.task_id
    scope = Scope(w, p, t)
    check(t is not None or body.view == "tasks")
    with ExitStack() as pins, transaction(api.path) as db:
        actor, grants, peer = pins.enter_context(
            api.identities.operations_access(api.path, w, user)
        )
        now = api.clock()
        access = WorkAccess(actor, grants, now)
        work = SQLiteWorkRepository(api.path, connection=db)
        files = SQLiteEvidenceRepository(api.path, connection=db)

        def require(s: Scope) -> None:
            authorize(actor, grants, Action.READ, s, now)
            check_scope_parent(db, s)

        require(Scope(w))
        require(Scope(w, p))

        def verified(
            task: TaskState | None, cp: Checkpoint | None = None
        ) -> dict[str, object]:
            if task is None:
                raise PermissionError
            notes = cp.notes if cp else None
            _validate_evidence(api.path, db, task.scope, task.details, access, notes)
            versions = {v for c in task.details.criteria for v in c.evidence}
            if notes:
                versions.update(notes.artifacts)
            evidence: list[dict[str, object]] = []
            for v in sorted(versions):
                version, obs = observe_version(
                    files,
                    api.path.parent,
                    task.scope,
                    v,
                    access,
                    Selection("whole", None, False),
                )
                evidence.append(
                    {
                        "id": v,
                        "artifact": version.artifact_id,
                        "sha256": obs.digest,
                        "bytes": obs.length,
                        "media_type": version.media_type,
                        "locator": "whole",
                        "provenance": version.provenance,
                    }
                )
            return {
                "task": task,
                "evidence": evidence,
                "notes": notes,
                "created_by": cp.created_by if cp else None,
            }

        def checkpoint(key: UUID) -> dict[str, object]:
            cp = work.get_checkpoint(scope, key)
            if cp is None:
                raise PermissionError
            return dict(id=key, **verified(cp.task, cp))

        def current(s: Scope) -> TaskState:
            require(s)
            task = work.get_task(s)
            if task is None:
                raise PermissionError
            return task

        selected = current(scope) if t else None
        snapshot = verified(selected) if selected else None

        def item(key: str) -> dict[str, object]:
            if body.view == "tasks":
                return verified(current(Scope(w, p, UUID(key))))
            if body.view == "revisions":
                return verified(work.get_task(scope, int(key)))
            if body.view == "checkpoints":
                return checkpoint(UUID(key))
            offer = work.get_handoff(scope, UUID(key))
            if not offer or not selected:
                raise PermissionError
            links = Handoffs(api.path, db, scope, access, peer)
            links._linked(offer)  # pyright: ignore[reportPrivateUsage]
            state = links._availability(offer, selected)  # pyright: ignore[reportPrivateUsage]
            if state == "available":
                try:
                    links._other(offer.target_id, TaskOperation.ACCEPT)  # pyright: ignore[reportPrivateUsage]
                except (IdentityDenied, PermissionError, ValueError):
                    state = "stale"
            successor = offer.accepted_checkpoint_id
            return {
                "offer": offer,
                "availability": state,
                "source": checkpoint(offer.checkpoint_id),
                "successor": checkpoint(successor) if successor else None,
            }

        items: list[dict[str, object]] = []
        cursor = body.after
        last = more = None
        args = (str(w), str(p)) if body.view == "tasks" else (str(t),)
        if body.view == "tasks" and t:
            check(cursor is None)
        else:
            for row in db.execute(_QUERIES[body.view], args):
                key = str(row[0])
                if cursor and cursor != key:
                    continue
                try:
                    value = item(key)
                except (ValueError, PermissionError, OSError):
                    continue
                if cursor is not None:
                    check(cursor == key)
                    cursor = None
                    continue
                if len(items) == body.limit:
                    more = last
                    break
                last = key
                items.append(value)
            check(cursor is None)
        response = JSONResponse(
            jsonable_encoder(
                {
                    "query": body,
                    "observed": now,
                    "current": snapshot,
                    "items": items,
                    "after": more,
                }
            )
        )
        if len(response.body) > 1048576:
            return JSONResponse({"code": "TOO_LARGE"}, 413)
        return response


def install_operations(app: FastAPI, api: AgentAccess) -> None:
    @app.post("/v2/task-operations", include_in_schema=False)
    def operations(body: Page, request: Request) -> JSONResponse:
        try:
            check(
                request.client is not None
                and ip_address(request.client.host).is_loopback
            )
            check(
                not request.url.query
                and request.headers.getlist("origin")
                in ([], [str(request.base_url).rstrip("/")])
            )
            (header,) = request.headers.getlist("authorization")
            scheme, token = header.split(" ")
            check(scheme.lower() == "bearer")
            return _page(api, body, Secret(token))
        except (ValueError, PermissionError, IdentityDenied, sqlite3.Error, OSError):
            return JSONResponse({"code": "UNAVAILABLE"}, 403)
