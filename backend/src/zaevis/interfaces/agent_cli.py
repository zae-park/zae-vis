"""One v1 JSON document on stdin, one JSON result on stdout."""

import json
import os
import sys
from contextlib import closing
from http.client import HTTPConnection, HTTPException, IncompleteRead
from pathlib import Path
from typing import cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from zaevis.interfaces import agent_wire_v12 as wire
from zaevis.interfaces.agent_contract import MAX_BYTES, ContractError, _unique  # pyright: ignore[reportPrivateUsage]
from zaevis.interfaces.agent_result import Response, failure
from zaevis.interfaces.agent_secrets import (
    ClientSecrets,
    IdentityDenied,
    directory,
    private_file,
)


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    profile_id: UUID
    generation: int = Field(ge=1)
    secrets: Path
    port: int = Field(ge=1, le=65535, default=8765)
    timeout: float = Field(gt=0, le=120, default=10)

    @classmethod
    def load(cls, path: Path) -> "Settings":
        if sys.platform == "win32":
            raise IdentityDenied()
        with directory(path.parent) as parent:
            fd = os.open(
                path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent
            )
            with os.fdopen(fd, "rb") as f:
                private_file(os.fstat(fd))
                body = f.read(8193)
                if len(body) > 8192:
                    raise IdentityDenied()
                return cls.model_validate_json(body)


def send(settings: Settings, data: bytes) -> Response:
    version = "1.0"
    try:
        request = wire.parse(data)
        version = request.version
        key = ClientSecrets(settings.secrets).read(
            settings.profile_id, settings.generation
        )
        with closing(
            HTTPConnection("127.0.0.1", settings.port, timeout=settings.timeout)
        ) as conn:
            conn.request(
                "POST",
                "/v2/agent",
                body=data,
                headers={
                    "Content-Type": "application/json",
                    "X-Zaevis-Profile": str(settings.profile_id),
                    "Authorization": "Bearer " + key.value,
                },
            )
            response = conn.getresponse()
            if (
                response.getheader("Content-Type") != "application/json"
                or 300 <= response.status < 400
            ):
                return failure("INVALID_RESPONSE", version)
            if request.version == "1.2" and (
                response.getheader("Content-Encoding") is not None
                or (
                    response.getheader("Transfer-Encoding") is not None
                    and (
                        not response.chunked
                        or response.getheader("Content-Length") is not None
                    )
                )
            ):
                return failure("INVALID_RESPONSE", version)
            raw = response.read(wire.MAX_RESPONSE + 1)
            if request.version == "1.2" and response.getheader(
                "Content-Length"
            ) not in (None, str(len(raw))):
                return failure("INVALID_RESPONSE", version)
            if len(raw) > wire.MAX_RESPONSE or key.value.encode() in raw:
                return failure("INVALID_RESPONSE", version)
            obj: object = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
            if not isinstance(obj, dict):
                return failure("INVALID_RESPONSE", version)
            payload = cast(Response, obj)
            if key.value in json.dumps(payload, allow_nan=False):
                return failure("INVALID_RESPONSE", version)
            if request.version == "1.2":
                if (
                    response.status == 400
                    and payload.get("retryable") is False
                    and any(
                        payload == failure("UNSUPPORTED_VERSION", old)
                        for old in ("1.0", "1.1")
                    )
                ):
                    return failure("UNSUPPORTED_VERSION", version)
                return wire.validate(request, raw, response.status)
            if (
                response.status == 200
                and payload.get("version") == request.version
                and payload.get("operation") == request.operation
                and isinstance(payload.get("result"), dict)
                and set(payload) == {"version", "result", "operation"}
            ):
                return payload
            # A v1.0-only server cannot echo a newer request version.
            if (
                version == "1.1"
                and response.status == 400
                and payload == failure("UNSUPPORTED_VERSION", "1.0")
                and payload.get("retryable") is False
            ):
                return failure("UNSUPPORTED_VERSION", version)
            code = payload.get("code")
            if (
                response.status >= 400
                and set(payload) == {"version", "code", "retryable"}
                and payload["version"] == version
                and payload["retryable"] is (code == "TEMPORARY_FAILURE")
                and (
                    code != "CONTEXT_BUDGET_EXCEEDED"
                    or (
                        version == "1.1"
                        and request.operation == "get_context"
                        and response.status == 413
                    )
                )
                and isinstance(code, str)
                and code
                in (
                    "INVALID_REQUEST",
                    "UNSUPPORTED_VERSION",
                    "UNAUTHENTICATED",
                    "UNAVAILABLE",
                    "IDEMPOTENCY_CONFLICT",
                    "INTERNAL_ERROR",
                    "TEMPORARY_FAILURE",
                    "RESPONSE_TOO_LARGE",
                    "CONTEXT_BUDGET_EXCEEDED",
                )
            ):
                return failure(code, request.version)
    except ContractError as exc:
        return failure(exc.code, exc.version)
    except IdentityDenied:
        return failure("UNAUTHENTICATED", version)
    except IncompleteRead:
        return failure("INVALID_RESPONSE", version)
    except (OSError, HTTPException):
        return failure("TEMPORARY_FAILURE", version)
    except (ValueError, RecursionError):
        pass
    return failure("INVALID_RESPONSE", version)


def main() -> int:
    try:
        if len(sys.argv) != 3 or sys.argv[1] != "--profile":
            raise IdentityDenied()
        settings = Settings.load(Path(sys.argv[2]).absolute())
        result = send(settings, sys.stdin.buffer.read(MAX_BYTES + 1))
    except (OSError, ValueError, IdentityDenied):
        result = failure("INVALID_PROFILE")
    print(json.dumps(result, allow_nan=False))
    if "result" in result:
        return 0
    code = str(result["code"])
    print(code, file=sys.stderr)
    if code in ("INVALID_REQUEST", "UNSUPPORTED_VERSION", "INVALID_PROFILE"):
        return 2
    if code in ("UNAVAILABLE", "UNAUTHENTICATED"):
        return 3
    return 4 if code == "IDEMPOTENCY_CONFLICT" else 5


if __name__ == "__main__":
    sys.exit(main())
