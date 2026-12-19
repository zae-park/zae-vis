import hashlib
import json
import sqlite3
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import cast
from uuid import UUID

import pytest
from test_agent_access import Client

from zaevis.application.commands import CommandService
from zaevis.domain.command import Outcome
from zaevis.domain.core import Action, Actor, ActorKind, Grant, Scope, new_id
from zaevis.domain.evidence import (
    Artifact,
    ArtifactVersion,
    Event,
    SourceDisposition,
    SourceInactive,
    SourceRef,
    SourceTarget,
)
from zaevis.domain.registry import BUILTIN_TYPES, Registry
from zaevis.domain.work import ProjectState
from zaevis.infrastructure.backup import BackupService
from zaevis.infrastructure.command import SQLiteCommandExecutor, SQLiteOutbox
from zaevis.infrastructure.managed_files import DATABASE_FILE, ManagedFiles
from zaevis.infrastructure.manual_package import ManualPackageService
from zaevis.infrastructure.schema import JsonSchemaValidator
from zaevis.infrastructure.settings import DIRECTORY_ROLE, initialize_runtime
from zaevis.infrastructure.sqlite import migrate, transaction
from zaevis.ports.workspace import Workspace

pytest_plugins = ("test_agent_access",)

_NOW = datetime(2026, 11, 30, tzinfo=UTC)


@dataclass
class System:
    root: Path
    scope: Scope
    user: Actor
    executor: SQLiteCommandExecutor
    package: ManualPackageService
    source_event: UUID
    version: UUID
    grants: dict[UUID, tuple[Grant, ...]]


def _system(root: Path, *, populate: bool = True) -> System:
    root.mkdir()
    path = root / DATABASE_FILE
    initialize_runtime(path)
    scope = Scope(new_id())
    user = Actor(new_id(), scope.workspace_id, ActorKind.USER)
    grants = {user.id: tuple(Grant(user.id, scope, action) for action in (
        Action.WRITE, Action.READ, Action.IMPORT_PACKAGE,
    ))}

    def load(_: sqlite3.Connection, actor: Actor) -> tuple[Grant, ...]:
        return grants.get(actor.id, ())

    executor = SQLiteCommandExecutor(path, Registry(JsonSchemaValidator(), BUILTIN_TYPES), load, clock=lambda: _NOW)
    commands = CommandService(executor)
    commands.create_workspace(user, "init", Workspace(scope.workspace_id, "Synthetic"))
    source_event, version = new_id(), new_id()
    if populate:
        content = b"Synthetic file"
        digest = hashlib.sha256(content).hexdigest()
        ref = ManagedFiles(root).publish(BytesIO(content), digest)
        source_event = commands.ingest_event(user, "event", Event(
            new_id(), scope, "synthetic", "demo", "note", _NOW, _NOW, ref, digest,
        )).result.target_id
        artifact = Artifact(new_id(), scope)
        commands.create_artifact(user, "artifact", artifact)
        commands.append_artifact(user, "version", scope, ArtifactVersion(
            version, artifact.id, digest, "text/plain", ref,
            (SourceRef("sample", digest, event_id=source_event),),
        ))
    return System(root, scope, user, executor, ManualPackageService(root, executor), source_event, version, grants)


def test_runtime_rejects_unregistered_backup_and_incomplete_directories(tmp_path: Path) -> None:
    base = tmp_path.resolve()
    root = base / "unregistered"
    root.mkdir()
    db = root / DATABASE_FILE
    migrate(db)
    with pytest.raises(PermissionError, match="not registered"):
        SQLiteOutbox(db)
    initialize_runtime(db, adopt=True)
    SQLiteOutbox(db)
    backup = base / "backup"
    BackupService(root).backup(backup)
    with pytest.raises(PermissionError, match="backup"):
        SQLiteOutbox(backup / DATABASE_FILE)
    with pytest.raises(PermissionError, match="backup"):
        initialize_runtime(backup / DATABASE_FILE, adopt=True)
    incomplete = base / "broken"
    incomplete.mkdir()
    (incomplete / DIRECTORY_ROLE).write_text("restore-isolated.json", encoding="utf-8")
    (incomplete / DATABASE_FILE).write_bytes((root / DATABASE_FILE).read_bytes())
    with pytest.raises(PermissionError, match="backup"):
        SQLiteOutbox(incomplete / DATABASE_FILE)


def test_selected_package_roundtrip_and_atomic_retry(tmp_path: Path) -> None:
    base = tmp_path.resolve()
    source, target = _system(base / "source"), _system(base / "target", populate=False)
    directory = base / "package"
    exported = source.package.export(source.user, source.scope, directory,
                                     events=(source.source_event,), versions=(source.version,))
    assert exported.authenticity == "unsigned" and exported.created_by == source.user.id
    assert len(exported.events) == len(exported.versions) == len(exported.files) == 1
    assert target.package.inspect(directory) == exported
    dry = target.package.dry_run(target.user, target.scope, directory)
    assert dry.status == "ready" and dry.target.value() == target.scope
    with pytest.raises(ValueError, match="explicit approval"):
        target.package.apply(target.user, target.scope, directory, "request", "incorrect")
    agent = replace(target.user, kind=ActorKind.AGENT)
    with pytest.raises(PermissionError):
        target.package.apply(agent, target.scope, directory, "request", dry.plan_hash)
    with transaction(target.root / DATABASE_FILE) as connection:
        connection.execute("""
            CREATE TRIGGER package_fail BEFORE INSERT ON command_audit WHEN NEW.operation = 'package.import'
            BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END
        """)
    with pytest.raises(sqlite3.IntegrityError, match="synthetic failure"):
        target.package.apply(target.user, target.scope, directory, "request", dry.plan_hash)
    with transaction(target.root / DATABASE_FILE) as connection:
        assert connection.execute("SELECT count(*) FROM event").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM artifact_version").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM command_receipt WHERE operation = 'package.import'").fetchone() == (0,)
        connection.execute("DROP TRIGGER package_fail")
    result = target.package.apply(target.user, target.scope, directory, "request", dry.plan_hash)
    assert target.package.apply(target.user, target.scope, directory, "request", dry.plan_hash) == result
    assert target.package.dry_run(target.user, target.scope, directory).status == "duplicate"
    assert target.package.apply(target.user, target.scope, directory, "again", dry.plan_hash).result.outcome == Outcome.REPLAYED
    with transaction(target.root / DATABASE_FILE) as connection:
        assert connection.execute("SELECT count(*) FROM event").fetchone() == (2,)
        assert connection.execute("SELECT count(*) FROM artifact_version_source").fetchone() == (1,)
        assert connection.execute("SELECT count(*) FROM knowledge_decision").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM work_task").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM outbox_event WHERE event_type = 'package.import'").fetchone() == (1,)


@pytest.mark.parametrize("corruption", ["path", "digest", "grant", "approval", "schema", "source"])
def test_package_inspection_rejects_tampering(tmp_path: Path, corruption: str) -> None:
    base = tmp_path.resolve()
    source = _system(base / "source")
    directory = base / "package"
    manifest = source.package.export(source.user, source.scope, directory,
                                     events=(source.source_event,), versions=(source.version,))
    path = directory / "package.json"
    data = cast(dict[str, object], json.loads(path.read_text(encoding="utf-8")))
    if corruption == "path":
        files = cast(list[dict[str, object]], data["files"])
        files[0]["path"] = "../canonical.sqlite3"
    elif corruption == "grant":
        data["grants"] = [{"action": "write"}]
    elif corruption == "approval":
        data["approved"] = True
    elif corruption == "schema":
        data["schema_version"] = 2
    elif corruption == "source":
        versions = cast(list[dict[str, list[dict[str, str]]]], data["versions"])
        versions[0]["sources"][0]["event_id"] = str(new_id())
    else:
        (directory / manifest.files[0].path).write_bytes(b"corrupted")
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        source.package.inspect(directory)


def test_package_cannot_export_unreadable_scope_or_provenance(tmp_path: Path) -> None:
    base = tmp_path.resolve()
    source = _system(base / "source")
    project = Scope(source.scope.workspace_id, new_id())
    commands = CommandService(source.executor)
    commands.create_project(source.user, "project", ProjectState(project, "Synthetic"))
    managed_event = source.executor.read(source.user, source.scope, lambda session: session.evidence.get_event(
        source.source_event, source.scope,
    ))
    assert managed_event is not None
    artifact = Artifact(new_id(), project)
    commands.create_artifact(source.user, "project-artifact", artifact)
    version = ArtifactVersion(new_id(), artifact.id, managed_event.payload_hash, "text/plain", managed_event.payload_ref,
                              (SourceRef("whole", managed_event.payload_hash, event_id=managed_event.id),))
    commands.append_artifact(source.user, "project-version", project, version)
    limited = Actor(new_id(), source.scope.workspace_id, ActorKind.USER)
    source.grants[limited.id] = (Grant(limited.id, project, Action.READ),)
    with pytest.raises(PermissionError):
        source.package.export(limited, source.scope, base / "denied", events=(source.source_event,))
    with pytest.raises(PermissionError):
        source.package.export(limited, project, base / "denied", versions=(version.id,))
    assert not (base / "denied").exists()


def test_package_excludes_events_with_redaction_and_direct_source_versions(tmp_path: Path) -> None:
    base = tmp_path.resolve()
    source = _system(base / "source")
    commands = CommandService(source.executor)
    raw = b"synthetic redaction example"
    digest = hashlib.sha256(raw).hexdigest()
    ref = ManagedFiles(source.root).publish(BytesIO(raw), digest)
    event = commands.ingest_event(source.user, "protected-event", Event(
        new_id(), source.scope, "synthetic", "redacted", "note", _NOW, _NOW, ref, digest,
        "review-required",
    )).result.target_id
    artifact = Artifact(new_id(), source.scope)
    commands.create_artifact(source.user, "protected-artifact", artifact)
    version = ArtifactVersion(new_id(), artifact.id, digest, "text/plain", ref,
                              (SourceRef("whole", digest, event_id=event),))
    commands.append_artifact(source.user, "protected-version", source.scope, version)
    manifest = source.package.export(source.user, source.scope, base / "selected",
                                     events=(event, source.source_event), versions=(version.id,))
    assert [entry.id for entry in manifest.events] == [source.source_event]
    assert not manifest.versions
    assert {entry.id: entry.reason for entry in manifest.exclusions} == {
        event: "redaction_unsupported", version.id: "redaction_unsupported",
    }
    assert all(file.sha256 != digest for file in manifest.files)


def test_inactive_evidence_cannot_be_transferred_as_fresh_evidence(tmp_path: Path) -> None:
    source = _system(tmp_path.resolve() / "source")
    source.grants[source.user.id] += (Grant(source.user.id, source.scope, Action.MANAGE_EVIDENCE),)
    event = SourceTarget(event_id=source.source_event)
    version = SourceTarget(artifact_version_id=source.version)
    commands = CommandService(source.executor)
    with pytest.raises(SourceInactive, match="replacement"):
        commands.change_source(source.user, "correct", source.scope, SourceDisposition(event, version))
    commands.change_source(source.user, "retract", source.scope, SourceDisposition(event))
    for events, versions in (((source.source_event,), ()), ((), (source.version,))):
        with pytest.raises(SourceInactive, match="transfer"):
            source.package.export(source.user, source.scope, tmp_path / "package",
                                  events=events, versions=versions)
    decision = commands.change_source(source.user, "retire-version", source.scope, SourceDisposition(version))
    assert decision.result.target_id == source.version
    assert not (tmp_path / "package").exists()


def test_hidden_grandparent_cannot_be_classified(tmp_path: Path) -> None:
    source = _system(tmp_path.resolve() / "source")
    project = Scope(source.scope.workspace_id, new_id())
    commands = CommandService(source.executor)
    commands.create_project(source.user, "project", ProjectState(project, "Synthetic"))
    ref = SourceRef("whole", "a" * 64, event_id=source.source_event)
    for index in range(2):
        artifact = Artifact(new_id(), project)
        commands.create_artifact(source.user, f"create-{index}", artifact)
        version = ArtifactVersion(new_id(), artifact.id, "a" * 64, "text/plain", "external", (ref,))
        commands.append_artifact(source.user, f"append-{index}", project, version)
        ref = SourceRef("whole", version.digest, artifact_version_id=version.id)
    limited = Actor(new_id(), project.workspace_id, ActorKind.USER)
    source.grants[limited.id] = (Grant(limited.id, project, Action.READ),)
    assert ref.artifact_version_id
    with pytest.raises(PermissionError):
        source.package.export(limited, project, tmp_path / "denied", versions=(ref.artifact_version_id,))
    assert not (tmp_path / "denied").exists()


def test_agent_proposes_only_after_user_import(client: Client) -> None:
    runtime = client.runtime
    source = _system(runtime.root.parent / (str(new_id()) + "-source"))
    directory = runtime.root.parent / str(new_id())
    manifest = source.package.export(source.user, source.scope, directory, events=(source.source_event,))
    package = ManualPackageService(runtime.root, runtime.executor)
    assert package.inspect(directory) == manifest
    runtime.grants.append(Grant(runtime.user.id, runtime.scope, Action.IMPORT_PACKAGE))
    dry = package.dry_run(runtime.user, runtime.scope, directory)
    client.allow(client.read, client.propose)
    before = client.state()
    with pytest.raises(PermissionError):
        package.apply(client.profile.actor, runtime.scope, directory, "deny", dry.plan_hash)
    assert client.state() == before
    receipt = package.apply(runtime.user, runtime.scope, directory, "apply", dry.plan_hash)
    assert package.apply(runtime.user, runtime.scope, directory, "apply", dry.plan_hash) == receipt
    with transaction(client.api.path) as db:
        row = db.execute("SELECT id, payload_hash FROM event WHERE event_kind='note'").fetchone()
        assert row and not db.execute("SELECT * FROM knowledge_proposal").fetchall()
    client.submit(SourceRef("whole", row[1], event_id=UUID(row[0])), new_id())
    with transaction(client.api.path) as db:
        assert db.execute("SELECT count(*) FROM knowledge_proposal").fetchone() == (1,)
        assert not db.execute("SELECT * FROM knowledge_decision").fetchall()
