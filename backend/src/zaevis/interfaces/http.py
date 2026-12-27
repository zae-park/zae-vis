"""Loopback-only, versioned HTTP composition over trusted command services."""

import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta
from ipaddress import ip_address
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jsonschema import ValidationError
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import Response
from starlette.staticfiles import StaticFiles

from zaevis.application.commands import CommandService
from zaevis.domain.command import Operation
from zaevis.domain.core import Action, Actor, Scope, authorize, new_id
from zaevis.domain.evidence import (
    ArtifactVersion,
    Event,
    SourceRef,
    SourceStatus,
    SourceTarget,
)
from zaevis.domain.knowledge import EpistemicState, ReviewChoice
from zaevis.domain.registry import Registry
from zaevis.domain.work import DecisionRef
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.llm_preview import OfflineFixture
from zaevis.interfaces.agent_access import AgentAccess
from zaevis.interfaces.agent_http import install as install_agent
from zaevis.interfaces.connections import install_management
from zaevis.interfaces.http_errors import ApiFailure, error_response, unavailable
from zaevis.interfaces.http_models import (
    AcceptBody,
    CheckpointBody,
    CloseBody,
    CreateTaskBody,
    ErrorResponse,
    EventBody,
    OfferBody,
    ProposalBody,
    ReceiptResponse,
    ReviewBody,
    SourceDispositionBody,
    TaskChangeBody,
)
from zaevis.interfaces.local_auth import PrincipalDirectory
from zaevis.interfaces.review import register
from zaevis.interfaces.task_operations import install_operations
from zaevis.ports.command import CommandSession
from zaevis.ports.extraction import ExtractionSourceError

_BEARER = HTTPBearer(auto_error=False)
type _Response = dict[str, object]
type _Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]
type _Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(_BEARER)]


def _required[T](resource: T | None) -> T:
    if resource is None:
        raise unavailable()
    return resource


def _read_permission(session: CommandSession, scope: Scope) -> None:
    access = session.access
    try:
        authorize(access.principal, access.grants, Action.READ, scope, access.now)
    except PermissionError:
        raise unavailable() from None


def _check_sources(session: CommandSession, scope: Scope, sources: tuple[SourceRef, ...]) -> None:
    for source in sources:
        try:
            owner = session.evidence.validate_source(source, scope)
        except (PermissionError, ValueError):
            raise unavailable() from None
        _read_permission(session, owner)


def _version(session: CommandSession, scope: Scope, version_id: UUID) -> ArtifactVersion:
    version = _required(session.evidence.get_version(version_id, scope))
    owner = _required(session.evidence.get_artifact(version.artifact_id, scope))
    _read_permission(session, owner.scope)
    return version


def _check_decisions(session: CommandSession, scope: Scope, refs: tuple[DecisionRef, ...]) -> None:
    for ref in refs:
        asset = _required(session.knowledge.get_asset(ref.asset_id, scope))
        _read_permission(session, asset.scope)


def _loopback(request: Request) -> bool:
    if request.client is None:
        return False
    try:
        return ip_address(request.client.host).is_loopback
    except ValueError:
        return False


def create_app(
    executor: SQLiteCommandExecutor | None = None,
    identities: PrincipalDirectory | None = None,
    registry: Registry | None = None,
    *, offline_fixture: OfflineFixture | None = None,
    agent_access: AgentAccess | None = None,
) -> FastAPI:
    app = FastAPI(title="zae-vis v2", version="0.2.0", responses={
        status: {"model": ErrorResponse} for status in (401, 403, 404, 409, 422, 503)
    })
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
    for error in (ExtractionSourceError, ApiFailure, HTTPException, RequestValidationError, PermissionError, ValueError,
                  sqlite3.DatabaseError, ValidationError, Exception):
        app.add_exception_handler(error, error_response)
    @app.middleware("http")
    async def mask_unexpected_errors(request: Request, call_next: RequestResponseEndpoint) -> Response:
        try:
            response = await call_next(request)
        except Exception:  # noqa: BLE001 - never log private exception details.
            response = await error_response(request, ApiFailure(500, "INTERNAL_FAILURE"))
        if request.url.path.startswith("/v2/"):
            response.headers["Cache-Control"] = "no-store"
        if request.url.path.startswith(("/tasks/", "/connections/", "/architecture/", "/review/", "/evolution/")):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
            )
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    if agent_access is not None:
        install_agent(app, agent_access)
        install_management(app, agent_access)
        install_operations(app, agent_access)
    app.mount("/tasks", StaticFiles(directory=Path(__file__).with_name("tasks_ui"), html=True))

    commands = CommandService(executor) if executor is not None else None

    def principal(request: Request, credentials: _Credentials) -> Actor:
        if not _loopback(request):
            raise ApiFailure(403, "PERMISSION_DENIED")
        actor = identities.authenticate(credentials.credentials) if identities and credentials else None
        if actor is None:
            raise ApiFailure(401, "UNAUTHENTICATED")
        return actor

    def writer() -> CommandService:
        if commands is None:
            raise ApiFailure(503, "NOT_READY")
        return commands

    def read[T](actor: Actor, scope: Scope, query: Callable[[CommandSession], T]) -> T:
        if executor is None:
            raise ApiFailure(503, "NOT_READY")
        return executor.read(actor, scope, query)

    @app.get("/health")
    @app.get("/v2/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "zaevis-v2", "phase": "1"}

    @app.get("/v2/readiness")
    def readiness() -> dict[str, str]:
        if executor is None or identities is None or registry is None:
            raise ApiFailure(503, "NOT_READY")
        try:
            executor.check_ready()
            identities.check_ready()
        except (OSError, ValueError, sqlite3.DatabaseError):
            raise ApiFailure(503, "NOT_READY") from None
        return {"status": "ready"}

    @app.get("/v2/capabilities")
    def capabilities() -> _Response:
        return {"api_version": "v2", "http": ["taxonomy", "workspace", "project", "event",
                "artifact-read", "knowledge", "task", "checkpoint", "handoff", "receipt"],
                "configured": executor is not None and identities is not None,
                "manual_package": "local-operator", "transport": "loopback"}

    @app.get("/v2/taxonomy")
    def taxonomy(_actor: Annotated[Actor, Depends(principal)]) -> _Response:
        if registry is None:
            raise ApiFailure(503, "NOT_READY")
        return {"revision": registry.revision, "views": registry.views, "types": registry.definitions,
                "lifecycle_policies": registry.policies, "relationships": registry.relationships}

    @app.get("/v2/workspaces")
    def workspaces(actor: Annotated[Actor, Depends(principal)]) -> _Response:
        try:
            item = read(actor, Scope(actor.workspace_id), lambda s: s.workspace.get(actor.workspace_id))
        except (PermissionError, ValueError):
            item = None
        return {"items": [item] if item is not None else [], "next": None}

    @app.get("/v2/workspaces/{workspace_id}/projects")
    def projects(
        workspace_id: UUID, actor: Annotated[Actor, Depends(principal)],
        after: UUID | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> _Response:
        items = read(actor, Scope(workspace_id), lambda s: s.work.list_projects(workspace_id, after, limit + 1))
        return {"items": items[:limit], "next": items[limit - 1].scope.project_id if len(items) > limit else None}

    router = APIRouter(prefix="/v2/workspaces/{workspace_id}")
    task_router = APIRouter(prefix="/projects/{project_id}/tasks")

    @router.get("")
    def workspace(workspace_id: UUID, actor: Annotated[Actor, Depends(principal)]) -> _Response:
        item = read(actor, Scope(workspace_id), lambda s: s.workspace.get(workspace_id))
        return {"workspace": _required(item)}

    @router.get("/projects/{project_id}")
    def project(workspace_id: UUID, project_id: UUID, actor: Annotated[Actor, Depends(principal)]) -> _Response:
        scope = Scope(workspace_id, project_id)

        def query(session: CommandSession) -> _Response:
            item = _required(session.work.get_project(scope))
            _check_decisions(session, scope, item.decisions)
            return {"project": item}

        return read(actor, scope, query)

    @router.post("/events")
    def submit_event(
        workspace_id: UUID, body: EventBody, key: _Key, actor: Annotated[Actor, Depends(principal)],
        project_id: UUID | None = None,
    ) -> ReceiptResponse:
        scope = Scope(workspace_id, project_id)
        event = Event(new_id(), scope, body.source_instance, body.external_id, body.event_kind,
                      body.occurred_at, body.occurred_at, body.payload_ref, body.payload_hash, body.redaction)
        return ReceiptResponse.from_domain(writer().ingest_event(actor, key, event))

    @router.get("/events/{event_id}")
    def event(
        workspace_id: UUID, event_id: UUID, actor: Annotated[Actor, Depends(principal)],
        project_id: UUID | None = None, task_id: UUID | None = None,
    ) -> _Response:
        scope = Scope(workspace_id, project_id, task_id)

        def query(session: CommandSession) -> _Response:
            item = _required(session.evidence.get_event(event_id, scope))
            _read_permission(session, item.scope)
            return {"id": item.id, "scope": item.scope, "event_kind": item.event_kind,
                    "occurred_at": item.occurred_at, "recorded_at": item.recorded_at, "payload_hash": item.payload_hash}

        return read(actor, scope, query)

    @router.get("/artifacts/{artifact_id}")
    def artifact(
        workspace_id: UUID, artifact_id: UUID, actor: Annotated[Actor, Depends(principal)],
        project_id: UUID | None = None, task_id: UUID | None = None,
    ) -> _Response:
        scope = Scope(workspace_id, project_id, task_id)

        def query(session: CommandSession) -> _Response:
            item = _required(session.evidence.get_artifact(artifact_id, scope))
            _read_permission(session, item.scope)
            return {"artifact": item}

        return read(actor, scope, query)

    @router.get("/artifact-versions/{version_id}")
    def artifact_version(
        workspace_id: UUID, version_id: UUID, actor: Annotated[Actor, Depends(principal)],
        project_id: UUID | None = None, task_id: UUID | None = None,
    ) -> _Response:
        scope = Scope(workspace_id, project_id, task_id)

        def query(session: CommandSession) -> _Response:
            item = _version(session, scope, version_id)
            _check_sources(session, scope, item.provenance)
            return {"id": item.id, "artifact_id": item.artifact_id, "digest": item.digest,
                    "media_type": item.media_type, "provenance": item.provenance}

        return read(actor, scope, query)

    @router.get("/knowledge")
    def knowledge_page(
        workspace_id: UUID, actor: Annotated[Actor, Depends(principal)],
        project_id: UUID | None = None, after: UUID | None = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> _Response:
        scope = Scope(workspace_id, project_id)
        items = read(actor, scope, lambda s: s.knowledge.list_assets(scope, after, limit + 1))
        return {"items": items[:limit], "next": items[limit - 1].id if len(items) > limit else None}

    @router.get("/knowledge/{asset_id}")
    def knowledge(
        workspace_id: UUID, asset_id: UUID, actor: Annotated[Actor, Depends(principal)],
        project_id: UUID | None = None, task_id: UUID | None = None,
        revision: Annotated[int | None, Query(ge=1)] = None, valid_at: datetime | None = None,
    ) -> _Response:
        scope = Scope(workspace_id, project_id, task_id)

        def query(session: CommandSession) -> _Response:
            asset = _required(session.knowledge.get_asset(asset_id, scope))
            _read_permission(session, asset.scope)
            if revision is not None and valid_at is not None:
                raise ApiFailure(422, "INVALID_REQUEST")
            if revision is None:
                result = session.knowledge.get_current(asset_id, scope, valid_at or session.access.now)
            else:
                result = session.knowledge.get_revision(asset_id, revision, scope)
            item = _required(result)
            _check_sources(session, scope, item.candidate.sources)
            statuses = tuple(session.evidence.current_status(SourceTarget.from_ref(source), scope)
                             for source in item.candidate.sources)
            active = statuses.count(SourceStatus.ACTIVE)
            availability = "partial" if 0 < active < len(statuses) else "all_active" if active else "none_active"
            current_state = item.epistemic_state
            if current_state == EpistemicState.VERIFIED and availability != "all_active":
                current_state = item.candidate.epistemic_state
            return {
                "asset": asset, "revision": item,
                "epistemic_state": current_state if revision is None else item.epistemic_state,
                "recorded_epistemic_state": item.epistemic_state,
                "current_epistemic_state": current_state,
                "current_evidence": {"availability": availability, "source_statuses": statuses},
            }

        return read(actor, scope, query)

    @router.post("/source-decisions")
    def change_source(
        workspace_id: UUID, body: SourceDispositionBody, key: _Key,
        actor: Annotated[Actor, Depends(principal)], project_id: UUID | None = None,
    ) -> ReceiptResponse:
        return ReceiptResponse.from_domain(writer().change_source(
            actor, key, Scope(workspace_id, project_id), body.value(),
        ))

    @router.get("/source-decisions")
    def source_decision(
        workspace_id: UUID, actor: Annotated[Actor, Depends(principal)],
        project_id: UUID | None = None, event_id: UUID | None = None, artifact_version_id: UUID | None = None,
    ) -> _Response:
        scope = Scope(workspace_id, project_id)
        target = SourceTarget(event_id, artifact_version_id)

        def query(session: CommandSession) -> _Response:
            owner = session.evidence.validate_source(target, scope)
            _read_permission(session, owner)
            return {"status": session.evidence.current_status(target, scope),
                    "decision": session.evidence.source_decision(target, scope)}

        return read(actor, scope, query)

    @router.post("/proposals")
    def proposal(
        workspace_id: UUID, body: ProposalBody, key: _Key, actor: Annotated[Actor, Depends(principal)],
        project_id: UUID | None = None,
    ) -> ReceiptResponse:
        return ReceiptResponse.from_domain(writer().submit_knowledge(actor, key, body.value(Scope(workspace_id, project_id))))

    @router.post("/proposals/{proposal_id}/review")
    def review(
        workspace_id: UUID, proposal_id: UUID, body: ReviewBody, key: _Key,
        actor: Annotated[Actor, Depends(principal)], project_id: UUID | None = None,
    ) -> ReceiptResponse:
        return ReceiptResponse.from_domain(writer().review_knowledge(
            actor, key, Scope(workspace_id, project_id), proposal_id, body.choice,
            evidence_support_confirmed=body.evidence_support_confirmed, explanation=body.explanation,
        ))

    @router.post("/proposals/{proposal_id}/withdraw")
    def withdraw(
        workspace_id: UUID, proposal_id: UUID, key: _Key,
        actor: Annotated[Actor, Depends(principal)], project_id: UUID | None = None,
    ) -> ReceiptResponse:
        return ReceiptResponse.from_domain(writer().review_knowledge(
            actor, key, Scope(workspace_id, project_id), proposal_id, ReviewChoice.WITHDRAW,
        ))

    @task_router.post("")
    def create_task(
        workspace_id: UUID, project_id: UUID, body: CreateTaskBody, key: _Key,
        actor: Annotated[Actor, Depends(principal)],
    ) -> ReceiptResponse:
        scope = Scope(workspace_id, project_id, body.task_id)
        return ReceiptResponse.from_domain(writer().create_task(actor, key, scope, body.details.value()))

    @task_router.get("/{task_id}")
    def task(
        workspace_id: UUID, project_id: UUID, task_id: UUID, actor: Annotated[Actor, Depends(principal)],
        revision: Annotated[int | None, Query(ge=1)] = None,
    ) -> _Response:
        scope = Scope(workspace_id, project_id, task_id)

        def query(session: CommandSession) -> _Response:
            item = _required(session.work.get_task(scope, revision))
            for criterion in item.details.criteria:
                for artifact_id in criterion.evidence:
                    _version(session, scope, artifact_id)
            return {"task": item}

        return read(actor, scope, query)

    @task_router.post("/{task_id}/commands")
    def change_task(
        workspace_id: UUID, project_id: UUID, task_id: UUID, body: TaskChangeBody,
        key: _Key, actor: Annotated[Actor, Depends(principal)],
    ) -> ReceiptResponse:
        return ReceiptResponse.from_domain(writer().change_task(actor, key, Scope(workspace_id, project_id, task_id), body.value()))

    @task_router.post("/{task_id}/checkpoints")
    def checkpoint(
        workspace_id: UUID, project_id: UUID, task_id: UUID, body: CheckpointBody,
        key: _Key, actor: Annotated[Actor, Depends(principal)],
    ) -> ReceiptResponse:
        return ReceiptResponse.from_domain(writer().checkpoint(actor, key, Scope(workspace_id, project_id, task_id),
                                            body.task_revision, body.fence, body.value()))

    @task_router.get("/{task_id}/checkpoints/{checkpoint_id}")
    def get_checkpoint(
        workspace_id: UUID, project_id: UUID, task_id: UUID, checkpoint_id: UUID,
        actor: Annotated[Actor, Depends(principal)],
    ) -> _Response:
        scope = Scope(workspace_id, project_id, task_id)

        def query(session: CommandSession) -> _Response:
            item = _required(session.work.get_checkpoint(scope, checkpoint_id))
            _check_decisions(session, scope, item.notes.decisions)
            for artifact_id in (*item.notes.artifacts, *(ref for criterion in item.task.details.criteria
                                                         for ref in criterion.evidence)):
                _version(session, scope, artifact_id)
            return {"checkpoint": item}

        return read(actor, scope, query)

    @task_router.post("/{task_id}/handoffs")
    def offer(
        workspace_id: UUID, project_id: UUID, task_id: UUID, body: OfferBody,
        key: _Key, actor: Annotated[Actor, Depends(principal)],
    ) -> ReceiptResponse:
        # Both an unknown target and an out-of-scope target are unavailable.
        if actor.workspace_id != workspace_id or identities is None:
            raise ApiFailure(403, "PERMISSION_DENIED")
        scope = Scope(workspace_id, project_id, task_id)
        # Keep target lookup after scope authorization; the command rechecks under the writer lock.
        if executor is None:
            raise ApiFailure(503, "NOT_READY")
        executor.check_write_access(actor, scope)
        target = _required(identities.resolve(workspace_id, body.target_id))
        return ReceiptResponse.from_domain(writer().offer_handoff(actor, key, scope, body.checkpoint_id,
                                               body.expected_revision, body.fence, target, body.expires_at))

    @task_router.post("/{task_id}/handoffs/{offer_id}/accept")
    def accept(
        workspace_id: UUID, project_id: UUID, task_id: UUID, offer_id: UUID, body: AcceptBody,
        key: _Key, actor: Annotated[Actor, Depends(principal)],
    ) -> ReceiptResponse:
        return ReceiptResponse.from_domain(writer().accept_handoff(actor, key, Scope(workspace_id, project_id, task_id),
                                                offer_id, timedelta(seconds=body.lease_seconds)))

    @task_router.post("/{task_id}/handoffs/{offer_id}/close")
    def close(
        workspace_id: UUID, project_id: UUID, task_id: UUID, offer_id: UUID, body: CloseBody,
        key: _Key, actor: Annotated[Actor, Depends(principal)],
    ) -> ReceiptResponse:
        return ReceiptResponse.from_domain(writer().close_handoff(actor, key, Scope(workspace_id, project_id, task_id),
                                               offer_id, body.outcome))

    @router.get("/receipts/{operation}/{key}")
    def receipt(
        workspace_id: UUID, operation: Operation, key: str, actor: Annotated[Actor, Depends(principal)],
        project_id: UUID | None = None, task_id: UUID | None = None,
    ) -> ReceiptResponse:
        return ReceiptResponse.from_domain(_required(writer().receipt(actor, key, Scope(workspace_id, project_id, task_id), operation)))

    if executor is not None and registry is not None:
        register(router, executor, registry, principal, offline_fixture)
    for route in ("review", "evolution"):
        app.mount("/" + route, StaticFiles(directory=Path(__file__).with_name("review_ui"), html=True), name=route)
    router.include_router(task_router)
    app.include_router(router)
    app.mount("/architecture", StaticFiles(
        directory=Path(__file__).with_name("architecture_ui"), html=True,
    ), name="architecture")
    return app


app = create_app()
