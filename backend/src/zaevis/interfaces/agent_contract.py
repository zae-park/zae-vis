"""Common agent request grammar. No credentials, transport or execution."""

import json
from typing import Annotated, Literal, cast, get_args
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from zaevis.domain.core import Scope
from zaevis.domain.evidence import SourceRef
from zaevis.domain.knowledge import Candidate, Proposal, ProposalOperation, TypedContent

Version = Literal["1.0"]
SUPPORTED_VERSIONS: tuple[str, ...] = get_args(Version)
MAX_BYTES = 65536
MAX_INTEGER = 2**53 - 1
Revision = Annotated[int, Field(ge=1, le=MAX_INTEGER)]
Key = Annotated[str, Field(pattern=r"^[A-Za-z0-9._~-]{1,128}$")]
Text = Annotated[str, Field(max_length=4096, pattern=r"\S")]
Digest = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]


class ContractError(ValueError):
    def __init__(self, code: Literal["INVALID_REQUEST", "UNSUPPORTED_VERSION"]) -> None:
        self.code = code
        super().__init__(code)


def negotiate(offered: tuple[str, ...]) -> str:
    for version in SUPPORTED_VERSIONS:
        if version in offered:
            return version
    raise ContractError("UNSUPPORTED_VERSION")


class _Model(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, allow_inf_nan=False)


class _Envelope(_Model):
    version: Version
    workspace_id: UUID


class _Request(_Envelope):
    project_id: UUID | None = None


class GetCapabilities(_Request):
    operation: Literal["get_capabilities"]


class ListKnowledge(_Request):
    operation: Literal["list_knowledge"]
    after: UUID | None = None
    limit: int = Field(default=25, ge=1, le=100)


class GetKnowledge(_Request):
    operation: Literal["get_knowledge"]
    asset_id: UUID
    revision: Revision | None = None


class GetTask(_Envelope):
    operation: Literal["get_task"]
    project_id: UUID
    task_id: UUID
    revision: Revision | None = None


class GetReceipt(_Request):
    operation: Literal["get_receipt"]
    request_key: Key


class EventSource(_Model):
    event_id: UUID
    observed_hash: Digest

    def reference(self) -> SourceRef:
        return SourceRef("whole", self.observed_hash, event_id=self.event_id)


class ArtifactSource(_Model):
    artifact_version_id: UUID
    observed_hash: Digest

    def reference(self) -> SourceRef:
        return SourceRef("whole", self.observed_hash, artifact_version_id=self.artifact_version_id)


class Fact(_Model):
    subject: Text
    predicate: Text
    value: Text | int | float | bool


class ProposeKnowledge(_Request):
    operation: Literal["propose_knowledge"]
    request_key: Key
    proposal_id: UUID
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


Request = Annotated[
    GetCapabilities | ListKnowledge | GetKnowledge | GetTask | GetReceipt | ProposeKnowledge,
    Field(discriminator="operation"),
]
_REQUEST: TypeAdapter[Request] = TypeAdapter(Request)


def request_schema() -> dict[str, object]:
    schema = _REQUEST.json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    return schema


def operation_names() -> tuple[str, ...]:
    """Declared grammar only. Transport availability and authorization are separate."""
    discriminator = cast(dict[str, dict[str, str]], request_schema()["discriminator"])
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


def parse_request(data: bytes) -> Request:
    """Validate the original wire bytes before any transport can collapse duplicate fields."""
    if len(data) > MAX_BYTES:
        raise ContractError("INVALID_REQUEST")
    try:
        body: object = json.loads(data.decode("utf-8"), object_pairs_hook=_unique, parse_int=_integer)
        if not isinstance(body, dict):
            raise ContractError("INVALID_REQUEST")
        version = cast(dict[str, object], body).get("version")
        if not isinstance(version, str):
            raise ContractError("INVALID_REQUEST")
        negotiate((version,))
        # A single normalized document rules out parser differences and rejects nonfinite numbers.
        normalized = json.dumps(body, allow_nan=False, ensure_ascii=False).encode("utf-8")
        return _REQUEST.validate_json(normalized)
    except ContractError:
        raise
    except (ValueError, RecursionError):
        pass
    raise ContractError("INVALID_REQUEST")


if __name__ == "__main__":
    print(json.dumps(request_schema(), indent=2, sort_keys=True))
