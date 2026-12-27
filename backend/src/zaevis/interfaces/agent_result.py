"""Public v1 projections. Never serialize internal sessions or exception text."""

import json
import sqlite3
from typing import cast
from uuid import UUID

from zaevis.application.context import ContextFailure, ContextPackage
from zaevis.domain.command import IdempotencyConflict, Receipt
from zaevis.domain.knowledge import AssetRevision, KnowledgeAsset
from zaevis.domain.work import TaskState
from zaevis.interfaces import agent_wire_v12 as wire
from zaevis.interfaces.agent_access import AgentAccess
from zaevis.interfaces.agent_contract import (
    ContractError,
    GetCapabilities,
    ListKnowledge,
    Request,
    operation_names,
    parse_request,
)
from zaevis.interfaces.agent_identity import RegistryBusy
from zaevis.interfaces.agent_secrets import IdentityDenied, Secret

type Response = dict[str, object]


def failure(code: str, version: str = "1.0") -> Response:
    return {"version": version, "code": code, "retryable": code == "TEMPORARY_FAILURE"}


def _project(request: Request, result: object) -> Response:
    if isinstance(result, Receipt):
        return {
            "receipt_id": str(result.id),
            "request_key": result.envelope.request_key,
            "proposal_id": str(result.result.target_id),
            "outcome": result.result.outcome.value,
            "status": result.status,
        }
    if isinstance(result, TaskState):
        return {
            "task_id": str(result.scope.task_id),
            "revision": result.revision,
            "status": result.status.value,
            "objective": result.details.objective,
            "next_action": result.details.next_action,
            "blockers": list(result.details.blockers),
            "criteria": [
                {
                    "id": c.id,
                    "description": c.description,
                    "result": c.result.value,
                    "evidence": [str(i) for i in c.evidence],
                }
                for c in result.details.criteria
            ],
        }
    if isinstance(result, AssetRevision):
        content = result.candidate.content
        return {
            "asset_id": str(result.asset_id),
            "revision": result.revision,
            "type_id": content.type_id,
            "schema_version": content.schema_version,
            "payload": json.loads(content.payload_json),
            "epistemic_state": result.epistemic_state.value,
            "sources": [
                {
                    "locator": s.locator,
                    "observed_hash": s.observed_hash,
                    **(
                        {"event_id": str(s.event_id)}
                        if s.event_id
                        else {"artifact_version_id": str(s.artifact_version_id)}
                    ),
                }
                for s in result.candidate.sources
            ],
        }
    if isinstance(request, ListKnowledge):
        items = cast(tuple[KnowledgeAsset, ...], result)
        return {
            "items": [
                {
                    "asset_id": str(i.id),
                    "revision": i.current_revision,
                    "type_id": i.type_id,
                    "lifecycle": i.lifecycle.value,
                }
                for i in items[: request.limit]
            ],
            "next": str(items[request.limit - 1].id)
            if len(items) > request.limit
            else None,
        }
    if isinstance(request, GetCapabilities):
        actions = list(cast(tuple[str, ...], result))
        reads = ["get_capabilities", "list_knowledge", "get_knowledge"]
        if "context_eligible" in actions:
            actions.remove("context_eligible")
            reads.append("get_context")
        if request.project_id is not None:
            reads.append("get_task")
        return {
            "actions": actions,
            "server_operations": list(operation_names(request.version)),
            "transport": "loopback_http",
            "adapters": ["zaevis-agent", "zaevis-mcp"],
            "verified_clients": []
            if request.version == "1.1"
            else [
                {
                    "product": "MCP Inspector CLI",
                    "version": "2.20.0",
                    "adapter": "zaevis-mcp",
                    "platform": "linux",
                },
                {
                    "product": "MCPorter",
                    "version": "0.18.0",
                    "adapter": "zaevis-mcp",
                    "platform": "linux",
                },
            ],
            "grant_eligible": sorted(
                reads
                + (["propose_knowledge", "get_receipt"] if "propose" in actions else [])
            ),
        }
    raise PermissionError()


def _inherited(
    api: AgentAccess, profile: UUID, secret: Secret, request: Request, data: bytes
) -> Response:
    version = request.version
    result = api.execute(profile, secret, data)
    if isinstance(result, ContextFailure):
        return failure(result.code, version)
    payload = (
        result.model_dump(mode="json")
        if isinstance(result, ContextPackage)
        else _project(request, result)
    )
    return {"version": version, "operation": request.operation, "result": payload}


def _respond12(
    api: AgentAccess,
    profile: UUID,
    secret: Secret,
    request: wire.Request12,
    data: bytes,
) -> Response:
    envelope = wire.task_response(api, profile, secret, request, data)
    if envelope is None:
        # Normalize validated inherited fields for the existing service only.
        fields = request.model_dump(mode="json", exclude_unset=True)
        fields["version"] = "1.1"
        normalized = json.dumps(
            fields, ensure_ascii=False, separators=(",", ":")
        ).encode()
        envelope = _inherited(
            api, profile, secret, parse_request(normalized), normalized
        )
        envelope["version"] = "1.2"
    raw = json.dumps(
        envelope, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()
    if len(raw) > wire.MAX_RESPONSE:
        return failure("RESPONSE_TOO_LARGE", "1.2")
    if secret.value.encode() in raw:
        return failure("INTERNAL_ERROR", "1.2")
    return wire.validate(request, raw, wire.STATUS.get(str(envelope.get("code")), 200))


def respond(api: AgentAccess, profile: UUID, secret: Secret, data: bytes) -> Response:
    version = "1.0"
    try:
        request = wire.parse(data)
        version = request.version
        if request.version == "1.2":
            return _respond12(api, profile, secret, request, data)
        return _inherited(api, profile, secret, request, data)
    except ContractError as exc:
        return failure(exc.code, exc.version)
    except RegistryBusy:
        return failure(
            "TEMPORARY_FAILURE" if version == "1.2" else "UNAUTHENTICATED", version
        )
    except IdentityDenied:
        return failure("UNAUTHENTICATED", version)
    except IdempotencyConflict:
        return failure("IDEMPOTENCY_CONFLICT", version)
    except (PermissionError, ValueError, LookupError, sqlite3.IntegrityError):
        return failure("UNAVAILABLE", version)
    except (sqlite3.OperationalError, OSError):
        return failure("TEMPORARY_FAILURE", version)
    except Exception:  # noqa: BLE001 - last public boundary must redact unexpected failures
        return failure("INTERNAL_ERROR", version)
