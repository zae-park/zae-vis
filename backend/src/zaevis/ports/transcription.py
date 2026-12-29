"""STT v1. Time ranges are descriptive only, never verified SourceRefs."""

from typing import Annotated, Literal, Protocol, Self
from uuid import UUID

from pydantic import AfterValidator, Field, model_validator

from zaevis.ports.collector import (
    Digest,
    Label,
    Number,
    Revision,
    Target,
    Value,
    require,
    screened,
    unavailable,
)


class Audio(Value):
    version_id: UUID
    digest: Digest
    codec: Literal["wav-pcm"]
    duration_ms: Annotated[int, Field(gt=0, le=3600000)]
    decoded_bytes: Annotated[int, Field(gt=0, le=268435456)]
    channel: Literal["selected", "foreground"]
    microphone_allowed: bool
    participants_consented: bool
    reviewed: bool
    retention: Literal["keep", "discard-after-review"]

    @model_validator(mode="after")
    def consent(self) -> Self:
        require(self.participants_consented and self.reviewed)
        require(self.microphone_allowed == (self.channel == "foreground"))
        return self


class Request(Value):
    version: Literal["stt.v1"]
    target: Target
    audio: Audio
    language: Label | None
    model: Label
    processor: Label
    processor_version: Label
    plan_hash: Digest
    budget_ms: Annotated[int, Field(gt=0, le=3600000)]
    cost_micros: Annotated[int, Field(ge=0, le=0)]
    network: bool
    cancelled: bool

    @model_validator(mode="after")
    def local(self) -> Self:
        require(not self.network and self.budget_ms >= self.audio.duration_ms)
        return self


class Segment(Value):
    start_ms: Number
    end_ms: Revision
    text: Annotated[
        str, Field(min_length=1, max_length=4096, repr=False), AfterValidator(screened)
    ]
    speaker: Label | None
    confidence: Annotated[float, Field(ge=0, le=1)] | None

    @model_validator(mode="after")
    def interval(self) -> Self:
        require(self.start_ms < self.end_ms and bool(self.text.strip()))
        self.text.encode("utf-8")
        return self


class Transcript(Value):
    version: Literal["stt.v1"]
    request: Request
    segments: Annotated[
        tuple[Segment, ...], Field(min_length=1, max_length=256, repr=False)
    ]
    assurance: Literal["derived-unverified", "report-only"]

    def check_request(self, expected: Request) -> None:
        unavailable(not expected.cancelled and self.request == expected)

    @model_validator(mode="after")
    def link(self) -> Self:
        unavailable(not self.request.cancelled)
        audio = self.request.audio
        require(
            (self.assurance == "report-only")
            == (audio.retention == "discard-after-review")
        )
        last = 0
        for part in self.segments:
            require(last <= part.start_ms < part.end_ms <= audio.duration_ms)
            last = part.end_ms
        return self


class Transcription(Protocol):
    def transcribe(self, request: Request) -> Transcript: ...
