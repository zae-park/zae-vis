"""A local model server as an extraction provider (issue #7 B2). Reference implementation.

Talks the OpenAI-compatible Chat Completions API that Ollama, LM Studio, llama.cpp server and
vLLM expose, but only on this computer: the base URL must be a literal loopback address. Sending
text to a remote provider needs the data-transfer consent flow and is out of scope here.

Kept separate from adapters/providers/offline.py on purpose: the offline preview path
(infrastructure/llm_preview.OfflineFixture) still accepts in-memory providers only.

Boundaries:
- http.client, not urllib: no environment proxies, no redirects (3xx is an error).
- Bounded response size; strict shape for the fields we use, extra server fields ignored.
- finish_reason must be "stop": a cut-off ("length") answer is refused, not parsed.
- The request runs in a worker thread while the caller's checkpoint() is polled, so the
  extraction deadline and cancellation stop the wait; the connection is then closed.
"""

import ipaddress
import json
import socket
import threading
from dataclasses import dataclass, field
from http.client import HTTPConnection, HTTPException, HTTPResponse
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from zaevis.adapters.providers.offline import decode
from zaevis.ports.extraction import CheckCancellation
from zaevis.ports.llm import MAX_OUTPUT, ModelRequest, ModelResponse

MAX_ENVELOPE = 4 * MAX_OUTPUT  # the JSON envelope around at most MAX_OUTPUT of content
MAX_MODELS_BYTES = 256 * 1024
POLL_SECONDS = 0.05


class LocalModelError(RuntimeError):
    """A short code only; server bodies are never echoed (they may quote the input)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class LocalEndpoint:
    host: str  # a literal loopback IP
    port: int
    prefix: str  # path before /chat/completions, e.g. "/v1"

    @staticmethod
    def parse(base_url: str) -> "LocalEndpoint":
        """http://127.0.0.1:11434/v1 style. "localhost" maps to 127.0.0.1; other names are refused,
        because a hosts-file entry could point them elsewhere."""
        parts = urlsplit(base_url)
        if parts.scheme != "http" or parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("http://<loopback>:<port>/<path> required")
        host = parts.hostname or ""
        if host == "localhost":
            host = "127.0.0.1"
        try:
            address = ipaddress.ip_address(host)
        except ValueError as error:
            raise ValueError("loopback address required") from error
        if not address.is_loopback:
            raise ValueError("loopback address required")
        if parts.port is None:
            raise ValueError("port required")
        prefix = parts.path.rstrip("/")
        if (prefix and not prefix.startswith("/")) or ".." in prefix.split("/"):
            raise ValueError("bad path")
        return LocalEndpoint(str(address), parts.port, prefix)


class _Message(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)
    role: Literal["assistant"]
    content: str


class _Choice(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)
    index: int = Field(ge=0, le=0)
    finish_reason: str
    message: _Message


class _Completion(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)
    choices: list[_Choice]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)
    id: str = Field(min_length=1, max_length=256)


class _Models(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)
    data: list[_Model] = Field(max_length=512)


def _read(response: HTTPResponse, limit: int) -> bytes:
    length = response.getheader("Content-Length")
    if length is not None and (not length.isdigit() or int(length) > limit):
        raise LocalModelError("OVERSIZE")
    body = response.read(limit + 1)
    if len(body) > limit:
        raise LocalModelError("OVERSIZE")
    return body


@dataclass(slots=True)
class _Call:
    """One HTTP exchange on a worker thread; close() from the caller's thread aborts it."""

    endpoint: LocalEndpoint
    method: str
    path: str
    body: bytes | None
    timeout: float
    limit: int
    result: bytes | None = None
    error: BaseException | None = None
    done: threading.Event = field(default_factory=threading.Event)
    conn: HTTPConnection | None = None

    def run(self) -> None:
        try:
            self.conn = HTTPConnection(self.endpoint.host, self.endpoint.port, timeout=self.timeout)
            headers = {"Accept": "application/json"}
            if self.body is not None:
                headers["Content-Type"] = "application/json"
            self.conn.request(self.method, self.endpoint.prefix + self.path, body=self.body, headers=headers)
            response = self.conn.getresponse()
            if response.status != 200:
                raise LocalModelError("HTTP_" + str(response.status))
            kind = (response.getheader("Content-Type") or "").split(";")[0].strip()
            if kind != "application/json":
                raise LocalModelError("NOT_JSON")
            self.result = _read(response, self.limit)
        except LocalModelError as error:
            self.error = error
        except (OSError, HTTPException) as error:  # socket timeouts are OSError (TimeoutError)
            self.error = LocalModelError("UNAVAILABLE")
            self.error.__cause__ = error
        finally:
            self.close()
            self.done.set()

    def close(self) -> None:
        conn = self.conn
        if conn is not None:
            sock = conn.sock
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            conn.close()


def _exchange(call: _Call, checkpoint: CheckCancellation) -> bytes:
    worker = threading.Thread(target=call.run, name="zaevis-local-model", daemon=True)
    worker.start()
    try:
        while not call.done.wait(POLL_SECONDS):
            checkpoint()
        checkpoint()
    except BaseException:
        call.close()  # cancelled or past the deadline: stop waiting for the server
        raise
    if call.error is not None:
        raise call.error
    assert call.result is not None
    return call.result


@dataclass(frozen=True, slots=True)
class LocalModelProvider:
    """Provider (ports/llm.py) backed by a loopback OpenAI-compatible server."""

    endpoint: LocalEndpoint
    model: str
    timeout_seconds: float = 60.0
    temperature: float = 0.0

    def __post_init__(self) -> None:
        if not self.model.strip() or len(self.model) > 256:
            raise ValueError("model required")
        if not 0 < self.timeout_seconds <= 300:
            raise ValueError("timeout out of range")

    @property
    def name(self) -> str:
        return f"local:{self.model}"

    def payload(self, request: ModelRequest) -> bytes:
        return json.dumps(
            {
                "model": self.model,
                "stream": False,
                "temperature": self.temperature,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": request.instruction},
                    {"role": "user", "content": request.text},
                ],
            },
            ensure_ascii=False,
        ).encode()

    def complete(self, request: ModelRequest, checkpoint: CheckCancellation) -> ModelResponse:
        checkpoint()
        raw = _exchange(
            _Call(self.endpoint, "POST", "/chat/completions", self.payload(request), self.timeout_seconds, MAX_ENVELOPE),
            checkpoint,
        )
        try:
            choices = _Completion.model_validate(decode(raw)).choices
        except (ValueError, ValidationError, UnicodeError) as error:
            raise LocalModelError("INVALID_RESPONSE") from error
        if len(choices) != 1:
            raise LocalModelError("INVALID_RESPONSE")
        if choices[0].finish_reason != "stop":
            raise LocalModelError("TRUNCATED")
        content = choices[0].message.content.encode()
        if len(content) > MAX_OUTPUT:
            raise LocalModelError("OVERSIZE")
        return ModelResponse(content)


def list_models(endpoint: LocalEndpoint, checkpoint: CheckCancellation, timeout_seconds: float = 5.0) -> tuple[str, ...]:
    """Model names the server offers (GET /models), for a settings screen to choose from."""
    raw = _exchange(_Call(endpoint, "GET", "/models", None, timeout_seconds, MAX_MODELS_BYTES), checkpoint)
    try:
        return tuple(m.id for m in _Models.model_validate(decode(raw)).data)
    except (ValueError, ValidationError, UnicodeError) as error:
        raise LocalModelError("INVALID_RESPONSE") from error
