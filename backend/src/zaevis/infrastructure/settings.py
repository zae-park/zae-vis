"""Runtime registration is explicit and separate from offline snapshots."""

import json
import os
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path

from zaevis.infrastructure.managed_files import (
    checked_path,
    checked_root,
    sync_directory,
)
from zaevis.infrastructure.sqlite import MIGRATIONS, migrate, transaction

RESTORE_MARKER = "restore-isolated.json"
DIRECTORY_ROLE = "snapshot-role"
RUNTIME_MARKER = "runtime.json"


def data_directory(home: Path | None = None) -> Path:
    return (home if home is not None else Path.home()) / ".zaevis-v2"


def _exclude_snapshot(root: Path) -> None:
    for name in (RESTORE_MARKER, "manifest.json", DIRECTORY_ROLE):
        path = root / name
        if path.exists() or path.is_symlink():
            raise PermissionError("backup or isolated restore cannot run services")


def _ledger(connection: sqlite3.Connection, *, allow_previous: bool = False) -> None:
    expected = [(migration.version, migration.checksum) for migration in MIGRATIONS]
    applied = connection.execute("SELECT version, checksum FROM schema_migration ORDER BY version").fetchall()
    if applied != expected and not (allow_previous and applied in (expected[:7], expected[:8], expected[:9], expected[:10], expected[:11])):
        raise ValueError("operational database requires the current migration ledger")


def initialize_runtime(path: Path, *, adopt: bool = False) -> None:
    """Explicit local provisioning; adoption only accepts a pre-registration v7 or later database."""
    root = checked_root(path.parent)
    path = root / path.name
    _exclude_snapshot(root)
    marker = root / RUNTIME_MARKER
    if marker.exists() or marker.is_symlink():
        raise FileExistsError(marker)
    if adopt:
        checked_path(root, path.name)
    else:
        if any(root.iterdir()):
            raise ValueError("new runtime requires an empty directory")
        with path.open("xb"):
            pass
        migrate(path)
    registration = secrets.randbelow(2**31 - 1) + 1
    if adopt:
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as connection:
            _ledger(connection, allow_previous=True)
            if connection.execute("PRAGMA application_id").fetchone() != (0,):
                raise PermissionError("previously registered database cannot be adopted")
        migrate(path)
    with transaction(path) as connection:
        _ledger(connection)
        if connection.execute("PRAGMA application_id").fetchone() != (0,):
            raise PermissionError("previously registered database cannot be adopted")
        connection.execute(f"PRAGMA application_id = {registration}")
    with marker.open("x", encoding="utf-8") as output:
        json.dump({"database": path.name, "registration": registration}, output)
        output.flush()
        os.fsync(output.fileno())
    sync_directory(root)


def upgrade_runtime(path: Path) -> int:
    """Advance an already registered operational database without activating any snapshot."""
    require_runtime_database(path, allow_previous=True)
    return migrate(path)


def require_runtime_database(path: Path, *, allow_previous: bool = False) -> None:
    root = checked_root(path.parent)
    _exclude_snapshot(root)
    try:
        marker = checked_path(root, RUNTIME_MARKER)
        db = checked_path(root, path.name)
        data: object = json.loads(marker.read_text(encoding="utf-8"))
        with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)) as connection:
            _ledger(connection, allow_previous=allow_previous)
            row = connection.execute("PRAGMA application_id").fetchone()
        if row is None or not row[0] or data != {"database": path.name, "registration": row[0]}:
            raise PermissionError("operational registration mismatch")
    except (ValueError, OSError, sqlite3.DatabaseError):
        raise PermissionError("operational database is not registered") from None
