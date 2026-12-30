"""File-backed SQLite transactions and the versioned schema ledger."""

import hashlib
import json
import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from zaevis.infrastructure.activation_schema import ACTIVATION_V11
from zaevis.infrastructure.collector_schema import COLLECTOR_V12
from zaevis.infrastructure.command_schema import COMMAND_V7
from zaevis.infrastructure.evidence_schema import EVIDENCE_V3
from zaevis.infrastructure.evolution_schema import EVOLUTION_V10
from zaevis.infrastructure.knowledge_schema import KNOWLEDGE_V4, KNOWLEDGE_V5
from zaevis.infrastructure.lifecycle_schema import LIFECYCLE_V9
from zaevis.infrastructure.source_schema import SOURCE_V8
from zaevis.infrastructure.work_schema import WORK_V6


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
    Migration(3, EVIDENCE_V3),
    Migration(4, KNOWLEDGE_V4),
    Migration(5, KNOWLEDGE_V5),
    Migration(6, WORK_V6),
    Migration(7, COMMAND_V7),
    Migration(8, SOURCE_V8),
    Migration(9, LIFECYCLE_V9),
    Migration(10, EVOLUTION_V10),
    Migration(11, ACTIVATION_V11),
    Migration(12, COLLECTOR_V12),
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


@contextmanager
def write_transaction(
    path: Path, connection: sqlite3.Connection | None,
) -> Generator[sqlite3.Connection]:
    if connection is None:
        with transaction(path) as owned:
            yield owned
    else:
        if not connection.in_transaction:
            raise RuntimeError("bound repository requires an active transaction")
        yield connection


def _migration_authorizer(
    action: int, _arg1: str | None, _arg2: str | None,
    _database: str | None, _source: str | None,
) -> int:
    if action in {
        sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT,
        sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH, sqlite3.SQLITE_PRAGMA,
    }:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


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
            connection.set_authorizer(_migration_authorizer)
            try:
                for statement in migration.statements:
                    connection.execute(statement)
            finally:
                connection.set_authorizer(None)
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
