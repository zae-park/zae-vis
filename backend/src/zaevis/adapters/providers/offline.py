"""Fixed fixtures and an in-memory Chat Completions codec. No network client."""

import json
from dataclasses import dataclass, field
from time import sleep
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from zaevis.ports.extraction import CheckCancellation
from zaevis.ports.llm import MAX_OUTPUT, ModelRequest, ModelResponse


def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate field")
    return result


def decode(data: bytes) -> object:
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique)


@dataclass(frozen=True, slots=True)
class FakeProvider:
    response: ModelResponse
    delay_ticks: int = 0
    fail: bool = False

    @property
    def name(self) -> str:
        return "fake"

    def complete(self, request: ModelRequest, checkpoint: CheckCancellation) -> ModelResponse:
        checkpoint()
        for _ in range(self.delay_ticks):
            sleep(0.005)
            checkpoint()
        if self.fail:
            raise RuntimeError("offline failure")
        return self.response


class _Message(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    role: Literal["assistant"]
    content: str


class _Choice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    finish_reason: Literal["stop"]
    index: int = Field(strict=True, ge=0, le=0)
    message: _Message


class _Completion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    choices: list[_Choice]


@dataclass(frozen=True, slots=True)
class MemoryTransport:
    response: bytes = field(repr=False)

    def send(self, payload: bytes) -> bytes:
        return self.response


def encode(request: ModelRequest) -> bytes:
    return json.dumps(
        {
            "model": "fixture-v1",
            "stream": False,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": request.instruction},
                {"role": "user", "content": request.text},
            ],
        },
        ensure_ascii=False,
    ).encode()


@dataclass(frozen=True, slots=True)
class CompatibleProvider:
    transport: MemoryTransport

    @property
    def name(self) -> str:
        return "chat-completions-memory"

    def complete(self, request: ModelRequest, checkpoint: CheckCancellation) -> ModelResponse:
        checkpoint()
        raw = self.transport.send(encode(request))
        checkpoint()
        if len(raw) > 2 * MAX_OUTPUT:
            raise ValueError("oversize envelope")
        choices = _Completion.model_validate(decode(raw)).choices
        if len(choices) != 1:
            raise ValueError("expected one completion")
        return ModelResponse(choices[0].message.content.encode())
