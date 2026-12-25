import os
from dataclasses import replace
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from test_agent_access import Client
from test_context_access import DENIED, allow, read
from test_extraction import Runtime

from zaevis.domain.core import Scope
from zaevis.domain.evidence import SourceDisposition, SourceTarget
from zaevis.domain.work import AcceptanceCriterion, Result, TaskDetails
from zaevis.infrastructure.managed_files import managed_path

pytest_plugins = ("test_agent_access",)


def details(version: UUID | None) -> TaskDetails:
    assert isinstance(version, UUID)
    return TaskDetails(
        "문서 검토",
        criteria=(AcceptanceCriterion("review", "표 확인", Result.PASSED, (version,)),),
    )


def test_changed_context(client: Client) -> None:
    allow(client)
    r = client.runtime
    origin = r.event(b"report")
    proof = r.artifact(origin, b'{"count":5}')
    t = Scope(r.scope.workspace_id, r.scope.project_id, uuid4())
    r.commands.create_task(r.user, "task", t, details(proof.artifact_version_id))
    assert read(client, t) != DENIED
    (r.root / managed_path(origin.observed_hash)).write_bytes(b"xxxxxx")
    assert read(client, t) == DENIED


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "same-size",
        "range",
        "locator",
        "external",
        "redacted",
        "retracted",
        "corrected",
        "link",
    ],
)
def test_invalid_provenance(runtime: Runtime, case: str) -> None:
    r = runtime
    data = b"report"
    origin = r.event(data, managed=case != "external", protected=case == "redacted")
    path = r.root / managed_path(origin.observed_hash)
    if case == "range":
        origin = replace(origin, locator="bytes:0:2")
    if case == "locator":
        origin = replace(origin, locator="url")
    proof = r.artifact(origin, b"table")
    if case == "missing":
        path.unlink()
    if case == "same-size":
        path.write_bytes(b"xxxxxx")
    if case == "retracted":
        r.retract(origin)
    if case == "corrected":
        other = r.event(b"revised")
        r.commands.change_source(
            r.user,
            "correct",
            r.scope,
            SourceDisposition(
                SourceTarget.from_ref(origin), SourceTarget.from_ref(other)
            ),
        )
    if case == "link":
        if os.name != "posix":
            pytest.skip("POSIX link")
        path.symlink_to(path.rename(r.root / "outside"))
    t = Scope(r.scope.workspace_id, r.scope.project_id, uuid4())
    with pytest.raises(PermissionError):
        r.commands.create_task(r.user, "task", t, details(proof.artifact_version_id))


def test_large_range_and_depth(runtime: Runtime) -> None:
    r = runtime
    block = 1024 * 1024
    data = b"a" * (block - 1) + b"xyz"
    origin = r.event(data)
    source = replace(
        origin,
        locator=f"bytes:{block - 1}:{block + 1}",
        observed_hash=sha256(b"xy").hexdigest(),
    )
    for i in range(32):
        source = r.artifact(source, str(i).encode())
        if i >= 30:
            t = Scope(r.scope.workspace_id, r.scope.project_id, uuid4())
            if i == 30:
                r.commands.create_task(
                    r.user, "depth", t, details(source.artifact_version_id)
                )
            else:
                with pytest.raises(PermissionError):
                    r.commands.create_task(
                        r.user, "deep", t, details(source.artifact_version_id)
                    )
