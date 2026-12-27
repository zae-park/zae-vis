"""Bounded observations with legacy READ alone and no task approval."""

import base64
import os
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Event
from typing import BinaryIO
from uuid import uuid4

import pytest
from test_agent_access import Client
from test_agent_identity import USER
from test_task_adapter import DENIED, Case, dump
from test_task_progress import LARGE, proof, read

from zaevis.domain.evidence import (
    Artifact,
    ArtifactVersion,
    SourceDisposition,
    SourceTarget,
)
from zaevis.infrastructure import current_evidence as current
from zaevis.infrastructure.backup import BackupService
from zaevis.infrastructure.managed_files import ManagedFiles, managed_path
from zaevis.infrastructure.sqlite import transaction
from zaevis.interfaces.agent_result_v12 import Evidence
from zaevis.interfaces.task_adapter_v12 import TaskAdapter

pytest_plugins = ("test_agent_access",)


@pytest.fixture
def reader(client: Client) -> Case:
    x = Case(client)
    client.allow(x.read)
    assert not x.snapshot().tasks
    return x


@pytest.mark.parametrize("length", [0, 65535, 65536, 65537, 2**20 + 17])
def test_limits(reader: Case, length: int) -> None:
    x = reader
    data = (bytes(range(256)) * (length // 256 + 1))[:length]
    version = proof(x, data)
    digest = sha256(data).hexdigest()
    before = dump(x.path)
    meta = read(x, version)
    assert isinstance(meta, Evidence) and meta.content_base64 is None
    assert meta.artifact_version_id == version and meta.byte_length == length
    assert (
        meta.media_type == "text/plain"
        and meta.locator == "whole"
        and meta.observed_hash == meta.digest == digest
    )
    value = read(x, version, mode="content", observed_hash=digest)
    if length > 65536:
        assert value == LARGE
    else:
        assert (
            isinstance(value, Evidence)
            and value.content_base64 == base64.b64encode(data).decode()
        )
    if length > 2**20:
        start = 2**20 - 10
        part = read(x, version, locator=f"bytes:{start}:{length}", mode="content")
        assert (
            isinstance(part, Evidence)
            and part.byte_length == 27
            and part.digest == digest
        )
        assert part.observed_hash == sha256(data[start:]).hexdigest()
        assert part.content_base64 == base64.b64encode(data[start:]).decode()
        assert read(x, version, locator="bytes:0:65537", mode="content") == LARGE
    assert read(x, version, observed_hash="0" * 64, mode="content") == DENIED
    assert dump(x.path) == before


def test_restrictions(reader: Case) -> None:
    x = reader
    r = x.c.runtime
    ref = proof(x)
    foreign = replace(r, scope=r.other)
    other = foreign.artifact(foreign.event(b"data"), b"content").artifact_version_id
    assert other
    before = dump(x.path)
    for locator in (
        "bytes:0:0",
        "bytes:1:0",
        "bytes:01:2",
        "bytes:0:10000000",
        "bytes:0:12",
        "bytes:-1:2",
        "file:///tmp",
    ):
        assert read(x, ref, locator=locator) == DENIED
    for name in ("workspace_id", "project_id", "task_id", "actor_id", "path"):
        assert read(x, ref, **{name: str(uuid4())}) == DENIED
    assert read(x, other) == read(x, uuid4()) == DENIED
    x.c.allow(x.c.read)
    assert read(x, ref) == DENIED
    x.c.allow(replace(x.read, expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    assert read(x, ref) == DENIED
    x.c.allow(x.read)
    x.ids.rotate(USER, x.w, x.p.id, 1)
    assert read(x, ref) == DENIED and dump(x.path) == before


@pytest.mark.parametrize(
    "case",
    [
        "withdraw",
        "correct",
        "redact",
        "external",
        "bad_hash",
        "missing",
        "outside",
        "symlink",
    ],
)
def test_hidden(reader: Case, case: str) -> None:
    x = reader
    r = x.c.runtime
    event = r.event(b"event", protected=case == "redact", managed=case != "external")
    if case == "bad_hash":
        event = replace(event, observed_hash="0" * 64)
    data = b"a" * 70000
    ref = r.artifact(event, data)
    assert ref.artifact_version_id
    path = r.root / managed_path(ref.observed_hash)
    if case == "withdraw":
        r.retract(event)
    elif case == "correct":
        r.commands.change_source(
            r.user,
            "correct",
            r.scope,
            SourceDisposition(
                SourceTarget.from_ref(event),
                SourceTarget.from_ref(r.event(b"replacement")),
            ),
        )
    elif case == "missing":
        path.unlink()
    elif case == "outside":
        path.write_bytes(data[:-1] + b"b")
    elif case == "symlink":
        if os.name != "posix":
            pytest.skip("POSIX symlink fixture")
        original = path.with_suffix(".original")
        path.rename(original)
        path.symlink_to(original)
    before = dump(x.path)
    assert read(x, ref.artifact_version_id, mode="content") == DENIED
    assert (
        read(x, ref.artifact_version_id, locator="bytes:0:1", mode="content") == DENIED
    )
    assert dump(x.path) == before


def test_one_descriptor(reader: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    x = reader
    data = b"observed"
    version = proof(x, data)
    relative = managed_path(sha256(data).hexdigest())
    original = current.open_relative
    opens: list[str] = []

    @contextmanager
    def change(root: Path, name: str) -> Generator[BinaryIO]:
        with original(root, name) as stream:
            yield stream
        if name == relative:
            opens.append(name)
            (root / name).write_bytes(b"replaced")

    monkeypatch.setattr(current, "open_relative", change)
    value = read(x, version, mode="content")
    assert opens == [relative] and isinstance(value, Evidence)
    assert value.content_base64 == base64.b64encode(data).decode()
    assert value.observed_hash == sha256(data).hexdigest()
    assert read(x, version) == DENIED


def test_oversized_metadata(reader: Case) -> None:
    x = reader
    r = x.c.runtime
    data = b"small"
    digest = sha256(data).hexdigest()
    artifact = Artifact(uuid4(), r.scope)
    r.commands.create_artifact(r.user, "large", artifact)
    item = ArtifactVersion(
        uuid4(),
        artifact.id,
        digest,
        "가" * 350000,
        ManagedFiles(r.root).publish(BytesIO(data), digest),
    )
    r.commands.append_artifact(r.user, "version", r.scope, item)
    assert read(x, item.id) == LARGE


def test_depth_and_count(reader: Case) -> None:
    r = reader.c.runtime
    source = r.event(b"zero")
    for i in range(32):
        source = r.artifact(source, str(i).encode())
        assert source.artifact_version_id
        if i == 30:
            assert isinstance(read(reader, source.artifact_version_id), Evidence)
        if i == 31:
            assert read(reader, source.artifact_version_id) == DENIED
    root = r.event(b"multiple")
    data = b"fanout"
    digest = sha256(data).hexdigest()
    artifact = Artifact(uuid4(), r.scope)
    r.commands.create_artifact(r.user, "fanout", artifact)
    item = ArtifactVersion(
        uuid4(),
        artifact.id,
        digest,
        "text/plain",
        ManagedFiles(r.root).publish(BytesIO(data), digest),
        (root,) * 256,
    )
    r.commands.append_artifact(r.user, "many", r.scope, item)
    assert read(reader, item.id) == DENIED


def test_restore(reader: Case, tmp_path_factory: pytest.TempPathFactory) -> None:
    x = reader
    ref = proof(x)
    root = x.path.parent
    destinations = tmp_path_factory.mktemp("evidence_restore")
    backup, copy = destinations / "backup", destinations / "restored"
    service = BackupService(root)
    service.backup(backup)
    service.restore(backup, copy)
    x.api = TaskAdapter(copy / x.path.name, x.ids)
    assert read(x, ref) == DENIED


def test_wait_for_revocation(reader: Case) -> None:
    x = reader
    version = proof(x)
    entered = Event()

    def run() -> object:
        entered.set()
        return read(x, version)

    with ThreadPoolExecutor(1) as pool:
        with transaction(x.path):
            pending = pool.submit(run)
            assert entered.wait(2)
            x.c.allow()
        assert pending.result() == DENIED
