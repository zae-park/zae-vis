import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from zaevis.domain.core import new_id
from zaevis.infrastructure.sqlite import (
    MIGRATIONS,
    Migration,
    copy_database,
    migrate,
    transaction,
)
from zaevis.infrastructure.workspace import SQLiteWorkspaceRepository
from zaevis.ports.workspace import (
    StaleWorkspaceRevision,
    Workspace,
    WorkspaceRepository,
)


def test_upgrade_old_fixture_and_replay(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    assert migrate(path, MIGRATIONS[:1]) == 1
    repository: WorkspaceRepository = SQLiteWorkspaceRepository(path)
    original = Workspace(new_id(), "Synthetic V1")
    repository.create(original)
    assert migrate(path) == migrate(path) == len(MIGRATIONS)
    assert SQLiteWorkspaceRepository(path).get(original.id) == original
    with transaction(path) as connection:
        rows = connection.execute(
            "SELECT version, checksum FROM schema_migration ORDER BY version"
        ).fetchall()
        assert rows == [(migration.version, migration.checksum) for migration in MIGRATIONS]
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("INSERT INTO project VALUES (?, ?, ?)", ("missing", "p", "Project"))


def test_failed_migration_rolls_back_schema_and_ledger(tmp_path: Path) -> None:
    path = tmp_path / "rollback.db"
    migrate(path, MIGRATIONS[:1])
    repository = SQLiteWorkspaceRepository(path)
    original = Workspace(new_id(), "Original")
    repository.create(original)
    broken = Migration(2, (
        "CREATE TABLE partial (value TEXT)",
        "UPDATE workspace SET name = 'Changed'",
        "INSERT INTO nonexistent VALUES (1)",
    ))
    with pytest.raises(sqlite3.OperationalError, match="nonexistent"):
        migrate(path, (MIGRATIONS[0], broken))
    assert repository.get(original.id) == original
    with transaction(path) as connection:
        assert connection.execute("SELECT version FROM schema_migration").fetchall() == [(1,)]
        assert connection.execute(
            "SELECT name FROM sqlite_schema WHERE name = 'partial'"
        ).fetchone() is None
    assert migrate(path) == len(MIGRATIONS)


def test_migration_rejects_unknown_history_and_unowned_db(tmp_path: Path) -> None:
    path = tmp_path / "unknown.db"
    migrate(path)
    with pytest.raises(ValueError, match="unknown migration history"):
        migrate(path, MIGRATIONS[:1])
    tampered = Migration(1, ("CREATE TABLE replaced (id TEXT)",))
    with pytest.raises(ValueError, match="checksum mismatch"):
        migrate(path, (tampered, MIGRATIONS[1]))

    unrelated = tmp_path / "legacy.db"
    with closing(sqlite3.connect(unrelated, autocommit=True)) as connection:
        connection.execute("CREATE TABLE existing_data (value TEXT)")
    before = unrelated.read_bytes()
    with pytest.raises(ValueError, match="no v2 migration ledger"):
        migrate(unrelated)
    assert unrelated.read_bytes() == before


def test_workspace_cas_backup_restore_and_preservation(tmp_path: Path) -> None:
    path = tmp_path / "canonical.db"
    backup = tmp_path / "backup.db"
    restored = tmp_path / "restored.db"
    migrate(path)
    writer = SQLiteWorkspaceRepository(path)
    reader = SQLiteWorkspaceRepository(path)
    workspace = Workspace(new_id(), "Before")
    writer.create(workspace)
    assert reader.get(workspace.id) == workspace
    with pytest.raises(sqlite3.IntegrityError):
        writer.create(workspace)
    copy_database(path, backup)
    updated = writer.rename(workspace.id, "After", 1)
    assert updated.revision == 2
    with pytest.raises(StaleWorkspaceRevision):
        reader.rename(workspace.id, "Stale", 1)
    assert reader.get(workspace.id) == updated
    with pytest.raises(FileExistsError):
        copy_database(path, backup)
    copy_database(backup, restored)
    assert migrate(restored) == len(MIGRATIONS)
    assert SQLiteWorkspaceRepository(restored).get(workspace.id) == workspace
    assert writer.get(workspace.id) == updated


def test_copy_rejects_broken_source_and_removes_incomplete_destination(tmp_path: Path) -> None:
    source = tmp_path / "invalid.db"
    destination = tmp_path / "incomplete.db"
    source.write_bytes(b"not SQLite")
    with pytest.raises(sqlite3.DatabaseError):
        copy_database(source, destination)
    assert not destination.exists()
    assert source.read_bytes() == b"not SQLite"


@pytest.mark.parametrize("statement", [
    "/* disguised */ END TRANSACTION",
    "COMMIT",
    "ROLLBACK",
    "SAVEPOINT injected",
    "RELEASE injected",
    "ATTACH DATABASE ':memory:' AS injected",
    "PRAGMA foreign_keys = OFF",
])
def test_migration_cannot_control_transaction(tmp_path: Path, statement: str) -> None:
    path = tmp_path / "guard.db"
    migrate(path, MIGRATIONS[:1])
    migration = Migration(2, ("CREATE TABLE partial (value TEXT)", statement))
    with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
        migrate(path, (MIGRATIONS[0], migration))
    with transaction(path) as connection:
        assert connection.execute("SELECT version FROM schema_migration").fetchall() == [(1,)]
        assert connection.execute(
            "SELECT name FROM sqlite_schema WHERE name = 'partial'"
        ).fetchone() is None
