"""Explicit local USER-only management, separate from the agent grammar."""

import sqlite3
from contextlib import closing
from ipaddress import ip_address
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from starlette.responses import JSONResponse
from starlette.staticfiles import StaticFiles

from zaevis.domain.core import Action, Grant, Scope
from zaevis.domain.task_access import Permissions, TaskAction, TaskGrant
from zaevis.infrastructure.evidence import check_scope_parent
from zaevis.infrastructure.settings import require_runtime_database
from zaevis.interfaces.agent_access import AgentAccess
from zaevis.interfaces.agent_identity import GrantConflict
from zaevis.interfaces.agent_secrets import IdentityDenied, Secret, check


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["read", "propose"]
    project_id: UUID | None = None
    expires_at: AwareDatetime | None = None
    task_id: UUID | None = None


class TaskPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: TaskAction
    project_id: UUID
    task_id: UUID
    expires_at: AwareDatetime | None = None


class Management(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace_id: UUID
    operation: Literal["list", "register", "replace", "revoke", "rotate"]
    profile_id: UUID | None = None
    generation: int | None = Field(default=None, gt=0, strict=True)
    expected: tuple[Policy, ...] | None = Field(default=None, max_length=128)
    tasks: tuple[TaskPolicy, ...] | None = Field(None, max_length=128)
    expected_tasks: tuple[TaskPolicy, ...] | None = Field(None, max_length=128)
    grants: tuple[Policy, ...] | None = Field(default=None, max_length=128)


def install_management(app: FastAPI, api: AgentAccess) -> None:
    ids = api.identities
    if not ids.management_enabled:
        return
    app.mount(
        "/connections",
        StaticFiles(directory=Path(__file__).with_name("connections_ui"), html=True),
    )

    @app.post("/v2/connections", include_in_schema=False)
    def manage(body: Management, request: Request) -> JSONResponse:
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
            require_runtime_database(api.path)
            user = Secret(token)
            w = body.workspace_id
            if body.operation == "register":
                ids.connections(user, w)
                with closing(
                    sqlite3.connect(api.path.as_uri() + "?mode=ro", uri=True)
                ) as db:
                    check_scope_parent(db, Scope(w))
                ids.register(user, w)
            elif body.operation != "list":
                pid, gen = body.profile_id, body.generation
                if pid is None or gen is None:
                    raise IdentityDenied()
                if body.operation == "revoke":
                    ids.revoke(user, w, pid, gen)
                elif body.operation == "rotate":
                    ids.rotate(user, w, pid, gen)
                else:
                    profile = ids.inspect(user, w, pid)
                    if (
                        profile.generation != gen
                        or body.grants is None
                        or body.expected is None
                    ):
                        raise IdentityDenied()
                    grants = tuple(
                        Grant(
                            profile.actor.id,
                            Scope(w, g.project_id, g.task_id),
                            Action(g.action),
                            g.expires_at,
                        )
                        for g in body.grants
                    )
                    with closing(
                        sqlite3.connect(api.path.as_uri() + "?mode=ro", uri=True)
                    ) as db:
                        for grant in grants:
                            check_scope_parent(db, grant.scope)
                    expected = tuple(
                        Grant(
                            profile.actor.id,
                            Scope(w, g.project_id, g.task_id),
                            Action(g.action),
                            g.expires_at,
                        )
                        for g in body.expected
                    )
                    if body.tasks is None and body.expected_tasks is None:
                        ids.replace_grants(user, profile, grants, expected=expected)
                    else:

                        def policies(
                            rows: tuple[TaskPolicy, ...] | None,
                        ) -> tuple[TaskGrant, ...]:
                            if rows is None:
                                raise IdentityDenied()
                            return tuple(
                                TaskGrant(
                                    profile.actor.id,
                                    Scope(w, g.project_id, g.task_id),
                                    g.action,
                                    g.expires_at,
                                )
                                for g in rows
                            )

                        ids.replace_permissions(
                            user,
                            profile,
                            Permissions(grants, policies(body.tasks)),
                            expected=Permissions(
                                expected, policies(body.expected_tasks)
                            ),
                            path=api.path,
                        )
            return JSONResponse(
                {
                    "connections": [
                        {
                            "id": str(p.id),
                            "generation": p.generation,
                            "active": p.active,
                            **({"task_approved": approved} if snapshot.tasks else {}),
                            "grants": [
                                {
                                    "action": g.action.value,
                                    "project_id": str(g.scope.project_id)
                                    if g.scope.project_id
                                    else None,
                                    "task_id": str(g.scope.task_id)
                                    if g.scope.task_id
                                    else None,
                                    "expires_at": g.expires_at.isoformat()
                                    if g.expires_at
                                    else None,
                                }
                                for g in (*snapshot.legacy, *snapshot.tasks)
                            ],
                        }
                        for p, snapshot, approved in ids.managed_permissions(
                            user, w, api.path
                        )
                    ]
                }
            )
        except GrantConflict:
            return JSONResponse({"code": "GRANTS_CHANGED"}, 409)
        except (PermissionError, ValueError, IdentityDenied, sqlite3.Error):
            return JSONResponse({"code": "UNAVAILABLE"}, 403)
