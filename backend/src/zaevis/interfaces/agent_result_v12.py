"""Synthetic Agent 1.2 wire projections only. Never serialize a session or grant."""

import base64
from datetime import datetime
from decimal import DecimalException
from hashlib import sha256
from typing import Annotated, Literal, Self, get_args
from uuid import UUID

from pydantic import (
    AfterValidator,
    BeforeValidator,
    Field,
    JsonValue,
    TypeAdapter,
    model_validator,
)

from zaevis.application.context import ContextPackage, History
from zaevis.application.context_budget import content_bytes
from zaevis.domain.knowledge import EpistemicState, LifecycleState
from zaevis.domain.work import TaskStatus
from zaevis.interfaces.agent_contract import (
    MAX_INTEGER,
    AgentID,
    ArtifactSource,
    Digest,
    EventSource,
    Key,
    Revision,
)
from zaevis.interfaces.agent_contract_v12 import (
    DRAFT,
    MATRIX,
    Accept,
    Command,
    Context,
    End,
    GetOffer,
    GetTask,
    ListKnowledge,
    ListOffers,
    Locator,
    Model,
    Notes,
    Offer,
    Permission,
    Proposal,
    Receipt,
    Request,
    Verdict,
    Write,
    distinct,
    document,
)
from zaevis.interfaces.agent_contract_v12 import (
    Capabilities as CapabilityQuery,
)
from zaevis.interfaces.agent_contract_v12 import (
    Evidence as EvidenceQuery,
)
from zaevis.interfaces.agent_contract_v12 import (
    Knowledge as KnowledgeQuery,
)
from zaevis.interfaces.agent_contract_v12 import (
    Task as TaskQuery,
)


def utc(value: str) -> str:
    datetime.fromisoformat(value)
    return value


Timestamp = Annotated[
    str,
    Field(
        pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?(Z|\+00:00)$",
        json_schema_extra={"format": "date-time"},
    ),
    AfterValidator(utc),
]
Read = Literal[
    "get_capabilities",
    "list_knowledge",
    "get_knowledge",
    "get_task",
    "get_receipt",
    "get_context",
    "propose_knowledge",
    "get_own_lease",
    "list_handoffs",
    "get_handoff",
    "get_evidence",
]
Operation = Command | Read


TASK_ACTIONS = frozenset(get_args(Permission))


class Capabilities(Model):
    actions: tuple[Literal["read", "propose"] | Permission, ...]
    server_operations: tuple[Operation, ...]
    transport: Literal["loopback_http"]
    adapters: tuple[Literal["zaevis-agent"], Literal["zaevis-mcp"]]
    verified_clients: tuple[()]
    grant_eligible: tuple[Operation, ...]

    @model_validator(mode="after")
    def subsets(self) -> Self:
        distinct(self.actions)
        distinct(self.server_operations)
        distinct(self.grant_eligible)
        if not set(self.grant_eligible) <= set(self.server_operations):
            raise ValueError
        if TASK_ACTIONS.intersection(self.actions) and "read" not in self.actions:
            raise ValueError
        for op in self.grant_eligible:
            if op in MATRIX and (
                "read" not in self.actions
                or (MATRIX[op] and not set(MATRIX[op]).intersection(self.actions))
            ):
                raise ValueError
        return self


class Item(Model):
    asset_id: AgentID
    revision: Revision
    type_id: str
    lifecycle: LifecycleState


def _check_cursor(ids: tuple[UUID, ...], cursor: UUID | None) -> None:
    if tuple(sorted(set(ids))) != ids:
        raise ValueError
    if cursor is not None and (not ids or ids[-1] != cursor):
        raise ValueError


class Page(Model):
    items: tuple[Item, ...] = Field(max_length=100)
    next: AgentID | None

    @model_validator(mode="after")
    def cursor(self) -> Self:
        _check_cursor(tuple(item.asset_id for item in self.items), self.next)
        return self


class EventRef(EventSource):
    locator: str


class ArtifactRef(ArtifactSource):
    locator: str


class Knowledge(Model):
    asset_id: AgentID
    revision: Revision
    type_id: str
    schema_version: Revision
    payload: dict[str, JsonValue]
    epistemic_state: EpistemicState
    sources: tuple[EventRef | ArtifactRef, ...] = Field(min_length=1)


class Criterion(Model):
    id: str
    description: str
    result: Verdict
    evidence: tuple[AgentID, ...]


class Task(Model):
    task_id: AgentID
    revision: Revision
    status: TaskStatus
    objective: str
    next_action: str
    blockers: tuple[str, ...]
    criteria: tuple[Criterion, ...]


class ProposalReceipt(Model):
    receipt_id: AgentID
    request_key: Key
    proposal_id: AgentID
    outcome: Literal["pending"]
    status: Literal["committed"]


class TaskReceipt(Model):
    receipt_id: AgentID
    request_key: Key
    command: Command
    target_id: AgentID
    outcome: Literal["applied", "offered", "accepted", "expired", "rejected", "revoked"]
    status: Literal["committed"]
    before_revision: Revision | None
    after_revision: Revision | None
    result_ref: AgentID | None
    aggregate_id: AgentID
    processed_at: Timestamp

    @model_validator(mode="after")
    def projection(self) -> Self:
        outcomes = {
            "offer_handoff": {"offered"},
            "accept_handoff": {"accepted", "expired"},
            "end_handoff": {"rejected", "revoked", "expired"},
        }
        if self.outcome not in outcomes.get(self.command, {"applied"}):
            raise ValueError
        if (self.outcome in ("offered", "accepted")) != (self.result_ref is not None):
            raise ValueError
        if (
            self.command
            in (
                "claim_task",
                "renew_task",
                "reacquire_task",
                "update_task",
                "finish_task",
            )
            and self.target_id != self.aggregate_id
        ):
            raise ValueError
        if self.command == "create_checkpoint":
            if self.before_revision is not None or self.after_revision is None:
                raise ValueError
        elif self.outcome in ("applied", "accepted"):
            if (
                self.before_revision is None
                or self.after_revision != self.before_revision + 1
            ):
                raise ValueError
        elif self.before_revision is not None or self.after_revision is not None:
            raise ValueError
        return self


class Lease(Model):
    task_id: AgentID
    revision: Revision
    status: Literal["in_progress"]
    fence: Revision
    lease_until: Timestamp
    lease_active: bool


class Handoff(Model):
    offer_id: AgentID
    task_id: AgentID
    expected_revision: Revision
    checkpoint_id: AgentID
    status: Literal["offered", "accepted", "expired", "rejected", "revoked"]
    expires_at: Timestamp
    accepted_checkpoint_id: AgentID | None
    availability: Literal["available", "expired", "stale", "closed"]

    @model_validator(mode="after")
    def terminal(self) -> Self:
        if (self.status == "accepted") != (self.accepted_checkpoint_id is not None):
            raise ValueError
        if (self.status == "offered") == (self.availability == "closed"):
            raise ValueError
        return self


def historical(item: Handoff) -> Handoff:
    if item.availability == "available":
        raise ValueError
    return item


# A list item can be available without details. A single offer cannot.
Historical = Annotated[
    Handoff,
    AfterValidator(historical),
    Field(
        json_schema_extra={
            "properties": {"availability": {"enum": ["expired", "stale", "closed"]}}
        }
    ),
]


class Checkpoint(Model):
    checkpoint_id: AgentID
    task_revision: Revision
    notes: Notes


class Detail(Handoff):
    checkpoint: Checkpoint

    @model_validator(mode="after")
    def linked(self) -> Self:
        if (
            self.checkpoint.checkpoint_id != self.checkpoint_id
            or self.checkpoint.task_revision != self.expected_revision
        ):
            raise ValueError
        return self


class Offers(Model):
    items: tuple[Handoff, ...] = Field(max_length=100)
    next: AgentID | None

    @model_validator(mode="after")
    def cursor(self) -> Self:
        _check_cursor(tuple(item.offer_id for item in self.items), self.next)
        if len({i.task_id for i in self.items}) > 1:
            raise ValueError
        return self


class Evidence(Model):
    artifact_version_id: AgentID
    media_type: str = Field(min_length=1)
    digest: Digest
    locator: Locator
    observed_hash: Digest
    byte_length: int = Field(ge=0, le=MAX_INTEGER)
    content_base64: (
        Annotated[
            str,
            Field(max_length=87384, json_schema_extra={"contentEncoding": "base64"}),
        ]
        | None
    )

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.locator == "whole":
            if self.digest != self.observed_hash:
                raise ValueError
        else:
            _, start, end = self.locator.split(":")
            if self.byte_length != int(end) - int(start):
                raise ValueError
        if self.content_base64 is not None:
            raw = base64.b64decode(self.content_base64, validate=True)
            if (
                len(raw) > 65536
                or len(raw) != self.byte_length
                or sha256(raw).hexdigest() != self.observed_hash
                or base64.b64encode(raw).decode() != self.content_base64
            ):
                raise ValueError
        return self


class Success[Op, Data](Model):
    version: Literal["1.2"]
    operation: Op
    result: Data


class Committed(Success[Command, TaskReceipt]):
    @model_validator(mode="after")
    def matching(self) -> Self:
        if self.operation != self.result.command:
            raise ValueError
        return self


def boolean(value: object) -> bool:
    if type(value) is bool:
        return value
    raise ValueError


class Failure(Model):
    version: Literal["1.2"]
    code: Literal[
        "INVALID_REQUEST",
        "UNSUPPORTED_VERSION",
        "UNAUTHENTICATED",
        "UNAVAILABLE",
        "IDEMPOTENCY_CONFLICT",
        "INTERNAL_ERROR",
        "RESPONSE_TOO_LARGE",
        "CONTEXT_BUDGET_EXCEEDED",
    ]
    retryable: Annotated[Literal[False], BeforeValidator(boolean)]


class Temporary(Model):
    version: Literal["1.2"]
    code: Literal["TEMPORARY_FAILURE"]
    retryable: Annotated[Literal[True], BeforeValidator(boolean)]


SuccessResult = Annotated[
    Success[Literal["get_capabilities"], Capabilities]
    | Success[Literal["list_knowledge"], Page]
    | Success[Literal["get_knowledge"], Knowledge]
    | Success[Literal["get_task"], Task]
    | Success[Literal["get_context"], ContextPackage]
    | Success[Literal["get_receipt"], TaskReceipt | ProposalReceipt]
    | Success[Literal["propose_knowledge"], ProposalReceipt]
    | Success[Literal["get_own_lease"], Lease]
    | Success[Literal["list_handoffs"], Offers]
    | Success[Literal["get_handoff"], Detail | Historical]
    | Success[Literal["get_evidence"], Evidence]
    | Committed,
    Field(discriminator="operation"),
]
Response = SuccessResult | Failure | Temporary
_RESPONSE: TypeAdapter[Response] = TypeAdapter(Response)


def result_schema() -> dict[str, object]:
    schema = _RESPONSE.json_schema()
    schema["$schema"] = DRAFT
    defs = schema["$defs"]
    # Refinements of the shared nullable fields apply to direct responses and lookups.
    defs["TaskReceipt"]["oneOf"] = [
        {
            "properties": {
                "command": {"enum": commands},
                "outcome": {"enum": outcomes},
                "before_revision": {"type": before},
                "after_revision": {"type": after},
                "result_ref": {"type": reference},
            }
        }
        for commands, outcomes, before, after, reference in (
            (
                [
                    "claim_task",
                    "renew_task",
                    "reacquire_task",
                    "update_task",
                    "finish_task",
                ],
                ["applied"],
                "integer",
                "integer",
                "null",
            ),
            (["accept_handoff"], ["accepted"], "integer", "integer", "string"),
            (["create_checkpoint"], ["applied"], "null", "integer", "null"),
            (["offer_handoff"], ["offered"], "null", "null", "string"),
            (["accept_handoff"], ["expired"], "null", "null", "null"),
            (
                ["end_handoff"],
                ["rejected", "revoked", "expired"],
                "null",
                "null",
                "null",
            ),
        )
    ]
    for name in ("Handoff", "Detail"):
        defs[name]["oneOf"] = [
            {
                "properties": {
                    "status": {"enum": states},
                    "availability": {"enum": availability},
                    "accepted_checkpoint_id": {"type": reference},
                }
            }
            for states, availability, reference in (
                (["offered"], ["available", "expired", "stale"], "null"),
                (["accepted"], ["closed"], "string"),
                (["expired", "rejected", "revoked"], ["closed"], "null"),
            )
        ]
    read: dict[str, object] = {"contains": {"const": "read"}}
    conditions: list[dict[str, object]] = [
        {
            "if": {
                "properties": {"actions": {"contains": {"enum": sorted(TASK_ACTIONS)}}}
            },
            "then": {"properties": {"actions": read}},
        }
    ]
    for op, actions in MATRIX.items():
        checks: list[dict[str, object]] = [read]
        if actions:
            checks.append({"contains": {"enum": list(actions)}})
        conditions.append(
            {
                "if": {"properties": {"grant_eligible": {"contains": {"const": op}}}},
                "then": {"properties": {"actions": {"allOf": checks}}},
            }
        )
    defs["Capabilities"]["allOf"] = conditions
    return schema


def parse_result(data: bytes) -> Response:
    try:
        return _RESPONSE.validate_json(document(data, 1024 * 1024))
    except (ValueError, DecimalException, RecursionError):
        raise ValueError("invalid result") from None


def check_pair(request: Request, response: Response) -> None:
    """Cross-document constraints only. Does not infer live grants or authority."""
    if isinstance(response, (Failure, Temporary)):
        if (
            response.code == "CONTEXT_BUDGET_EXCEEDED"
            and request.operation != "get_context"
        ):
            raise ValueError
        return
    if request.operation != response.operation:
        raise ValueError
    value = response.result
    if (
        isinstance(request, GetOffer)
        and isinstance(value, Handoff)
        and request.offer_id != value.offer_id
    ):
        raise ValueError
    if (
        isinstance(request, GetTask)
        and isinstance(value, Task)
        and request.revision not in (None, value.revision)
    ):
        raise ValueError
    if (
        isinstance(request, KnowledgeQuery)
        and isinstance(value, Knowledge)
        and (
            request.asset_id != value.asset_id
            or request.revision not in (None, value.revision)
        )
    ):
        raise ValueError
    if (
        isinstance(request, Proposal)
        and isinstance(value, ProposalReceipt)
        and (
            request.proposal_id != value.proposal_id
            or request.request_key != value.request_key
        )
    ):
        raise ValueError
    if isinstance(request, Context) and isinstance(value, ContextPackage):
        used = len(content_bytes(value))
        history = tuple(
            item.checkpoint_id
            for item in value.optional_evidence
            if isinstance(item, History)
        )
        if (
            (request.workspace_id, request.project_id, request.task_id)
            != (value.scope.workspace_id, value.scope.project_id, value.scope.task_id)
            or request.expected_task_revision not in (None, value.task_revision)
            or request.budget_bytes != value.budget.limit
            or used != value.budget.used
            or used > value.budget.limit
            or (history and history != (request.checkpoint_id,))
        ):
            raise ValueError
    if isinstance(request, (ListKnowledge, ListOffers)) and isinstance(
        value, (Page, Offers)
    ):
        if len(value.items) > request.limit or (
            value.next is not None and len(value.items) != request.limit
        ):
            raise ValueError
        if request.after is not None and value.items:
            # DTO validation already guarantees strictly ascending IDs.
            first = value.items[0]
            key = first.asset_id if isinstance(first, Item) else first.offer_id
            if key <= request.after:
                raise ValueError
    if isinstance(request, Receipt):
        if (
            not isinstance(value, (ProposalReceipt, TaskReceipt))
            or request.request_key != value.request_key
        ):
            raise ValueError
        if isinstance(value, TaskReceipt):
            if (
                request.command != value.command
                or request.task_id != value.aggregate_id
            ):
                raise ValueError
        elif request.command:
            raise ValueError
    if isinstance(request, TaskQuery):
        if (
            isinstance(value, (Task, Lease, Handoff))
            and value.task_id != request.task_id
        ):
            raise ValueError
        if isinstance(request, Write):
            if (
                not isinstance(value, TaskReceipt)
                or value.aggregate_id != request.task_id
                or value.request_key != request.request_key
            ):
                raise ValueError
            if value.command == "create_checkpoint":
                if value.after_revision != request.expected_revision:
                    raise ValueError
            elif (
                value.outcome in ("applied", "accepted")
                and value.before_revision != request.expected_revision
            ):
                # TaskReceipt also enforces after == before + 1 for lookups.
                raise ValueError
            if isinstance(request, End) and value.outcome not in (
                request.outcome,
                "expired",
            ):
                raise ValueError
            if isinstance(request, Offer) and request.checkpoint_id != value.result_ref:
                raise ValueError
            if (
                isinstance(request, (Accept, End))
                and request.offer_id != value.target_id
            ):
                raise ValueError
        if (
            isinstance(request, ListOffers)
            and isinstance(value, Offers)
            and any(item.task_id != request.task_id for item in value.items)
        ):
            raise ValueError
    if (
        isinstance(request, EvidenceQuery)
        and isinstance(value, Evidence)
        and (
            request.artifact_version_id != value.artifact_version_id
            or request.locator != value.locator
            or request.observed_hash not in (None, value.observed_hash)
            or (request.mode == "content") != (value.content_base64 is not None)
        )
    ):
        raise ValueError
    if (
        isinstance(request, CapabilityQuery)
        and isinstance(value, Capabilities)
        and request.task_id is None
        and (
            TASK_ACTIONS.intersection(value.actions)
            or MATRIX.keys() & set(value.grant_eligible)
        )
    ):
        raise ValueError
