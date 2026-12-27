"""Bounded, newline-delimited MCP stdio adapter for a single trusted profile."""

import json
import sys
from pathlib import Path
from threading import Lock, Thread
from typing import cast

from zaevis.interfaces.agent_cli import Settings, send
from zaevis.interfaces.agent_contract import SUPPORTED_VERSIONS, operation_names
from zaevis.interfaces.agent_secrets import IdentityDenied

type Message = dict[str, object]
type RequestId = int | str
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_LINE = 512 * 1024
TOOL: Message = {
    "name": "zaevis_request",
    "description": "Submit one zae-vis JSON request. Include version, workspace_id, operation and operation fields. Check get_capabilities for grant eligibility. Cancellation does not undo commits. "
    + " ".join(f"v{v} operations: {', '.join(operation_names(v))}." for v in SUPPORTED_VERSIONS),
    "inputSchema": {
        "type": "object",
        "properties": {"request_json": {"type": "string"}},
        "required": ["request_json"],
        "additionalProperties": False,
    },
}


def _unique(pairs: list[tuple[str, object]]) -> Message:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _object(value: object) -> Message:
    if not isinstance(value, dict):
        raise TypeError
    return cast(Message, value)


def _reply(
    uid: RequestId | None, *, result: Message | None = None, error: int | None = None
) -> None:
    fields = (
        {"error": {"code": error, "message": "Request rejected"}}
        if error
        else {"result": result}
    )
    line = json.dumps({"jsonrpc": "2.0", "id": uid, **fields})
    if len(line.encode()) + 1 > MAX_LINE:
        line = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": uid,
                "error": {"code": -32603, "message": "RESPONSE_TOO_LARGE"},
            }
        )
    if len(line.encode()) + 1 > MAX_LINE:
        line = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32603, "message": "RESPONSE_TOO_LARGE"},
            }
        )
    print(line, flush=True)


class Server:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.phase = "new"
        self.pending: dict[RequestId, bool] = {}
        self.running = 0
        self.lock = Lock()

    def _call(self, uid: RequestId, raw: bytes) -> None:
        response = send(self.settings, raw)
        with self.lock:
            self.running -= 1
            if self.pending.pop(uid, False):
                _reply(
                    uid,
                    result={
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(response, ensure_ascii=False),
                            }
                        ],
                        "isError": "code" in response,
                    },
                )

    def handle(self, line: bytes) -> None:
        with self.lock:
            try:
                msg = _object(json.loads(line.decode(), object_pairs_hook=_unique))
            except (TypeError, ValueError, RecursionError):
                _reply(None, error=-32700)
                return
            uid = msg.get("id")
            method = msg.get("method")
            if msg.get("jsonrpc") != "2.0" or not isinstance(method, str):
                _reply(None, error=-32600)
                return
            if "id" not in msg:
                if method == "notifications/initialized" and self.phase == "waiting":
                    self.phase = "ready"
                elif method == "notifications/cancelled":
                    try:
                        target = _object(msg.get("params")).get("requestId")
                        if (
                            isinstance(target, (int, str))
                            and not isinstance(target, bool)
                            and target in self.pending
                        ):
                            self.pending[target] = False
                    except (TypeError, ValueError):
                        pass
                return
            if (
                not isinstance(uid, (str, int))
                or isinstance(uid, bool)
                or uid in self.pending
            ):
                _reply(None, error=-32600)
                return
            try:
                params = _object(msg.get("params", {}))
                if method == "ping":
                    _reply(uid, result={})
                elif method == "initialize" and self.phase == "new":
                    version = params.get("protocolVersion")
                    if not isinstance(version, str):
                        raise ValueError
                    self.phase = "waiting"
                    _reply(
                        uid,
                        result={
                            "protocolVersion": version
                            if version in VERSIONS
                            else VERSIONS[0],
                            "capabilities": {"tools": {}},
                            "serverInfo": {"name": "zaevis", "version": "0.2.0"},
                        },
                    )
                elif self.phase != "ready":
                    _reply(uid, error=-32600)
                elif method == "tools/list":
                    _reply(uid, result={"tools": [TOOL]})
                elif method == "tools/call":
                    args = _object(params.get("arguments"))
                    raw = args.get("request_json")
                    if (
                        params.get("name") != TOOL["name"]
                        or set(args) != {"request_json"}
                        or not isinstance(raw, str)
                    ):
                        raise ValueError
                    data = raw.encode()
                    if self.running >= 8:
                        _reply(uid, error=-32000)
                        return
                    self.pending[uid] = True
                    self.running += 1
                    Thread(target=self._call, args=(uid, data), daemon=True).start()
                else:
                    _reply(uid, error=-32601)
            except (TypeError, ValueError):
                _reply(uid, error=-32602)


def main() -> int:
    try:
        if len(sys.argv) != 3 or sys.argv[1] != "--profile":
            raise IdentityDenied()
        server = Server(Settings.load(Path(sys.argv[2]).absolute()))
    except (ValueError, OSError, IdentityDenied):
        print("INVALID_PROFILE", file=sys.stderr)
        return 2
    while line := sys.stdin.buffer.readline(MAX_LINE + 1):
        if len(line) > MAX_LINE:
            return 2
        server.handle(line)
    with server.lock:
        server.pending.clear()
    return 0


if __name__ == "__main__":
    sys.exit(main())
