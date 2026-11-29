"""Storage contract for workspace identity and revisioned metadata."""

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from zaevis.domain.core import require_revision


@dataclass(frozen=True, slots=True)
class Workspace:
    id: UUID
    name: str
    revision: int = 1

    def __post_init__(self) -> None:
        require_revision(self.revision)
        if not self.name.strip():
            raise ValueError("workspace name required")


class StaleWorkspaceRevision(ValueError):
    """The requested workspace revision is no longer current."""


class WorkspaceRepository(Protocol):
    def create(self, workspace: Workspace) -> None: ...
    def get(self, workspace_id: UUID) -> Workspace | None: ...
    def rename(self, workspace_id: UUID, name: str, expected_revision: int) -> Workspace: ...
