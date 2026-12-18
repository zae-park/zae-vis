"""Reviewable legacy file import plan and stable identities."""

from dataclasses import dataclass
from uuid import UUID, uuid5

from zaevis.domain.command import Receipt, canonical_hash
from zaevis.domain.core import Scope


@dataclass(frozen=True, slots=True)
class ImportItem:
    path: str
    digest: str
    size: int
    kind: str
    media_type: str


@dataclass(frozen=True, slots=True)
class ImportPlan:
    dataset_id: UUID
    scope: Scope
    items: tuple[ImportItem, ...]

    @property
    def plan_hash(self) -> str:
        return canonical_hash(("legacy-import-v1", self.dataset_id, self.scope, self.items))

    def identity(self, item: ImportItem, entity: str) -> UUID:
        return uuid5(self.dataset_id, canonical_hash((entity, self.scope.workspace_id, item.path)))


@dataclass(frozen=True, slots=True)
class ImportFinding:
    path: str
    item: ImportItem | None
    status: str
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DryRun:
    plan: ImportPlan
    files: tuple[ImportFinding, ...]
    expected_events: int
    expected_artifacts: int
    reference_proposal_candidates: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ImportResult:
    receipts: tuple[Receipt, ...]
    failed_path: str | None = None
    failure_code: str | None = None


class ImportPlanChanged(ValueError):
    """At least one selected original differs from the approved plan."""
