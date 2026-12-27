"""Common agent request grammar. No credentials, transport or execution."""

import json
import re
from decimal import Decimal, DecimalException
from typing import Annotated, Literal, cast, get_args
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    TypeAdapter,
    WithJsonSchema,
    field_validator,
)

from zaevis.application.context import ByteLimit, ContextRequest
from zaevis.domain.core import Scope
from zaevis.domain.evidence import SourceRef
from zaevis.domain.knowledge import Candidate, Proposal, ProposalOperation, TypedContent

Version = Literal["1.1", "1.0"]
LEGACY_VERSIONS: tuple[str, ...] = get_args(Version)
SUPPORTED_VERSIONS = ("1.2", *LEGACY_VERSIONS)
MAX_BYTES = 65536
MAX_INTEGER = 2**53 - 1
Revision = Annotated[int, Field(ge=1, le=MAX_INTEGER)]
Key = Annotated[str, Field(pattern=r"^[A-Za-z0-9._~-]{1,128}$")]
Text = Annotated[str, Field(max_length=4096, pattern=r"\S")]
Digest = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]


_UUID_PATTERN = r"^[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$"


def _uuid(value: object) -> UUID:
    if not isinstance(value, str) or not re.fullmatch(_UUID_PATTERN, value):
        raise ValueError
    return UUID(value)


AgentID = Annotated[
    UUID,
    BeforeValidator(_uuid),
    WithJsonSchema(
        {"type": "string", "format": "uuid", "pattern": _UUID_PATTERN, "maxLength": 36}
    ),
]


class ContractError(ValueError):
    def __init__(self, code: Literal["INVALID_REQUEST", "UNSUPPORTED_VERSION"], version:str="1.0") -> None:
        self.version=version
        self.code = code
        super().__init__(code)


def negotiate(offered: object) -> str:
    if type(offered) is not tuple or not all(
        type(item) is str for item in cast(tuple[object, ...], offered)
    ):
        raise ContractError("INVALID_REQUEST")
    for version in SUPPORTED_VERSIONS:
        if version in offered:
            return version
    raise ContractError("UNSUPPORTED_VERSION")


class _Model(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", frozen=True, allow_inf_nan=False
    )


class _Envelope(_Model):
    version: Version
    workspace_id: AgentID


class _Request(_Envelope):
    project_id: AgentID | None = None


class GetCapabilities(_Request):
    operation: Literal["get_capabilities"]


class ListKnowledge(_Request):
    operation: Literal["list_knowledge"]
    after: AgentID | None = None
    limit: int = Field(default=25, ge=1, le=100)


class GetKnowledge(_Request):
    operation: Literal["get_knowledge"]
    asset_id: AgentID
    revision: Revision | None = None


class GetTask(_Envelope):
    operation: Literal["get_task"]
    project_id: AgentID
    task_id: AgentID
    revision: Revision | None = None


class GetReceipt(_Request):
    operation: Literal["get_receipt"]
    request_key: Key


class EventSource(_Model):
    event_id: AgentID
    observed_hash: Digest

    def reference(self) -> SourceRef:
        return SourceRef("whole", self.observed_hash, event_id=self.event_id)


class ArtifactSource(_Model):
    artifact_version_id: AgentID
    observed_hash: Digest

    def reference(self) -> SourceRef:
        return SourceRef(
            "whole", self.observed_hash, artifact_version_id=self.artifact_version_id
        )


class Fact(_Model):
    subject: Text
    predicate: Text
    value: (
        Text
        | Annotated[int, Field(ge=-MAX_INTEGER, le=MAX_INTEGER)]
        | Annotated[float, Field(ge=-MAX_INTEGER, le=MAX_INTEGER)]
        | bool
    )

    @field_validator("value")
    @classmethod
    def canonical_value(cls, value: str | float | bool) -> str | int | float | bool:
        if isinstance(value, float) and value.is_integer():
            return int(value)
        return value


class ProposeKnowledge(_Request):
    operation: Literal["propose_knowledge"]
    request_key: Key
    proposal_id: AgentID
    fact: Fact
    source: EventSource | ArtifactSource

    def proposal(self) -> Proposal:
        content = TypedContent("semantic.fact", 2, self.fact.model_dump_json())
        return Proposal(
            self.proposal_id,
            Scope(self.workspace_id, self.project_id),
            ProposalOperation.CREATE,
            Candidate(content, (self.source.reference(),)),
        )


class GetContext(_Request):
    operation: Literal["get_context"]
    task_id: AgentID | None = None
    checkpoint_id: AgentID | None = None
    expected_task_revision: Revision | None = None
    query: str | None = Field(default=None, pattern=r"\S", max_length=1024)
    budget_bytes: ByteLimit = 8192

    def internal(self) -> ContextRequest:
        return ContextRequest.model_validate(
            self.model_dump(exclude={"operation", "version"})
        )


Legacy = (
    GetCapabilities
    | ListKnowledge
    | GetKnowledge
    | GetTask
    | GetReceipt
    | ProposeKnowledge
)
Request = Legacy | GetContext
_V1: TypeAdapter[Legacy] = TypeAdapter(
    Annotated[Legacy, Field(discriminator="operation")]
)
_V11: TypeAdapter[Request] = TypeAdapter(
    Annotated[Request, Field(discriminator="operation")]
)


def request_schema(version: str = "1.0") -> dict[str, object]:
    if version == "1.2":
        from zaevis.interfaces.agent_contract_v12 import request_schema as schema12
        return schema12()
    negotiate((version,))
    schema = (_V1 if version == "1.0" else _V11).json_schema()
    for definition in schema["$defs"].values():
        props = definition.get("properties", {})
        if "version" in props:
            props["version"].pop("enum", None)
            props["version"]["const"] = version
    if version == "1.1":
        ctx = schema["$defs"]["GetContext"]
        ctx["allOf"] = [
            {
                "if": {
                    "required": [child],
                    "properties": {child: {"not": {"type": "null"}}},
                },
                "then": {
                    "required": [parent],
                    "properties": {parent: {"type": "string"}},
                },
            }
            for child, parent in (
                ("task_id", "project_id"),
                ("checkpoint_id", "task_id"),
                ("expected_task_revision", "task_id"),
            )
        ]
        ctx["properties"]["query"]["x-max-utf8-bytes"] = 1024
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    return schema


def operation_names(version: str = "1.0") -> tuple[str, ...]:
    discriminator = cast(
        dict[str, dict[str, str]], request_schema(version)["discriminator"]
    )
    return tuple(sorted(discriminator["mapping"]))


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _integer(token: str) -> int:
    value = int(token)
    if abs(value) > MAX_INTEGER:
        raise ValueError
    return value


def _decimal(token: str) -> float:
    # Compare before binary64 rounding can merge distinct wire values.
    exact = Decimal(token)
    if exact.copy_abs() > MAX_INTEGER:
        raise ValueError
    value = float(exact)
    if Decimal(str(value)) != exact:
        raise ValueError
    return value


def decode_request(data: bytes) -> tuple[str, bytes]:
    """Validate the original wire bytes before any transport can collapse duplicate fields."""
    accepted="1.0"
    if len(data) > MAX_BYTES:
        raise ContractError("INVALID_REQUEST")
    try:
        body: object = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_unique,
            parse_int=_integer,
            parse_float=_decimal,
        )
        if not isinstance(body, dict):
            raise ContractError("INVALID_REQUEST")
        version = cast(dict[str, object], body).get("version")
        if not isinstance(version, str):
            raise ContractError("INVALID_REQUEST")
        accepted=negotiate((version,))
        # A single normalized document rules out parser differences and rejects nonfinite numbers.
        normalized = json.dumps(body, allow_nan=False, ensure_ascii=False).encode(
            "utf-8"
        )
        return accepted, normalized
    except ContractError:
        raise
    except (ValueError, DecimalException, RecursionError):
        raise ContractError("INVALID_REQUEST", accepted) from None


def parse_request(data: bytes) -> Request:
    """Legacy-only entry point."""
    version, normalized = decode_request(data)
    if version not in LEGACY_VERSIONS:
        raise ContractError("UNSUPPORTED_VERSION")
    try:
        request = (_V1 if version == "1.0" else _V11).validate_json(normalized)
        if isinstance(request, GetContext):
            request.internal()
        return request
    except ContractError:
        raise
    except (ValueError, DecimalException, RecursionError):
        pass
    raise ContractError("INVALID_REQUEST",version)


if __name__ == "__main__":
    print(json.dumps(request_schema(), indent=2, sort_keys=True))
