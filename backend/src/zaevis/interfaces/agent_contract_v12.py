"""Offline Agent 1.2 grammar. No transport registration or command dispatch."""

import json
from decimal import DecimalException
from typing import Annotated, Literal, Self, cast, get_args

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    model_validator,
)

from zaevis.application.context import ByteLimit, ContextRequest
from zaevis.domain.command import canonical_hash
from zaevis.interfaces.agent_contract import (
    MAX_BYTES,
    MAX_INTEGER,
    AgentID,
    ArtifactSource,
    ContractError,
    Digest,
    EventSource,
    Fact,
    Key,
    Revision,
    _decimal,  # pyright: ignore[reportPrivateUsage]
    _integer,  # pyright: ignore[reportPrivateUsage]
    _unique,  # pyright: ignore[reportPrivateUsage]
)

DRAFT = "https://json-schema.org/draft/2020-12/schema"
Command = Literal[
    "claim_task",
    "renew_task",
    "reacquire_task",
    "update_task",
    "finish_task",
    "create_checkpoint",
    "offer_handoff",
    "accept_handoff",
    "end_handoff",
]
COMMANDS: dict[Command, str] = {
    "claim_task": "task.claim",
    "renew_task": "task.renew",
    "reacquire_task": "task.reacquire",
    "update_task": "task.progress",
    "finish_task": "task.finish",
    "create_checkpoint": "task.checkpoint",
    "offer_handoff": "task.offer",
    "accept_handoff": "task.accept",
    "end_handoff": "task.end",
}
Permission = Literal[
    "task_claim",
    "task_update",
    "task_checkpoint",
    "task_offer",
    "task_accept",
    "task_end",
]
# Alternatives after exact task + ancestor READ. Roles and current evidence remain mandatory.
MATRIX: dict[str, tuple[Permission, ...]] = {
    "get_own_lease": get_args(Permission),
    "claim_task": ("task_claim",),
    "renew_task": ("task_claim",),
    "reacquire_task": ("task_claim",),
    "update_task": ("task_update",),
    "finish_task": ("task_update",),
    "create_checkpoint": ("task_checkpoint",),
    "offer_handoff": ("task_offer",),
    "list_handoffs": ("task_accept",),
    "get_handoff": ("task_accept", "task_offer"),
    "accept_handoff": ("task_accept",),
    "end_handoff": ("task_end",),
    "get_evidence": (),
}


def bounded(value: str, limit: int = 4096) -> str:
    if len(value.encode()) > limit:
        raise ValueError
    return value


def distinct[T](items: tuple[T, ...]) -> tuple[T, ...]:
    if len(set(items)) != len(items):
        raise ValueError
    return items


def locator(value: str) -> str:
    if value != "whole":
        _, start, end = value.split(":")
        if int(start) >= int(end):
            raise ValueError
    return value


Locator = Annotated[
    str,
    Field(pattern=r"^(whole|bytes:(0|[1-9][0-9]{0,6}):(0|[1-9][0-9]{0,6}))$"),
    AfterValidator(locator),
]
Seconds = Annotated[int, Field(ge=1, le=86400)]
Fence = Annotated[int, Field(ge=0, le=MAX_INTEGER)]
Note = Annotated[
    str,
    Field(pattern=r"\S", max_length=4096, json_schema_extra={"x-max-utf8-bytes": 4096}),
    AfterValidator(lambda v: bounded(v)),
]
Lines = Annotated[tuple[Note, ...], Field(max_length=32)]
Verdict = Literal["passed", "failed", "not_run"]


class Model(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", frozen=True, allow_inf_nan=False
    )


class Envelope(Model):
    version: Literal["1.2"]
    workspace_id: AgentID


class Project(Envelope):
    project_id: AgentID | None = None


class Task(Envelope):
    project_id: AgentID
    task_id: AgentID


class Capabilities(Project):
    operation: Literal["get_capabilities"]
    task_id: AgentID | None = None

    @model_validator(mode="after")
    def scope(self) -> Self:
        if "task_id" in self.model_fields_set and (
            not self.project_id or not self.task_id
        ):
            raise ValueError
        return self


class ListKnowledge(Project):
    operation: Literal["list_knowledge"]
    after: AgentID | None = None
    limit: int = Field(default=25, ge=1, le=100)


class Knowledge(Project):
    operation: Literal["get_knowledge"]
    asset_id: AgentID
    revision: Revision | None = None


class GetTask(Task):
    operation: Literal["get_task"]
    revision: Revision | None = None


class Proposal(Project):
    operation: Literal["propose_knowledge"]
    request_key: Key
    proposal_id: AgentID
    fact: Fact
    source: EventSource | ArtifactSource


class Context(Project):
    operation: Literal["get_context"]
    task_id: AgentID | None = None
    checkpoint_id: AgentID | None = None
    expected_task_revision: Revision | None = None
    query: str | None = Field(
        default=None,
        pattern=r"\S",
        max_length=1024,
        json_schema_extra={"x-max-utf8-bytes": 1024},
    )
    budget_bytes: ByteLimit = 8192

    @model_validator(mode="after")
    def scope(self) -> Self:
        ContextRequest.model_validate(self.model_dump(exclude={"version", "operation"}))
        return self


class Receipt(Project):
    operation: Literal["get_receipt"]
    request_key: Key
    task_id: AgentID | None = None
    command: Command | None = None

    @model_validator(mode="after")
    def branch(self) -> Self:
        if {"task_id", "command"} & self.model_fields_set and not (
            self.task_id and self.command and self.project_id
        ):
            raise ValueError
        return self


class OwnLease(Task):
    operation: Literal["get_own_lease"]


class Write(Task):
    request_key: Key
    expected_revision: Revision


class Claim(Write):
    operation: Literal["claim_task"]
    expected_fence: Fence
    lease_seconds: Seconds


class Fenced(Write):
    expected_fence: Revision


class Renew(Fenced):
    operation: Literal["renew_task", "reacquire_task"]
    lease_seconds: Seconds


class Criterion(Model):
    criterion_id: Annotated[
        str,
        Field(
            min_length=1,
            max_length=256,
            pattern=r"\S",
            json_schema_extra={"x-max-utf8-bytes": 256},
        ),
        AfterValidator(lambda v: bounded(v, 256)),
    ]
    result: Verdict
    evidence_artifact_version_ids: Annotated[
        tuple[AgentID, ...],
        Field(max_length=32, json_schema_extra={"uniqueItems": True}),
        AfterValidator(distinct),
    ]

    @model_validator(mode="after")
    def evidence(self) -> Self:
        if self.result == "passed" and not self.evidence_artifact_version_ids:
            raise ValueError
        return self


class Update(Fenced):
    operation: Literal["update_task"]
    status: Literal["in_progress", "blocked"]
    next_action: Annotated[
        str,
        Field(max_length=4096, json_schema_extra={"x-max-utf8-bytes": 4096}),
        AfterValidator(lambda v: bounded(v)),
    ]
    blockers: Lines
    criterion_results: tuple[Criterion, ...] = Field(max_length=64)

    @model_validator(mode="after")
    def complete(self) -> Self:
        distinct(tuple(c.criterion_id for c in self.criterion_results))
        if self.status == "blocked" and not self.blockers:
            raise ValueError
        return self


class Finish(Fenced):
    operation: Literal["finish_task"]


class Decision(Model):
    asset_id: AgentID
    revision: Revision


class Report(Model):
    name: Note
    result: Verdict


class Notes(Model):
    summary: Note
    completed: Lines = ()
    remaining: Lines = ()
    decisions: tuple[Decision, ...] = Field(default=(), max_length=32)
    artifacts: Annotated[
        tuple[AgentID, ...],
        Field(max_length=64, json_schema_extra={"uniqueItems": True}),
        AfterValidator(distinct),
    ] = ()
    tests: tuple[Report, ...] = Field(default=(), max_length=32)

    @model_validator(mode="after")
    def unique_decisions(self) -> Self:
        distinct(tuple(d.asset_id for d in self.decisions))
        return self


class Checkpoint(Fenced):
    operation: Literal["create_checkpoint"]
    notes: Notes


class Offer(Fenced):
    operation: Literal["offer_handoff"]
    checkpoint_id: AgentID
    target_profile_id: AgentID
    offer_seconds: Seconds


class ListOffers(Task):
    operation: Literal["list_handoffs"]
    after: AgentID | None = None
    limit: int = Field(default=25, ge=1, le=100)

    @model_validator(mode="after")
    def cursor(self) -> Self:
        if "after" in self.model_fields_set and self.after is None:
            raise ValueError
        return self


class GetOffer(Task):
    operation: Literal["get_handoff"]
    offer_id: AgentID


class Accept(Write):
    operation: Literal["accept_handoff"]
    offer_id: AgentID
    lease_seconds: Seconds


class End(Write):
    operation: Literal["end_handoff"]
    offer_id: AgentID
    outcome: Literal["rejected", "revoked", "expired"]


class Evidence(Task):
    operation: Literal["get_evidence"]
    artifact_version_id: AgentID
    locator: Locator
    observed_hash: Digest | None = None
    mode: Literal["metadata", "content"] = "metadata"

    @model_validator(mode="after")
    def observation(self) -> Self:
        if "observed_hash" in self.model_fields_set and self.observed_hash is None:
            raise ValueError
        return self


Mutation = Claim | Renew | Update | Finish | Checkpoint | Offer | Accept | End
Request = (
    Capabilities
    | ListKnowledge
    | Knowledge
    | GetTask
    | Proposal
    | Context
    | Receipt
    | OwnLease
    | Mutation
    | ListOffers
    | GetOffer
    | Evidence
)
_REQUEST: TypeAdapter[Request] = TypeAdapter(
    Annotated[Request, Field(discriminator="operation")]
)


def request_hash(request: Mutation) -> str:
    return canonical_hash(request.model_dump(mode="json", exclude={"request_key"}))


def document(data: bytes, limit: int) -> bytes:
    if len(data) > limit:
        raise ValueError
    body: object = json.loads(
        data.decode("utf-8"),
        object_pairs_hook=_unique,
        parse_int=_integer,
        parse_float=_decimal,
    )
    if not isinstance(body, dict):
        raise ContractError("INVALID_REQUEST", "1.2")
    version = cast(dict[str, object], body).get("version")
    if isinstance(version, str) and version != "1.2":
        raise ContractError("UNSUPPORTED_VERSION", "1.2")
    return json.dumps(body, allow_nan=False, ensure_ascii=False).encode()


def parse_request(data: bytes) -> Request:
    try:
        return _REQUEST.validate_json(document(data, MAX_BYTES))
    except ContractError:
        raise
    except (ValueError, DecimalException, RecursionError):
        raise ContractError("INVALID_REQUEST", "1.2") from None


def request_schema() -> dict[str, object]:
    schema = _REQUEST.json_schema()
    schema["$schema"] = DRAFT
    defs = schema["$defs"]
    for name, field in (
        ("Capabilities", "task_id"),
        ("Receipt", "task_id"),
        ("Receipt", "command"),
        ("Evidence", "observed_hash"),
        ("ListOffers", "after"),
    ):
        prop = defs[name]["properties"][field]
        defs[name]["properties"][field] = prop["anyOf"][0]
    defs["Receipt"]["dependentRequired"] = {
        "task_id": ["command"],
        "command": ["task_id"],
    }
    for name in ("Receipt", "Capabilities"):
        defs[name]["dependentSchemas"] = {
            "task_id": {
                "required": ["project_id"],
                "properties": {"project_id": {"type": "string"}},
            }
        }
    defs["Context"]["allOf"] = [
        {
            "if": {
                "required": [child],
                "properties": {child: {"not": {"type": "null"}}},
            },
            "then": {"required": [parent], "properties": {parent: {"type": "string"}}},
        }
        for child, parent in (
            ("task_id", "project_id"),
            ("checkpoint_id", "task_id"),
            ("expected_task_revision", "task_id"),
        )
    ]
    for name, key, value, array in (
        ("Update", "status", "blocked", "blockers"),
        ("Criterion", "result", "passed", "evidence_artifact_version_ids"),
    ):
        defs[name]["if"] = {"properties": {key: {"const": value}}}
        defs[name]["then"] = {"properties": {array: {"minItems": 1}}}
    return schema
