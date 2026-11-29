import sqlite3
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from zaevis.domain.core import Scope, new_id
from zaevis.domain.evidence import Artifact, ArtifactVersion, Event, SourceRef
from zaevis.infrastructure.evidence import SQLiteEvidenceRepository
from zaevis.infrastructure.sqlite import MIGRATIONS, migrate, transaction
from zaevis.ports.evidence import EventConflict, EvidenceRepository

_HASH = "a" * 64
_OTHER_HASH = "b" * 64


@pytest.fixture
def database(tmp_path: Path) -> tuple[Path, Scope, Scope, Scope]:
    path = tmp_path / "evidence.db"
    migrate(path, MIGRATIONS[:2])
    workspace = Scope(new_id())
    project = Scope(workspace.workspace_id, new_id())
    other = Scope(new_id())
    with transaction(path) as connection:
        connection.executemany("INSERT INTO workspace VALUES (?, ?, 1)", (
            (str(workspace.workspace_id), "Synthetic A"),
            (str(other.workspace_id), "Synthetic B"),
        ))
        connection.execute("INSERT INTO project VALUES (?, ?, ?)", (
            str(project.workspace_id), str(project.project_id), "Synthetic project",
        ))
    assert migrate(path) == len(MIGRATIONS)
    return path, workspace, project, other


def _event(scope: Scope) -> Event:
    now = datetime.now(UTC)
    return Event(new_id(), scope, "source-1", "event-1", "record", now, now, "blob:abc", _HASH)


def test_ingest_is_idempotent_and_private(database: tuple[Path, Scope, Scope, Scope]) -> None:
    path, workspace, project, other = database
    repository: EvidenceRepository = SQLiteEvidenceRepository(path)
    source = _event(project)
    assert repository.ingest_event(source) == source
    replay = replace(source, id=new_id(), payload_ref="another-ref")
    assert SQLiteEvidenceRepository(path).ingest_event(replay) == source
    assert repository.get_event(replay.id, project) is None
    assert repository.get_event(source.id, workspace) is None
    with pytest.raises(EventConflict):
        repository.ingest_event(replace(replay, payload_hash=_OTHER_HASH))
    with pytest.raises(PermissionError):
        repository.ingest_event(replace(replay, scope=workspace))
    independent = replace(replay, scope=other)
    assert repository.ingest_event(independent) == independent
    with transaction(path) as connection:
        for sql in (
            "UPDATE event SET payload_hash = ? WHERE id = ?",
            "DELETE FROM event WHERE payload_hash = ? AND id = ?",
            "INSERT OR REPLACE INTO event SELECT * FROM event WHERE payload_hash = ? AND id = ?",
        ):
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(sql, (_HASH, str(source.id)))
    assert repository.get_event(source.id, project) == source


def test_parent_entities_are_checked(database: tuple[Path, Scope, Scope, Scope]) -> None:
    path, workspace, project, other = database
    repository = SQLiteEvidenceRepository(path)
    for scope in (Scope(new_id()), Scope(other.workspace_id, project.project_id)):
        with pytest.raises(ValueError, match="missing evidence scope parent"):
            repository.ingest_event(_event(scope))
        with pytest.raises(ValueError, match="missing evidence scope parent"):
            repository.create_artifact(Artifact(new_id(), scope))
    task = Scope(project.workspace_id, project.project_id, new_id())
    assert workspace.contains(task)
    with pytest.raises(ValueError, match="requires the task repository"):
        repository.ingest_event(_event(task))


def test_provenance_is_scoped_and_sealed(database: tuple[Path, Scope, Scope, Scope]) -> None:
    path, workspace, project, other = database
    repository = SQLiteEvidenceRepository(path)
    source = repository.ingest_event(_event(workspace))
    event_ref = SourceRef("line:1", _HASH, event_id=source.id)
    repository.validate_source(event_ref, project)
    with pytest.raises(PermissionError):
        repository.validate_source(event_ref, other)
    with pytest.raises(ValueError, match="does not exist"):
        repository.validate_source(replace(event_ref, event_id=new_id()), workspace)
    for event_id, version_id in ((None, None), (source.id, new_id())):
        with pytest.raises(ValueError, match="exactly one"):
            SourceRef("line:1", _HASH, event_id, version_id)

    artifact = Artifact(new_id(), project)
    repository.create_artifact(artifact)
    assert repository.get_artifact(artifact.id, project) == artifact
    assert repository.get_artifact(artifact.id, other) is None
    first = ArtifactVersion(new_id(), artifact.id, _HASH, "text/plain", "blob:v1", (event_ref,))
    repository.append_version(first, project)
    prior = SourceRef("whole", _HASH, artifact_version_id=first.id)
    second = replace(first, id=new_id(), digest=_OTHER_HASH, storage_ref="blob:v2", provenance=(prior,))
    repository.append_version(second, project)
    reopened = SQLiteEvidenceRepository(path)
    assert reopened.get_version(first.id, project) == first
    assert reopened.get_version(second.id, project) == second
    assert reopened.get_version(first.id, workspace) is None
    with pytest.raises(PermissionError):
        repository.validate_source(prior, workspace)
    with pytest.raises(PermissionError):
        repository.append_version(replace(second, id=new_id()), workspace)
    with pytest.raises(sqlite3.IntegrityError):
        repository.append_version(replace(first, digest=_OTHER_HASH, provenance=()), project)
    with transaction(path) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="immutable evidence"):
            connection.execute("UPDATE artifact_version SET digest = ?", (_OTHER_HASH,))
        with pytest.raises(sqlite3.IntegrityError, match="provenance sealed"):
            connection.execute(
                "INSERT INTO artifact_version_source VALUES (?, 4, 'whole', ?, ?, NULL)",
                (str(first.id), _HASH, str(source.id)),
            )
    assert reopened.get_version(first.id, project) == first


def test_invalid_provenance_rolls_back_all_rows(database: tuple[Path, Scope, Scope, Scope]) -> None:
    path, workspace, _, other = database
    repository = SQLiteEvidenceRepository(path)
    artifact = Artifact(new_id(), workspace)
    repository.create_artifact(artifact)
    local = repository.ingest_event(_event(workspace))
    foreign = repository.ingest_event(_event(other))
    good = SourceRef("whole", _HASH, event_id=local.id)
    bad = replace(good, event_id=foreign.id)
    version = ArtifactVersion(new_id(), artifact.id, _HASH, "text/plain", "blob:v1", (good, bad))
    with pytest.raises(PermissionError):
        repository.append_version(version, workspace)
    assert repository.get_version(version.id, workspace) is None
    with transaction(path) as connection:
        assert connection.execute("SELECT * FROM artifact_version_source").fetchall() == []
    repository.append_version(replace(version, provenance=(good,)), workspace)
    assert repository.get_version(version.id, workspace) is not None


def test_db_checks_provenance_shape_and_scope(database: tuple[Path, Scope, Scope, Scope]) -> None:
    path, workspace, _, other = database
    repository = SQLiteEvidenceRepository(path)
    artifact = Artifact(new_id(), workspace)
    repository.create_artifact(artifact)
    source = repository.ingest_event(_event(other))
    version_id = str(new_id())
    with (
        pytest.raises(sqlite3.IntegrityError, match="outside artifact scope"),
        transaction(path) as connection,
    ):
        with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
            connection.execute(
                "INSERT INTO artifact_version_source VALUES (?, 0, 'whole', ?, NULL, NULL)",
                (version_id, _HASH),
            )
        connection.execute(
            "INSERT INTO artifact_version_source VALUES (?, 0, 'whole', ?, ?, NULL)",
            (version_id, _HASH, str(source.id)),
        )
        connection.execute("INSERT INTO artifact_version VALUES (?, ?, ?, ?, ?)", (
            version_id, str(artifact.id), _HASH, "text/plain", "blob:forbidden",
        ))
    with transaction(path) as connection:
        assert connection.execute("SELECT * FROM artifact_version_source").fetchall() == []
