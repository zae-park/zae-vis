"""Version routing and validation at both ends of the loopback connection."""

from contextlib import ExitStack
from uuid import UUID

from zaevis.domain.core import Action, Scope, authorize
from zaevis.infrastructure.evidence import check_scope_parent
from zaevis.infrastructure.settings import require_runtime_database
from zaevis.infrastructure.sqlite import transaction
from zaevis.interfaces import agent_contract as legacy
from zaevis.interfaces import agent_contract_v12 as v12
from zaevis.interfaces import agent_result_v12 as results
from zaevis.interfaces.agent_access import AgentAccess, active_grants
from zaevis.interfaces.agent_secrets import Secret
from zaevis.interfaces.task_adapter_v12 import TaskAdapter

MAX_RESPONSE = 1024 * 1024
STATUS = {
    "CONTEXT_BUDGET_EXCEEDED": 413,
    "RESPONSE_TOO_LARGE": 413,
    "INVALID_REQUEST": 400,
    "UNSUPPORTED_VERSION": 400,
    "UNAUTHENTICATED": 401,
    "UNAVAILABLE": 404,
    "IDEMPOTENCY_CONFLICT": 409,
    "TEMPORARY_FAILURE": 503,
    "INTERNAL_ERROR": 500,
}

type Request12 = v12.Request
type Request = legacy.Request | Request12
type Payload = dict[str, object]


def parse(data: bytes) -> Request:
    version, _ = legacy.decode_request(data)
    if version == "1.2":
        return v12.parse_request(data)
    return legacy.parse_request(data)


def validate(request: v12.Request, raw: bytes, status: int) -> Payload:
    response = results.parse_result(raw)
    results.check_pair(request, response)
    expected = (
        STATUS[response.code]
        if isinstance(response, (results.Failure, results.Temporary))
        else 200
    )
    if status != expected:
        raise ValueError
    return response.model_dump(mode="json")


def _capabilities(
    api: AgentAccess,
    profile: UUID,
    generation: int,
    secret: Secret,
    request: v12.Capabilities,
) -> Payload:
    scope = Scope(request.workspace_id, request.project_id, request.task_id)
    require_runtime_database(api.path)
    with ExitStack() as locks, transaction(api.path) as db:
        actor, permissions, _ = locks.enter_context(
            api.identities.task_access(
                api.path,
                scope.workspace_id,
                profile,
                generation,
                secret,
                capabilities=True,
            )
        )
        now = api.clock()
        grants = active_grants(permissions.legacy, now)
        authorize(actor, grants, Action.READ, scope, now)
        check_scope_parent(db, scope)
        actions = {
            g.action.value
            for g in grants
            if g.action in (Action.READ, Action.PROPOSE) and g.scope.contains(scope)
        }
        eligible = {"get_capabilities", "list_knowledge", "get_knowledge"}
        if "propose" in actions:
            eligible.update(("propose_knowledge", "get_receipt"))
        if scope.project_id:
            eligible.add("get_task")
        if any(
            g.action == Action.READ and g.scope == Scope(scope.workspace_id)
            for g in grants
        ):
            eligible.add("get_context")
        if scope.task_id:
            for parent in (
                Scope(scope.workspace_id),
                Scope(scope.workspace_id, scope.project_id),
            ):
                check_scope_parent(db, parent)
                authorize(actor, grants, Action.READ, parent, now)
            tasks = {
                g.action.value
                for g in permissions.tasks
                if g.actor_id == actor.id
                and g.scope == scope
                and (g.expires_at is None or now < g.expires_at)
            }
            actions.update(tasks)
            eligible.update(
                op
                for op, required in v12.MATRIX.items()
                if not required or tasks.intersection(required)
            )
            if tasks:
                eligible.add("get_receipt")
        return {
            "actions": sorted(actions),
            "server_operations": legacy.operation_names("1.2"),
            "transport": "loopback_http",
            "adapters": ["zaevis-agent", "zaevis-mcp"],
            "verified_clients": [],
            "grant_eligible": sorted(eligible),
        }


def task_response(
    api: AgentAccess, profile: UUID, secret: Secret, request: v12.Request, data: bytes
) -> Payload | None:

    if (
        isinstance(request, v12.Capabilities)
        or request.operation in v12.MATRIX
        or isinstance(request, v12.Receipt)
        and request.command
    ):
        # authenticate releases its pin before the writer and final identity check.
        generation = api.identities.authenticate(
            request.workspace_id, profile, secret
        ).profile.generation
        if isinstance(request, v12.Capabilities):
            payload = _capabilities(api, profile, generation, secret, request)
        else:
            result = TaskAdapter(api.path, api.identities, api.clock).execute(
                profile, generation, secret, data
            )
            if isinstance(result, results.Failure):
                return result.model_dump(mode="json")
            payload = result.model_dump(mode="json")
        return {"version": "1.2", "operation": request.operation, "result": payload}
    return None
