"""Opt-in loopback transport for the agent contract."""

from ipaddress import ip_address
from uuid import UUID

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from zaevis.interfaces.agent_access import AgentAccess
from zaevis.interfaces.agent_contract import MAX_BYTES
from zaevis.interfaces.agent_result import failure, respond
from zaevis.interfaces.agent_secrets import Secret

MAX_RESPONSE = 1024 * 1024
STATUS = {
    "CONTEXT_BUDGET_EXCEEDED": 413,
    "INVALID_REQUEST": 400,
    "UNSUPPORTED_VERSION": 400,
    "UNAUTHENTICATED": 401,
    "UNAVAILABLE": 404,
    "IDEMPOTENCY_CONFLICT": 409,
    "TEMPORARY_FAILURE": 503,
    "INTERNAL_ERROR": 500,
}


def install(app: FastAPI, api: AgentAccess) -> None:
    @app.post("/v2/agent", include_in_schema=False)
    async def agent(request: Request) -> JSONResponse:
        denied = JSONResponse(failure("UNAUTHENTICATED"), 401)
        invalid = JSONResponse(failure("INVALID_REQUEST"), 400)
        headers = request.headers
        try:
            if request.client is None or not ip_address(request.client.host).is_loopback:
                return denied
            (auth,) = headers.getlist("authorization")
            (profile,) = headers.getlist("x-zaevis-profile")
            uid = UUID(profile)
            scheme, token = auth.split(" ")
            if scheme.lower() != "bearer" or not token or str(uid) != profile.lower():
                return denied
        except ValueError:
            return denied
        if (
            request.url.query
            or "content-encoding" in headers
            or len(headers.getlist("content-type")) != 1
            or headers["content-type"].split(";")[0].strip().lower() != "application/json"
        ):
            return invalid
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > MAX_BYTES:
                return JSONResponse(failure("INVALID_REQUEST"), 413)
            body.extend(part)
        payload = await run_in_threadpool(respond, api, uid, Secret(token), bytes(body))
        response = JSONResponse(payload, STATUS.get(str(payload.get("code")), 200))
        if len(response.body) > MAX_RESPONSE:
            return JSONResponse(failure("RESPONSE_TOO_LARGE",str(payload["version"])), 413)
        return response
