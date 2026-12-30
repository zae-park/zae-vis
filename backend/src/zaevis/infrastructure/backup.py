"""Offline operator interface for SQLite snapshots and isolated restore."""

import json
import os
import shutil
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, NonNegativeInt

from zaevis.domain.core import new_id
from zaevis.domain.evidence import require_digest
from zaevis.infrastructure.collector_history import check_history
from zaevis.infrastructure.managed_files import (
    DATABASE_FILE,
    MANAGED_PREFIX,
    checked_path,
    checked_root,
    disjoint,
    managed_path,
    measure,
    open_relative,
    sync_directory,
)
from zaevis.infrastructure.settings import DIRECTORY_ROLE, RESTORE_MARKER
from zaevis.infrastructure.sqlite import MIGRATIONS, copy_database

_MANIFEST = "manifest.json"


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class FileEntry(_StrictModel):
    path: str
    size: NonNegativeInt
    sha256: str


class MigrationEntry(_StrictModel):
    version: int
    sha256: str


class ReferenceStatus(_StrictModel):
    kind: Literal["event", "artifact_version"]
    id: UUID
    status: Literal["external_url", "external_file", "unresolved"]


class BackupManifest(_StrictModel):
    format_version: Literal[1]
    backup_id: UUID
    created_at: datetime
    schema_version: int
    migrations: tuple[MigrationEntry, ...]
    database: FileEntry
    files: tuple[FileEntry, ...]
    references: tuple[ReferenceStatus, ...]
    completeness: Literal["complete", "references_only"]


def _metadata(stream_path: Path, relative: str) -> FileEntry:
    with stream_path.open("rb") as stream:
        size, digest = measure(stream)
    return FileEntry(path=relative, size=size, sha256=digest)


def write_synced_text(path: Path, content: str) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as output:
        output.write(content)
        output.flush()
        os.fsync(output.fileno())


def copy_verified_entry(source: Path, destination: Path, entry: FileEntry) -> None:
    require_digest(entry.sha256)
    with open_relative(source, entry.path) as original:
        path = destination / entry.path
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as output:
            if measure(original, output, limit=entry.size) != (entry.size, entry.sha256):
                raise ValueError("backup file size or checksum mismatch")
            output.flush()
            os.fsync(output.fileno())


def _relation_checks(connection: sqlite3.Connection) -> None:
    if connection.execute("""
        SELECT 1 FROM command_receipt AS r
        LEFT JOIN command_audit AS a ON a.receipt_id = r.id
        LEFT JOIN outbox_event AS e ON e.receipt_id = r.id
        LEFT JOIN outbox_delivery AS d ON d.event_id = e.id
        WHERE a.id IS NULL OR (r.outcome <> 'replayed' AND r.operation <> 'legacy.plan') <> (e.id IS NOT NULL)
           OR a.actor_id IS NOT r.actor_id OR a.operation IS NOT r.operation
           OR a.workspace_id IS NOT r.workspace_id OR a.project_id IS NOT r.project_id
           OR a.task_id IS NOT r.task_id OR a.target_id IS NOT r.target_id
           OR a.outcome IS NOT r.outcome OR a.before_revision IS NOT r.before_revision
           OR a.after_revision IS NOT r.after_revision OR a.occurred_at IS NOT r.processed_at
           OR (e.id IS NOT NULL AND (
                d.event_id IS NULL OR e.event_type IS NOT r.operation
                OR (d.lease_until IS NOT NULL AND (d.claim_token IS NULL OR d.delivered_at IS NOT NULL))
                OR (d.delivered_at IS NOT NULL AND d.claim_token IS NULL)
                OR (d.claim_token IS NOT NULL AND d.attempts = 0)
                OR e.workspace_id IS NOT r.workspace_id OR e.project_id IS NOT r.project_id
                OR e.task_id IS NOT r.task_id OR e.outcome IS NOT r.outcome
                OR e.aggregate_id IS NOT coalesce(r.aggregate_id, r.target_id)
                OR e.aggregate_revision IS NOT r.after_revision OR e.result_ref IS NOT r.result_ref
                OR e.occurred_at IS NOT r.processed_at OR e.schema_version <> 1
           )) LIMIT 1
    """).fetchone() is not None:
        raise ValueError("snapshot contains inconsistent command history")
    if connection.execute("""
        SELECT 1 FROM knowledge_revision AS r
        JOIN knowledge_asset AS a ON a.id = r.asset_id
        JOIN knowledge_proposal AS p ON p.id = r.proposal_id
        JOIN knowledge_decision AS d ON d.proposal_id = p.id
        WHERE d.status <> 'approved' OR d.approved_asset_id IS NOT r.asset_id
           OR p.workspace_id IS NOT a.workspace_id OR p.project_id IS NOT a.project_id
           OR p.type_id IS NOT a.type_id OR r.revision > a.current_revision
        UNION ALL
        SELECT 1 FROM task_revision AS r JOIN work_task AS t ON t.id = r.task_id
        WHERE r.revision > t.current_revision
        UNION ALL
        SELECT 1 FROM task_handoff AS h
        JOIN task_revision AS r ON r.task_id = h.task_id AND r.revision = h.accepted_revision
        WHERE h.status = 'accepted' AND (
            r.owner_id IS NOT h.target_id OR r.fence <> h.fence + 1 OR r.status <> 'in_progress'
        ) LIMIT 1
    """).fetchone() is not None:
        raise ValueError("snapshot contains inconsistent revision history")


def _schema_objects(connection: sqlite3.Connection) -> list[tuple[object, ...]]:
    return cast(list[tuple[object, ...]], connection.execute("""
        SELECT name, type, sql FROM sqlite_schema
        WHERE name NOT GLOB 'sqlite_*' AND name <> 'schema_migration'
        ORDER BY name
    """).fetchall())


def _verify_schema(connection: sqlite3.Connection, version: int) -> None:
    with closing(sqlite3.connect(":memory:")) as expected:
        for migration in MIGRATIONS[:version]:
            for statement in migration.statements:
                expected.execute(statement)
        if _schema_objects(connection) != _schema_objects(expected):
            raise ValueError("snapshot schema differs from registered migrations")


def _inspect(path: Path) -> tuple[tuple[MigrationEntry, ...], tuple[str, ...], tuple[ReferenceStatus, ...]]:
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)) as connection:
        connection.execute("PRAGMA trusted_schema = OFF")
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("snapshot integrity check failed")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("snapshot contains broken references")
        applied = connection.execute("SELECT version, checksum FROM schema_migration ORDER BY version").fetchall()
        expected = [(migration.version, migration.checksum) for migration in MIGRATIONS]
        if len(applied) < 7 or applied != expected[:len(applied)]:
            raise ValueError("snapshot migration version or checksum unsupported")
        _verify_schema(connection, len(applied))
        _relation_checks(connection)
        if len(applied) >= 12:
            check_history(connection)
        rows = cast(list[tuple[Literal["event", "artifact_version"], str, str, str]], connection.execute("""
            SELECT 'event', id, payload_ref, payload_hash FROM event
            UNION ALL
            SELECT 'artifact_version', id, storage_ref, digest FROM artifact_version
            ORDER BY 1, 2
        """).fetchall())
    managed: set[str] = set()
    references: list[ReferenceStatus] = []
    for kind, id_, ref, digest in rows:
        if ref.startswith(MANAGED_PREFIX):
            if ref != MANAGED_PREFIX + digest:
                raise ValueError("managed reference does not match stored digest")
            managed.add(managed_path(digest))
        else:
            status: Literal["external_url", "external_file", "unresolved"]
            if ref.startswith(("http://", "https://")):
                status = "external_url"
            elif ref.lower().startswith("file:"):
                status = "external_file"
            else:
                status = "unresolved"
            references.append(ReferenceStatus(kind=kind, id=UUID(id_), status=status))
    ledger = tuple(MigrationEntry(version=version, sha256=digest) for version, digest in applied)
    return ledger, tuple(sorted(managed)), tuple(references)


def publish_bundle(stage: Path, destination: Path, marker: str) -> None:
    # Reserve the name exclusively; publish the completion marker last.
    destination.mkdir(mode=0o700)
    try:
        write_synced_text(destination / DIRECTORY_ROLE, marker)
        sync_directory(destination)
        for path in stage.iterdir():
            if path.name != marker:
                path.rename(destination / path.name)
        sync_directory(destination)
        (stage / marker).rename(destination / marker)
        sync_directory(destination)
        sync_directory(destination.parent)
    except BaseException:
        shutil.rmtree(destination)
        raise


def _manifest(root: Path) -> BackupManifest:
    with open_relative(root, _MANIFEST) as stream:
        raw = stream.read(16 * 1024 * 1024 + 1)
    if len(raw) > 16 * 1024 * 1024:
        raise ValueError("backup manifest too large")

    def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate manifest field")
        return result

    json.loads(raw, object_pairs_hook=unique)
    manifest = BackupManifest.model_validate_json(raw)
    if (manifest.format_version != 1 or manifest.created_at.utcoffset() != UTC.utcoffset(None)
            or manifest.database.path != DATABASE_FILE):
        raise ValueError("invalid manifest metadata")
    for entry in manifest.files:
        if entry.path != managed_path(entry.sha256):
            raise ValueError("invalid managed manifest path")
    return manifest


class BackupService:
    """Whole-database operations for a trusted local operator only."""

    def __init__(self, data_root: Path) -> None:
        self._root = checked_root(data_root)

    def backup(self, destination: Path) -> BackupManifest:
        destination = checked_root(destination.parent) / destination.name
        disjoint(self._root, destination)
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(destination)
        original = checked_path(self._root, DATABASE_FILE)
        for suffix in ("-wal", "-shm", "-journal"):
            try:
                checked_path(self._root, DATABASE_FILE + suffix)
            except FileNotFoundError:
                continue
        with TemporaryDirectory(prefix=".backup-", dir=destination.parent) as temp:
            stage = Path(temp)
            snapshot = stage / DATABASE_FILE
            copy_database(original, snapshot)
            ledger, paths, references = _inspect(snapshot)
            files: list[FileEntry] = []
            for relative in paths:
                digest = relative.rsplit("/", 1)[-1]
                with open_relative(self._root, relative) as source:
                    target = stage / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("xb") as output:
                        size, actual = measure(source, output)
                        if actual != digest:
                            raise ValueError("managed file checksum mismatch")
                        output.flush()
                        os.fsync(output.fileno())
                    sync_directory(target.parent)
                    sync_directory(target.parent.parent)
                files.append(FileEntry(path=relative, size=size, sha256=digest))
            manifest = BackupManifest(
                format_version=1, backup_id=new_id(), created_at=datetime.now(UTC), schema_version=len(ledger),
                migrations=ledger, database=_metadata(snapshot, DATABASE_FILE), files=tuple(files),
                references=references, completeness="references_only" if references else "complete",
            )
            with snapshot.open("rb+") as db:
                os.fsync(db.fileno())
            write_synced_text(stage / _MANIFEST, manifest.model_dump_json())
            publish_bundle(stage, destination, _MANIFEST)
        return manifest

    def restore(self, backup: Path, destination: Path) -> BackupManifest:
        backup = checked_root(backup)
        destination = checked_root(destination.parent) / destination.name
        disjoint(backup, destination)
        disjoint(self._root, destination)
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(destination)
        manifest = _manifest(backup)
        with TemporaryDirectory(prefix=".restore-", dir=destination.parent) as temp:
            stage = Path(temp)
            copy_verified_entry(backup, stage, manifest.database)
            ledger, paths, references = _inspect(stage / DATABASE_FILE)
            expected = "references_only" if references else "complete"
            if (ledger != manifest.migrations or len(ledger) != manifest.schema_version
                    or paths != tuple(entry.path for entry in manifest.files)
                    or references != manifest.references or expected != manifest.completeness):
                raise ValueError("manifest does not match snapshot")
            for entry in manifest.files:
                copy_verified_entry(backup, stage, entry)
                bucket = (stage / entry.path).parent
                sync_directory(bucket)
                sync_directory(bucket.parent)
            write_synced_text(stage / RESTORE_MARKER, json.dumps({
                "backup_id": str(manifest.backup_id), "activation": "unsupported",
            }))
            publish_bundle(stage, destination, RESTORE_MARKER)
        return manifest


def verify_collector_database(connection: sqlite3.Connection) -> None:
    """Use the same schema and history checks before live collector operations."""
    _verify_schema(connection, len(MIGRATIONS))
    if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("broken collector references")
    _relation_checks(connection)
    check_history(connection)
