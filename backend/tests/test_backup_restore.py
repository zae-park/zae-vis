import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import cast

import pytest

from zaevis.application.commands import CommandService
from zaevis.domain.core import Action, Actor, ActorKind, Grant, Scope, new_id
from zaevis.domain.evidence import Artifact, ArtifactVersion, Event, SourceRef
from zaevis.domain.knowledge import (
    Candidate,
    Proposal,
    ProposalOperation,
    ReviewChoice,
    TypedContent,
)
from zaevis.domain.registry import BUILTIN_TYPES, Registry
from zaevis.domain.work import (
    AcceptanceCriterion,
    CheckpointNotes,
    ProjectState,
    TaskDetails,
    TaskStatus,
)
from zaevis.infrastructure import backup as backup_module
from zaevis.infrastructure.backup import BackupService
from zaevis.infrastructure.command import SQLiteCommandExecutor, SQLiteOutbox
from zaevis.infrastructure.managed_files import (
    DATABASE_FILE,
    ManagedFiles,
    managed_path,
)
from zaevis.infrastructure.schema import JsonSchemaValidator
from zaevis.infrastructure.settings import (
    initialize_runtime,
    require_runtime_database,
    upgrade_runtime,
)
from zaevis.infrastructure.sqlite import MIGRATIONS, migrate, transaction
from zaevis.ports.work import TaskChange
from zaevis.ports.workspace import Workspace

_NOW = datetime(2026, 11, 30, tzinfo=UTC)
_LEASE = timedelta(minutes=30)


def _store(root: Path, data: bytes) -> tuple[str, str]:
    digest = hashlib.sha256(data).hexdigest()
    return ManagedFiles(root).publish(BytesIO(data), digest), digest


@pytest.fixture
def dataset(tmp_path: Path) -> tuple[Path, str]:
    base = tmp_path.resolve()
    root = base / "live"
    root.mkdir()
    path = root / DATABASE_FILE
    assert migrate(path) == 12
    initialize_runtime(path, adopt=True)
    scope = Scope(new_id())
    actor = Actor(new_id(), scope.workspace_id, ActorKind.USER)
    target = Actor(new_id(), scope.workspace_id, ActorKind.USER)
    registry = Registry(JsonSchemaValidator(), BUILTIN_TYPES)

    def grants(_: sqlite3.Connection, principal: Actor) -> tuple[Grant, ...]:
        return tuple(Grant(principal.id, scope, action) for action in (
            Action.WRITE, Action.READ, Action.PROPOSE, Action.APPROVE_KNOWLEDGE,
        ))

    service = CommandService(SQLiteCommandExecutor(path, registry, grants, clock=lambda: _NOW))
    service.create_workspace(actor, "workspace", Workspace(scope.workspace_id, "Synthetic"))
    project = Scope(scope.workspace_id, new_id())
    service.create_project(actor, "project", ProjectState(project, "Synthetic"))
    ref, digest = _store(root, b"synthetic archived evidence")
    event = Event(new_id(), project, "source", "sample", "note", _NOW, _NOW, ref, digest)
    event_id = service.ingest_event(actor, "collect", event).result.target_id
    artifact = Artifact(new_id(), project)
    service.create_artifact(actor, "artifact", artifact)
    source = SourceRef("whole", digest, event_id=event_id)
    version = ArtifactVersion(new_id(), artifact.id, digest, "text/plain", ref, (source,))
    service.append_artifact(actor, "version", project, version)
    candidate = Candidate(TypedContent(
        "semantic.fact", 1, '{"subject":"demo","predicate":"status","value":"first"}',
    ), (source,))
    proposal = Proposal(new_id(), project, ProposalOperation.CREATE, candidate)
    service.submit_knowledge(actor, "propose", proposal)
    accepted = service.review_knowledge(actor, "review", project, proposal.id, ReviewChoice.APPROVE)
    update = Proposal(new_id(), project, ProposalOperation.UPDATE, candidate,
                      accepted.result.result_ref, 1)
    service.submit_knowledge(actor, "propose-update", update)
    service.review_knowledge(actor, "review-update", project, update.id, ReviewChoice.APPROVE)
    task = Scope(scope.workspace_id, project.project_id, new_id())
    details = TaskDetails("Synthetic", criteria=(AcceptanceCriterion("check", "verify"),))
    service.create_task(actor, "task", task, details)
    service.change_task(actor, "ready", task, TaskChange(1, 0, TaskStatus.READY, details))
    service.change_task(actor, "start", task, TaskChange(2, 0, TaskStatus.IN_PROGRESS, details, _LEASE))
    point = service.checkpoint(actor, "point", task, 3, 1, CheckpointNotes("Synthetic", artifacts=(version.id,)))
    offer = service.offer_handoff(actor, "offer", task, point.result.target_id, 3, 1,
                                  target, _NOW + timedelta(minutes=5))
    service.accept_handoff(target, "accept", task, offer.result.target_id, _LEASE)
    outbox = SQLiteOutbox(path, clock=lambda: _NOW)
    acked, claimed = outbox.claim(2, _LEASE)
    assert acked.event.id != claimed.event.id
    assert outbox.acknowledge(acked.event.id, acked.token)
    _store(root, b"orphan excluded")
    return root, digest


def test_full_snapshot_and_isolated_restore(dataset: tuple[Path, str]) -> None:
    root, digest = dataset
    service = BackupService(root)
    backup, restored = root.with_name("backup"), root.with_name("isolated")
    manifest = service.backup(backup)
    assert manifest.schema_version == 12 and manifest.completeness == "complete"
    assert manifest.migrations[6].sha256 == "1221dd95b88655205f03f8366a5e46aa5bc3a7b15f4c09b8101729c33e423f6e"
    assert [(entry.version, entry.sha256) for entry in manifest.migrations] == [
        (migration.version, migration.checksum) for migration in MIGRATIONS
    ]
    assert [entry.path for entry in manifest.files] == [managed_path(digest)]
    assert service.restore(backup, restored) == manifest
    assert (restored / managed_path(digest)).read_bytes() == b"synthetic archived evidence"
    assert (restored / "restore-isolated.json").exists()
    with pytest.raises(PermissionError, match="isolated restore"):
        SQLiteOutbox(restored / DATABASE_FILE)
    with pytest.raises(PermissionError, match="isolated restore"):
        SQLiteCommandExecutor(restored / DATABASE_FILE, Registry(JsonSchemaValidator(), BUILTIN_TYPES),
                              lambda _connection, _actor: ())
    assert (backup / DATABASE_FILE).read_bytes() == (restored / DATABASE_FILE).read_bytes()
    with (
        transaction(root / DATABASE_FILE) as live,
        transaction(restored / DATABASE_FILE) as copy,
    ):
        tables = ("workspace", "project", "event", "artifact_version", "knowledge_source",
                  "knowledge_revision", "knowledge_decision", "task_revision", "task_checkpoint",
                  "task_handoff", "command_receipt", "command_audit", "outbox_event",
                  "outbox_delivery", "schema_migration")
        for table in tables:
            old = live.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall()
            assert old and copy.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall() == old
        assert copy.execute("SELECT count(*) FROM outbox_delivery WHERE delivered_at IS NOT NULL").fetchone() == (1,)
        assert copy.execute("""
            SELECT count(*) FROM outbox_delivery WHERE delivered_at IS NULL AND claim_token IS NOT NULL
        """).fetchone() == (1,)
        copy.execute("UPDATE workspace SET name = 'Synthetic isolated name'")
        assert live.execute("SELECT name FROM workspace").fetchone() == ("Synthetic",)
    with pytest.raises(FileExistsError):
        service.backup(backup)
    with pytest.raises(FileExistsError):
        service.restore(backup, restored)
    with pytest.raises(ValueError, match="disjoint"):
        service.restore(backup, root)


def test_wal_snapshot_is_consistent_during_write(dataset: tuple[Path, str]) -> None:
    root, original_digest = dataset
    path = root / DATABASE_FILE
    new_ref, new_digest = _store(root, b"created while preparing a write")
    with closing(sqlite3.connect(path, autocommit=True)) as connection:
        assert connection.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)
    backup = root.with_name("while-writing")
    service = BackupService(root)
    with ThreadPoolExecutor(max_workers=1) as pool, transaction(path) as writer:
        writer.execute("UPDATE workspace SET name = 'Uncommitted'")
        writer.execute("""
            INSERT INTO event SELECT ?, workspace_id, project_id, 'concurrent', 'new', event_kind,
                occurred_at, recorded_at, ?, ?, redaction FROM event LIMIT 1
        """, (str(new_id()), new_ref, new_digest))
        future = pool.submit(service.backup, backup)
        manifest = future.result(timeout=10)
        assert manifest.completeness == "complete"
        assert [entry.path for entry in manifest.files] == [managed_path(original_digest)]
        assert not (backup / managed_path(new_digest)).exists()
    with closing(sqlite3.connect(backup / DATABASE_FILE)) as copy:
        assert copy.execute("SELECT name FROM workspace").fetchone() == ("Synthetic",)
    with transaction(path) as live:
        assert live.execute("SELECT name FROM workspace").fetchone() == ("Uncommitted",)


@pytest.mark.parametrize("kind", [
    "corrupt_db", "corrupt_object", "missing_object", "future_manifest", "broken_json",
    "traversal", "absolute", "unknown_ledger", "mismatched_checksums", "managed_manifest_omission",
])
def test_restore_rejects_corruption_and_unsafe_paths(dataset: tuple[Path, str], kind: str) -> None:
    root, digest = dataset
    service = BackupService(root)
    backup, restored = root.with_name("backup"), root.with_name("restored")
    service.backup(backup)
    manifest_path = backup / "manifest.json"
    raw = cast(dict[str, object], json.loads(manifest_path.read_text(encoding="utf-8")))
    object_path = backup / managed_path(digest)
    if kind == "corrupt_db":
        (backup / DATABASE_FILE).write_bytes(b"damaged database")
    elif kind == "corrupt_object":
        object_path.write_bytes(b"damaged object")
    elif kind == "missing_object":
        object_path.unlink()
    elif kind == "future_manifest":
        raw["format_version"] = 2
    elif kind == "broken_json":
        manifest_path.write_text("{broken", encoding="utf-8")
    elif kind in {"traversal", "absolute"}:
        database = cast(dict[str, object], raw["database"])
        database["path"] = "../canonical.sqlite3" if kind == "traversal" else "/tmp/canonical.sqlite3"
    elif kind in {"unknown_ledger", "mismatched_checksums"}:
        database = cast(dict[str, object], raw["database"])
        path = backup / DATABASE_FILE
        with transaction(path) as connection:
            if kind == "unknown_ledger":
                connection.execute("INSERT INTO schema_migration(version, checksum) VALUES (?, 'unknown')", (len(MIGRATIONS) + 1,))
            else:
                connection.execute("UPDATE schema_migration SET checksum = 'wrong' WHERE version = 7")
        data = path.read_bytes()
        database["sha256"], database["size"] = hashlib.sha256(data).hexdigest(), len(data)
    elif kind == "managed_manifest_omission":
        raw["files"] = []
    if kind not in {"broken_json", "corrupt_db", "corrupt_object", "missing_object"}:
        manifest_path.write_text(json.dumps(raw), encoding="utf-8")
    original = (root / DATABASE_FILE).read_bytes()
    preserved = manifest_path.read_bytes()
    with pytest.raises((ValueError, FileNotFoundError, sqlite3.DatabaseError)):
        service.restore(backup, restored)
    assert not restored.exists()
    assert (root / DATABASE_FILE).read_bytes() == original
    assert manifest_path.read_bytes() == preserved


def test_symlink_is_never_read_as_managed_file(dataset: tuple[Path, str]) -> None:
    root, digest = dataset
    service = BackupService(root)
    backup, restored = root.with_name("backup"), root.with_name("restored")
    service.backup(backup)
    object_path = backup / managed_path(digest)
    live_file = root / managed_path(digest)
    object_path.unlink()
    try:
        object_path.symlink_to(live_file)
    except (OSError, NotImplementedError):
        pytest.skip("creating symlinks is unavailable")
    with pytest.raises((OSError, ValueError)):
        service.restore(backup, restored)
    assert not restored.exists()
    assert live_file.read_bytes() == b"synthetic archived evidence"


def test_missing_live_managed_file_never_publishes(dataset: tuple[Path, str]) -> None:
    root, digest = dataset
    path = root / managed_path(digest)
    path.unlink()
    destination = root.with_name("backup")
    with pytest.raises(FileNotFoundError):
        BackupService(root).backup(destination)
    assert not destination.exists()


@pytest.mark.parametrize("restoring", [False, True])
def test_filesystem_publish_failure_preserves_source(
    dataset: tuple[Path, str], monkeypatch: pytest.MonkeyPatch, restoring: bool,
) -> None:
    root, _ = dataset
    service = BackupService(root)
    backup, destination = root.with_name("backup"), root.with_name("failed")
    if restoring:
        service.backup(backup)
    original_sync = backup_module.sync_directory

    def fail_on_publish(path: Path) -> None:
        if path == destination:
            raise OSError("synthetic directory sync failure")
        original_sync(path)

    monkeypatch.setattr(backup_module, "sync_directory", fail_on_publish)
    original = (root / DATABASE_FILE).read_bytes()
    with pytest.raises(OSError, match="synthetic"):
        if restoring:
            service.restore(backup, destination)
        else:
            service.backup(destination)
    assert not destination.exists()
    assert (root / DATABASE_FILE).read_bytes() == original
    assert (backup / "manifest.json").exists() == restoring


def test_external_and_unresolved_references_are_never_opened(tmp_path: Path) -> None:
    root = tmp_path.resolve() / "live"
    root.mkdir()
    db = root / DATABASE_FILE
    migrate(db)
    initialize_runtime(db, adopt=True)
    scope = Scope(new_id())
    actor = Actor(new_id(), scope.workspace_id, ActorKind.USER)

    def grants(_: sqlite3.Connection, principal: Actor) -> tuple[Grant, ...]:
        return (Grant(principal.id, scope, Action.WRITE),)

    registry = Registry(JsonSchemaValidator(), BUILTIN_TYPES)
    service = CommandService(SQLiteCommandExecutor(db, registry, grants, clock=lambda: _NOW))
    service.create_workspace(actor, "workspace", Workspace(scope.workspace_id, "Synthetic"))
    references = ("https://example.invalid/never-fetched", "file:///does-not-exist", "../../unresolved")
    for ref in references:
        service.ingest_event(actor, f"event-{references.index(ref)}", Event(
            new_id(), scope, "legacy-test", ref, "note", _NOW, _NOW, ref, "a" * 64,
        ))
    backup = root.with_name("metadata")
    restored = root.with_name("isolated")
    manifest = BackupService(root).backup(backup)
    assert manifest.completeness == "references_only" and not manifest.files
    assert {ref.status for ref in manifest.references} == {"unresolved", "external_file", "external_url"}
    assert all(ref not in (backup / "manifest.json").read_text("utf-8") for ref in references)
    assert BackupService(root).restore(backup, restored) == manifest


def test_snapshot_detects_audit_relationship_corruption(dataset: tuple[Path, str]) -> None:
    root, _ = dataset
    with transaction(root / DATABASE_FILE) as connection:
        connection.execute("DELETE FROM outbox_delivery")
    incomplete = root.with_name("no-delivery")
    with pytest.raises(ValueError, match="inconsistent command history"):
        BackupService(root).backup(incomplete)
    assert not incomplete.exists()

@pytest.mark.parametrize("version", [7, 8, 9, 10, 11])
def test_registered_upgrade_and_snapshot_restore(tmp_path: Path, version: int) -> None:
    root = tmp_path.resolve() / "registered"
    root.mkdir()
    db = root / DATABASE_FILE
    assert migrate(db, MIGRATIONS[:version]) == version
    workspace = str(new_id())
    with transaction(db) as connection:
        connection.execute("PRAGMA application_id = 12345")
        connection.execute("INSERT INTO workspace VALUES (?, 'Synthetic', 1)", (workspace,))
        published = connection.execute("SELECT * FROM schema_migration ORDER BY version").fetchall()
    (root / "runtime.json").write_text(json.dumps({"database": db.name, "registration": 12345}), encoding="utf-8")
    backup, isolated = tmp_path / "pre-upgrade-backup", tmp_path / "v7-isolated"
    service = BackupService(root)
    manifest = service.backup(backup)
    assert manifest.schema_version == version
    assert service.restore(backup, isolated) == manifest
    with pytest.raises(PermissionError):
        upgrade_runtime(isolated / DATABASE_FILE)
    with pytest.raises(PermissionError):
        require_runtime_database(db)
    assert upgrade_runtime(db) == upgrade_runtime(db) == 12
    require_runtime_database(db)
    with transaction(db) as connection:
        assert connection.execute("SELECT * FROM schema_migration WHERE version <= ? ORDER BY version", (version,)).fetchall() == published
        assert connection.execute("SELECT id FROM workspace").fetchall() == [(workspace,)]
