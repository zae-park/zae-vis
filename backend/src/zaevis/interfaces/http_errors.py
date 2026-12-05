"""Stable, metadata-only HTTP failures."""

import sqlite3

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from jsonschema import ValidationError
from starlette.exceptions import HTTPException

from zaevis.domain.command import IdempotencyConflict
from zaevis.domain.core import ReferenceUnavailable
from zaevis.domain.evidence import SourceInactive
from zaevis.ports.evidence import EventConflict
from zaevis.ports.extraction import ExtractionSourceError, IssueCode
from zaevis.ports.lifecycle import LifecycleConflict


class ApiFailure(Exception):
    def __init__(self, status: int, code: str) -> None:
        self.status = status
        self.code = code


def unavailable() -> ApiFailure:
    return ApiFailure(404, "RESOURCE_UNAVAILABLE")


def _classify(error: Exception) -> tuple[int, str]:
    if isinstance(error, ApiFailure):
        return error.status, error.code
    if isinstance(error, HTTPException):
        return error.status_code, "RESOURCE_UNAVAILABLE" if error.status_code == 404 else "HTTP_ERROR"
    if isinstance(error, RequestValidationError):
        return 422, "INVALID_REQUEST"
    if isinstance(error, IdempotencyConflict):
        return 409, "IDEMPOTENCY_CONFLICT"
    if isinstance(error, SourceInactive):
        return 409, "SOURCE_INACTIVE"
    if isinstance(error, LifecycleConflict):
        return 409, "LIFECYCLE_REVALIDATION_REQUIRED"
    if isinstance(error, ExtractionSourceError):
        if error.code in {IssueCode.SOURCE_UNAVAILABLE, IssueCode.PROTECTED_SOURCE}:
            return 404, "RESOURCE_UNAVAILABLE"
        return 409, error.code.value.upper()
    if isinstance(error, EventConflict):
        return 409, "EVENT_CONFLICT"
    if isinstance(error, ReferenceUnavailable):
        return 404, "RESOURCE_UNAVAILABLE"
    if isinstance(error, PermissionError):
        message = str(error)
        if message == "task lease expired":
            return 409, "LEASE_EXPIRED"
        if message in {"source target outside consumer scope", "decision outside consumer scope",
                       "handoff target required", "handoff outcome unavailable to caller"}:
            return 404, "RESOURCE_UNAVAILABLE"
        return 403, "PERMISSION_DENIED"
    if isinstance(error, sqlite3.OperationalError):
        code = error.sqlite_errorcode if hasattr(error, "sqlite_errorcode") else 0
        if code & 0xff in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
            return 503, "TEMPORARY_DATABASE_FAILURE"
        return 500, "INTERNAL_FAILURE"
    if isinstance(error, sqlite3.IntegrityError):
        if getattr(error, "sqlite_errorcode", 0) in {sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY,
                                                    sqlite3.SQLITE_CONSTRAINT_UNIQUE}:
            return 409, "RESOURCE_CONFLICT"
        return 500, "INTERNAL_FAILURE"
    if isinstance(error, ValidationError):
        return 422, "INVALID_REQUEST"
    if isinstance(error, ValueError):
        message = str(error)
        if message == "unknown type or schema version":
            return 422, "UNSUPPORTED_SCHEMA_VERSION"
        if message == "stale fencing token":
            return 409, "STALE_FENCE"
        if message in {"stale task revision", "stale or archived project", "handoff already accepted"}:
            return 409, "REVISION_CONFLICT"
        if message == "invalid task transition":
            return 409, "INVALID_STATE_TRANSITION"
        if message in {"missing evidence scope parent", "task unavailable in scope",
                       "handoff unavailable in scope", "unknown proposal", "source target does not exist",
                       "asset target unavailable in proposal scope", "decision revision does not exist"}:
            return 404, "RESOURCE_UNAVAILABLE"
        return 422, "INVALID_REQUEST"
    return 500, "INTERNAL_FAILURE"


async def error_response(_: Request, error: Exception) -> JSONResponse:
    status, code = _classify(error)
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
    return JSONResponse({"error": {"code": code, "retryable": status == 503}},
                        status_code=status, headers=headers)
