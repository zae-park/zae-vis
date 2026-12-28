"""Explicit local operator exercise. Never collected by default or sent to a model."""

import json
import sys
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from test_agent_access import Client
from test_agent_identity import Rig
from test_p5_probe import rehearse

pytest_plugins = ("test_agent_access",)


def approve(message: str) -> None:
    print(message)
    if input("Review locally. Type YES to approve or stop: ") != "YES":
        raise RuntimeError("stopped")


def vectors(prompt: str) -> bytes:
    print("SYNTHETIC TASK ONLY")
    print(prompt)
    print(
        "End of task. Only request the named stage. Keep product evidence separately."
    )
    print(datetime.now(UTC).isoformat())
    line = input("Paste that product's single JSON array: ")
    if len(line) > 1024 or not line.isascii():
        raise ValueError("invalid vectors")
    data = json.dumps(json.loads(line), separators=(",", ":")).encode()
    if not data or any(c not in b"[],0123456789" for c in data):
        raise ValueError("numeric arrays only")
    approve(
        f"Commit {prompt[0]} vectors, SHA256 {sha256(data).hexdigest()} at {datetime.now(UTC).isoformat()}"
    )
    return data


def bridge(data: str) -> str | None:
    if (
        input(
            "Optional manual ChatGPT step. Type BRIDGE after consent, otherwise Enter: "
        )
        != "BRIDGE"
    ):
        return None
    print(
        "Return only the historical checkpoint UUID, its then-remaining filename, "
        "the CURRENT status and CURRENT revision on one line separated by single spaces."
    )
    print(data)
    return input("Paste the one-line reply: ")


def test_operator(tmp_path: Path, client: Client, rig: Rig) -> None:
    if not sys.stdin.isatty():
        raise RuntimeError("interactive terminal required")
    approve(
        "Disposable local rehearsal. No model or external transmission is performed by this tool."
    )
    rehearse(tmp_path, client, rig, vectors, approve=approve, bridge=bridge)
