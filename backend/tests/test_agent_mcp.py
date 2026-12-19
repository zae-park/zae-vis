import json
import socket
import subprocess
import sys
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from select import select
from typing import BinaryIO, cast

from test_agent_access import Client
from test_agent_cli import setup_profile
from test_agent_http import body, http
from test_agent_identity import Rig

pytest_plugins = ("test_agent_access",)


class Peer:
    def __init__(self, proc: subprocess.Popen[bytes]) -> None:
        self.input = cast(BinaryIO, proc.stdin)
        self.output = cast(BinaryIO, proc.stdout)

    def write(self, method: str, id: int | None = None, **params: object) -> None:
        msg = {"jsonrpc": "2.0", "method": method, "params": params, **({"id": id} if id is not None else {})}
        self.input.write(json.dumps(msg).encode() + b"\n")
        self.input.flush()

    def read(self) -> dict[str, object]:
        assert select([self.output], [], [], 8)[0]
        return json.loads(self.output.readline())

    def initialize(self, version: str) -> None:
        self.write(
            "initialize",
            1,
            protocolVersion=version,
            capabilities={},
            clientInfo={"name": "test", "version": "1"},
        )
        assert version in json.dumps(self.read())
        self.write("notifications/initialized")


@contextmanager
def peer(path: Path) -> Generator[Peer]:
    with subprocess.Popen(
        [sys.executable, "-m", "zaevis.interfaces.agent_mcp", "--profile", str(path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
    ) as proc:
        try:
            client = Peer(proc)
            yield client
            client.input.close()
            assert proc.wait(timeout=4) == 0
            assert proc.stderr and not proc.stderr.read()
        finally:
            if proc.poll() is None:
                proc.kill()


def test_tools(client: Client, rig: Rig) -> None:
    client.allow(client.read)
    with http(client, rig) as web:
        assert web.base_url.port
        with peer(setup_profile(client, rig, web.base_url.port)) as p:
            p.write("tools/list", 0)
            assert "error" in p.read()
            p.initialize("2025-06-18")
            p.write("tools/list", 2)
            tools = json.dumps(p.read())
            assert "zaevis_request" in tools and "shell" not in tools
            p.write("tools/call", 3, name="shell", arguments={})
            assert "error" in p.read()
            p.write("tools/call", 4, name="zaevis_request", arguments={"request_json": body(client).decode()})
            response = json.dumps(p.read())
            assert "items" in response and client.key.value not in response
            client.allow()
            p.write("tools/call", 5, name="zaevis_request", arguments={"request_json": body(client).decode()})
            assert "UNAVAILABLE" in json.dumps(p.read())


def test_cancel(client: Client, rig: Rig) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        sock.settimeout(5)
        with peer(setup_profile(client, rig, sock.getsockname()[1], 10)) as p:
            p.initialize("2025-11-25")
            p.write("tools/call", 2, name="zaevis_request", arguments={"request_json": body(client).decode()})
            conn, _ = sock.accept()
            with conn:
                p.write("notifications/cancelled", requestId=2)
                p.write("ping", 3)
                assert p.read()["id"] == 3
            assert not select([p.output], [], [], 0.5)[0]
            p.write("ping", 4)
            assert p.read()["id"] == 4
