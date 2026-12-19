import json
import socket
import subprocess
import sys
from pathlib import Path

from test_agent_access import Client
from test_agent_http import body, http
from test_agent_identity import USER, Rig

pytest_plugins = ("test_agent_access",)


def setup_profile(client: Client, rig: Rig, port: int, timeout: float = 5) -> Path:
    path = rig.path / "profile.json"
    path.write_text(
        json.dumps(
            {
                "profile_id": str(client.profile.id),
                "generation": client.profile.generation,
                "secrets": str(rig.client.root),
                "port": port,
                "timeout": timeout,
            }
        )
    )
    path.chmod(0o600)
    return path


def run(path: Path, data: bytes) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, "-m", "zaevis.interfaces.agent_cli", "--profile", str(path)],
        input=data,
        capture_output=True,
        timeout=15,
        check=False,
    )


def test_cli(client: Client, rig: Rig) -> None:
    client.allow(client.read)
    with http(client, rig) as web:
        assert web.base_url.port
        path = setup_profile(client, rig, web.base_url.port)
        ok = run(path, body(client))
        assert ok.returncode == 0 and not ok.stderr and json.loads(ok.stdout)["result"]["items"] == []
        invalid = run(path, body(client, "approve"))
        assert invalid.returncode == 2 and invalid.stderr == b"INVALID_REQUEST\n"
        client.api.identities.revoke(USER, client.runtime.scope.workspace_id, client.profile.id, 1)
        denied = run(path, body(client))
        assert denied.returncode == 3 and denied.stderr == b"UNAUTHENTICATED\n"
        for result in (ok, invalid, denied):
            assert client.key.value.encode() not in result.stdout + result.stderr
            assert len(result.stdout.splitlines()) == 1


def test_timeout(client: Client, rig: Rig) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        path = setup_profile(client, rig, sock.getsockname()[1], 0.1)
        result = run(path, body(client))
        assert result.returncode == 5 and json.loads(result.stdout)["retryable"]
        path.chmod(0o644)
        assert run(path, body(client)).returncode == 2
