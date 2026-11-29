"""File-backed SQLite transactions and the versioned schema ledger."""

import hashlib
import json
import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Migration:
    version: int
    statements: tuple[str, ...]

    @property
    def checksum(self) -> str:
        return hashlib.sha256(json.dumps(self.statements).encode("utf-8")).hexdigest()


MIGRATIONS = (
    Migration(1, ("""
        CREATE TABLE workspace (
            id TEXT PRIMARY KEY NOT NULL,
            name TEXT NOT NULL CHECK (length(trim(name)) > 0),
            revision INTEGER NOT NULL CHECK (revision > 0)
        ) STRICT
    """,)),
    Migration(2, ("""
        CREATE TABLE project (
            workspace_id TEXT NOT NULL REFERENCES workspace(id),
            id TEXT NOT NULL,
            name TEXT NOT NULL CHECK (length(trim(name)) > 0),
            PRIMARY KEY (workspace_id, id)
        ) STRICT
    """,)),
)


@contextmanager
def transaction(path: Path) -> Generator[sqlite3.Connection]:
    with closing(sqlite3.connect(path, autocommit=True)) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        try:
            yield connection
            connection.execute("COMMIT")
        except BaseException:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise


def migrate(path: Path, migrations: tuple[Migration, ...] = MIGRATIONS) -> int:
    if any(migration.version != index or not migration.statements
           for index, migration in enumerate(migrations, start=1)):
        raise ValueError("migration versions must be contiguous and nonempty")
    expected = [(migration.version, migration.checksum) for migration in migrations]
    with transaction(path) as connection:
        tables = connection.execute(
            "SELECT name FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'"
        ).fetchall()
        if tables and ("schema_migration",) not in tables:
            raise ValueError("database has no v2 migration ledger")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS schema_migration (
                version INTEGER PRIMARY KEY CHECK (version > 0),
                checksum TEXT NOT NULL,
                applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
            ) STRICT
        """)
        applied = connection.execute(
            "SELECT version, checksum FROM schema_migration ORDER BY version"
        ).fetchall()
        if applied != expected[:len(applied)]:
            raise ValueError("unknown migration history or checksum mismatch")
        for migration in migrations[len(applied):]:
            for statement in migration.statements:
                connection.execute(statement)
            connection.execute(
                "INSERT INTO schema_migration(version, checksum) VALUES (?, ?)",
                (migration.version, migration.checksum),
            )
    return len(migrations)


def copy_database(source: Path, destination: Path) -> None:
    """Back up or restore a consistent snapshot to a new file."""
    with closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)) as original:
        # Exclusive creation preserves existing files, including pre-existing backups.
        with destination.open("xb"):
            pass
        try:
            with closing(sqlite3.connect(destination)) as snapshot:
                original.backup(snapshot)
                if snapshot.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("snapshot integrity check failed")
                if snapshot.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise ValueError("snapshot contains broken references")
        except BaseException:
            destination.unlink()
            raise
