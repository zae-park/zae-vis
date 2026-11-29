"""SQLite workspace repository for trusted application callers."""

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import cast
from uuid import UUID

from zaevis.domain.core import require_revision
from zaevis.infrastructure.sqlite import transaction
from zaevis.ports.workspace import StaleWorkspaceRevision, Workspace


class SQLiteWorkspaceRepository:
    def __init__(self, path: Path) -> None:
        self._path = path.resolve()

    def create(self, workspace: Workspace) -> None:
        if workspace.revision != 1:
            raise ValueError("new workspace revision must be one")
        with transaction(self._path) as connection:
            connection.execute(
                "INSERT INTO workspace(id, name, revision) VALUES (?, ?, ?)",
                (str(workspace.id), workspace.name, workspace.revision),
            )

    def get(self, workspace_id: UUID) -> Workspace | None:
        with closing(sqlite3.connect(f"{self._path.as_uri()}?mode=ro", uri=True)) as connection:
            row = cast(
                tuple[str, int] | None,
                connection.execute(
                    "SELECT name, revision FROM workspace WHERE id = ?", (str(workspace_id),)
                ).fetchone(),
            )
        return None if row is None else Workspace(workspace_id, *row)

    def rename(self, workspace_id: UUID, name: str, expected_revision: int) -> Workspace:
        require_revision(expected_revision)
        updated = Workspace(workspace_id, name, expected_revision + 1)
        with transaction(self._path) as connection:
            result = connection.execute(
                "UPDATE workspace SET name = ?, revision = ? WHERE id = ? AND revision = ?",
                (updated.name, updated.revision, str(workspace_id), expected_revision),
            )
            if result.rowcount != 1:
                raise StaleWorkspaceRevision("workspace revision mismatch")
        return updated
