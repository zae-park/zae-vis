"""Internal P6 v1 values only. No parser, storage, identity resolver or public route."""

import re
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Annotated, Literal, Protocol, Self
from uuid import UUID

from pydantic import (
    UUID4,
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from zaevis.domain.command import canonical_hash


def require(condition: bool) -> None:
    if not condition:
        raise ValueError("invalid collector contract")


def unavailable(condition: bool) -> None:
    if not condition:
        raise PermissionError("UNAVAILABLE")


def utc(value: datetime) -> datetime:
    require(value.utcoffset() == timedelta(0))
    return value


def screened(value: str) -> str:
    # Only a fixture guard. A real pre-storage policy is required before ingest.
    require(
        not re.search(
            r"(?i)zae_agent_|bearer\s+|sk-[a-z0-9_-]{12,}|-----begin .*private key|"
            r"(?:password|api[_-]?key|token)\s*[:=]|\x00",
            value,
        )
    )
    return value


Stamp = Annotated[datetime, AfterValidator(utc)]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Label = Annotated[
    str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$"), AfterValidator(screened)
]
Number = Annotated[int, Field(ge=0, le=2**53 - 1)]
Revision = Annotated[int, Field(ge=1, le=2**53 - 1)]
Size = Annotated[int, Field(gt=0, le=1_048_576)]
Format = Literal["portable-json", "markdown", "txt"]
Retention = Literal["original", "redacted", "report-only"]
Code = Literal[
    "UNAVAILABLE",
    "INVALID",
    "LIMIT",
    "UNSUPPORTED",
    "MISSING",
    "CONFLICT",
    "TEMPORARY",
    "UNCERTAIN",
]


class Value(BaseModel):
    model_config = ConfigDict(
        strict=True,
        frozen=True,
        extra="forbid",
        hide_input_in_errors=True,
        revalidate_instances="always",
        allow_inf_nan=False,
    )

    def fingerprint(self) -> str:
        return canonical_hash(self.model_dump(mode="json"))


class Contract(Value):
    version: Literal["collector.v1"]


class Target(Value):
    workspace: UUID
    project: UUID


class Locator(Value):
    start: Number
    end: Revision
    digest: Digest

    @model_validator(mode="after")
    def bounds(self) -> Self:
        require(self.start < self.end <= 1_048_576)
        return self


class Item(Value):
    external_id: Label | None
    source_version: Label
    kind: Literal[
        "message", "memory", "rule", "document", "tool-result", "summary", "observation"
    ]
    role: Literal["user", "assistant", "tool", "unknown"]
    reported_actor: Label | None
    observed_at: Stamp | Literal["unknown"]
    conversation: Label
    branch: Label
    order: Number
    parent: Label | None
    content: Annotated[
        str, Field(min_length=1, max_length=65536, repr=False), AfterValidator(screened)
    ]
    size: Size
    digest: Digest
    locator: Locator | Literal["whole"]
    origin: Literal["original", "derived", "report"]
    source_digest: Digest | None
    source_locator: Locator | Literal["whole"] | None = None
    tool: Label | None = None
    tool_version: Label | None = None
    missing_attachment: bool

    @model_validator(mode="after")
    def validate_item(self) -> Self:
        require((self.tool is None) == (self.tool_version is None))
        if self.kind in ("tool-result", "observation"):
            require(self.tool is not None)
        raw = self.content.encode("utf-8")
        require(len(raw) == self.size and sha256(raw).hexdigest() == self.digest)
        require((self.origin == "derived") == (self.source_digest is not None))
        require((self.source_digest is None) == (self.source_locator is None))
        if self.kind == "summary":
            require(self.origin != "original")
        if isinstance(self.locator, Locator):
            loc = self.locator
            require(loc.end <= self.size)
            raw[: loc.start].decode("utf-8")
            part = raw[loc.start : loc.end]
            part.decode("utf-8")
            require(sha256(part).hexdigest() == loc.digest)
        return self


class Envelope(Contract):
    """Untrusted, transient portable input. No service principal or authority here."""

    format: Format
    format_version: Literal["1"]
    media_type: Literal["application/json", "text/markdown", "text/plain"]
    product: Label
    source_instance: UUID
    adapter: Literal["manual"]
    adapter_version: Literal["1"]
    channel: Literal["paste", "selected-file", "agent-submit", "observation"]
    target: Target
    task_ref: UUID | None
    items: Annotated[tuple[Item, ...], Field(min_length=1, max_length=64, repr=False)]

    @model_validator(mode="after")
    def structure(self) -> Self:
        require(
            self.media_type
            == {
                "portable-json": "application/json",
                "markdown": "text/markdown",
                "txt": "text/plain",
            }[self.format]
        )
        require(sum(i.size for i in self.items) <= 1_048_576)
        previous: dict[tuple[str, str], int] = {}
        seen: set[tuple[str, str]] = set()
        for item in self.items:
            branch = (item.conversation, item.branch)
            require(item.order > previous.get(branch, -1))
            previous[branch] = item.order
            if item.parent:
                require((item.conversation, item.parent) in seen)
            if item.external_id:
                key = (item.conversation, item.external_id)
                require(key not in seen)
                seen.add(key)
        return self

    def identity(self, item: Item) -> str:
        require(item in self.items)
        return canonical_hash(
            (
                "portable.v1",
                self.product,
                self.source_instance,
                item.conversation,
                ("external", item.external_id)
                if item.external_id
                else ("fallback", item.fingerprint()),
                item.source_version,
            )
        )


class AdapterStatus(Contract):
    adapter: Label
    adapter_version: Label
    format: Label
    platform: Label
    limit_bytes: Size
    status: Literal["fixture", "candidate", "unsupported", "blocked"]
    reason: Literal["SYNTHETIC", "UNVERIFIED", "NO_DECODER", "NO_CONSENT"]

    @model_validator(mode="after")
    def availability(self) -> Self:
        if self.status == "fixture":
            require(
                self.adapter == "manual"
                and self.adapter_version == "1"
                and self.format in ("portable-json", "txt", "markdown")
                and self.reason == "SYNTHETIC"
            )
        else:
            require(self.reason != "SYNTHETIC")
        return self


class Principal(Value):
    actor: UUID
    generation: Revision
    role: Literal["user", "agent"]
    target: Target
    grants_revision: Revision
    ancestors_read: bool
    rights: Annotated[
        tuple[Literal["submit", "approve", "cancel", "retention", "read"], ...],
        Field(max_length=5),
    ]

    @model_validator(mode="after")
    def rights_set(self) -> Self:
        require(len(set(self.rights)) == len(self.rights))
        require(self.role == "user" or set(self.rights) <= {"submit"})
        return self

    def allow(
        self,
        action: Literal["submit", "approve", "cancel", "retention", "read"],
        target: Target,
    ) -> None:
        unavailable(
            self.target == target and self.ancestors_read and action in self.rights
        )


class Stage(Contract):
    token: UUID4 = Field(repr=False)
    submitter: Principal
    received_at: Stamp
    expires_at: Stamp
    input_digest: Digest
    policy_revision: Revision
    redaction_revision: Revision

    @model_validator(mode="after")
    def lifetime(self) -> Self:
        require(timedelta(0) < self.expires_at - self.received_at <= timedelta(hours=1))
        return self


class Selection(Value):
    index: Annotated[int, Field(ge=0, le=63)]
    identity: Digest
    item_digest: Digest
    selected_digest: Digest
    disposition: Literal[
        "collect", "duplicate", "missing", "unsupported", "conflict", "excluded"
    ]
    assurance: Literal["unverified", "report-only"]


class Plan(Contract):
    stage: Stage
    target: Target
    reviewer: Principal
    retention: Retention
    processor: Label
    max_bytes: Size
    max_cost_micros: Annotated[int, Field(ge=0, le=0)]
    network: bool
    selections: Annotated[tuple[Selection, ...], Field(min_length=1, max_length=64)]

    @model_validator(mode="after")
    def consistent(self) -> Self:
        require(not self.network)
        self.stage.submitter.allow("submit", self.target)
        for action in ("read", "approve", "retention"):
            self.reviewer.allow(action, self.target)
        require([s.index for s in self.selections] == list(range(len(self.selections))))
        require(len({s.identity for s in self.selections}) == len(self.selections))
        return self

    def item_key(self, selection: Selection) -> str:
        require(selection in self.selections)
        return canonical_hash(
            (
                "collector.item.v1",
                self.target.model_dump(mode="json"),
                self.reviewer.actor,
                self.stage.submitter.actor,
                self.stage.policy_revision,
                selection.model_dump(mode="json", exclude={"index", "disposition"}),
                self.processor,
                self.retention,
                self.stage.redaction_revision,
            )
        )

    def bind(self, envelope: Envelope) -> None:
        unavailable(
            self.stage.input_digest == envelope.fingerprint()
            and self.target == envelope.target
        )
        unavailable(
            self.stage.submitter.role == "user"
            or envelope.channel in ("agent-submit", "observation")
        )
        require(len(envelope.items) == len(self.selections))
        total = 0
        for item, selection in zip(envelope.items, self.selections, strict=True):
            loc = item.locator
            digest = loc.digest if isinstance(loc, Locator) else item.digest
            require(
                selection.identity == envelope.identity(item)
                and selection.item_digest == item.fingerprint()
                and selection.selected_digest == digest
            )
            require(item.missing_attachment == (selection.disposition == "missing"))
            if self.retention == "redacted" and selection.disposition == "collect":
                require(item.origin == "derived")
            if item.origin == "report" or self.retention != "original":
                require(selection.assurance == "report-only")
            if selection.disposition == "collect":
                total += loc.end - loc.start if isinstance(loc, Locator) else item.size
        require(total <= self.max_bytes)


class Approval(Contract):
    plan_hash: Digest
    reviewer: Principal
    consent_at: Stamp
    expires_at: Stamp
    request_key: Label = Field(repr=False)
    consent: bool

    @model_validator(mode="after")
    def valid(self) -> Self:
        require(
            self.consent
            and self.consent_at < self.expires_at
            and self.reviewer.role == "user"
        )
        return self

    def check_current(self, plan: Plan, envelope: Envelope, current: "Current") -> None:
        current.authorize(plan, self)
        plan.bind(envelope)


class Current(Value):
    """Trusted, ephemeral context reloaded at every authorization boundary."""

    submitter: Principal
    reviewer: Principal
    now: Stamp
    policy_revision: Revision
    redaction_revision: Revision
    source_active: bool
    operational: bool
    input_digest: Digest

    def authorize(self, plan: Plan, approval: Approval) -> None:
        stage = plan.stage
        unavailable(
            self.operational
            and self.source_active
            and self.input_digest == stage.input_digest
            and self.submitter == stage.submitter
            and self.reviewer == plan.reviewer == approval.reviewer
            and approval.plan_hash == plan.fingerprint()
            and self.policy_revision == stage.policy_revision
            and self.redaction_revision == stage.redaction_revision
            and stage.received_at
            <= approval.consent_at
            <= self.now
            < approval.expires_at
            <= stage.expires_at
        )


class Material(Contract):
    """Logical normalized reference only, never a path or content body."""

    identity: Digest
    digest: Digest
    size: Size
    assurance: Literal["unverified", "report-only"]


class Collector(Protocol):
    def capabilities(self) -> tuple[AdapterStatus, ...]: ...
    def inspect(self, envelope: Envelope) -> tuple[Material, ...]: ...
    def plan(
        self, stage: Stage, selection: tuple[Selection, ...], reviewer: Principal
    ) -> Plan: ...
    def materialize(
        self, plan: Plan, approval: Approval, current: Current
    ) -> tuple[Material, ...]: ...
    def normalize(self, item: Material) -> Material: ...
    def checkpoint(self, job_id: UUID, fence: int) -> Number: ...
