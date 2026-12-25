"""Selected legacy import using normal command authorization and transactions."""

import sqlite3
from dataclasses import replace
from functools import partial
from pathlib import Path
from uuid import UUID

from zaevis.domain.command import (
    CommandEnvelope,
    CommandResult,
    IdempotencyConflict,
    Operation,
    Outcome,
    Receipt,
    canonical_hash,
)
from zaevis.domain.core import Action, Actor, Scope, authorize
from zaevis.domain.evidence import Artifact, ArtifactVersion, Event, SourceRef
from zaevis.domain.legacy import (
    DryRun,
    ImportFinding,
    ImportItem,
    ImportPlan,
    ImportPlanChanged,
    ImportResult,
)
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.legacy_files import inspect_file, inventory
from zaevis.infrastructure.managed_files import (
    DATABASE_FILE,
    ManagedFiles,
    checked_root,
    disjoint,
    open_relative,
)
from zaevis.ports.command import CommandSession
from zaevis.ports.evidence import EventConflict


class LegacyImportService:
    """The operator configures a read-only legacy directory and stable dataset identity."""

    def __init__(
        self, source_root: Path, dataset_id: UUID, data_root: Path, executor: SQLiteCommandExecutor,
        *, workspace_id: UUID,
    ) -> None:
        self._source = checked_root(source_root)
        self._files = ManagedFiles(data_root)
        disjoint(self._source, self._files.root)
        if executor.database_path != self._files.root / DATABASE_FILE:
            raise ValueError("import files and database must share the v2 data root")
        self._dataset_id = dataset_id
        self._workspace_id = workspace_id
        self._executor = executor

    def _preflight(self, actor: Actor, scope: Scope) -> None:
        if scope.workspace_id != self._workspace_id:
            raise PermissionError("legacy dataset unavailable in target workspace")
        self._executor.inspect_import(actor, scope, lambda _: None)

    def dry_run(self, actor: Actor, scope: Scope, selected: tuple[str, ...]) -> DryRun:
        self._preflight(actor, scope)
        if len(set(selected)) != len(selected):
            raise ValueError("duplicate selected import path")
        available = frozenset(inventory(self._source))
        inspected = {path: inspect_file(self._source, path, available) for path in sorted(available)}
        supported = frozenset(path for path, finding in inspected.items() if finding.item is not None)
        for path in supported:
            if path.startswith("log/"):
                inspected[path] = inspect_file(self._source, path, supported)
        for path in set(selected) - available:
            inspected[path] = ImportFinding(path, None, "missing_or_outside_supported_layout")
        items = tuple(inspected[path].item for path in sorted(selected))
        plan = ImportPlan(self._dataset_id, scope, tuple(item for item in items if item is not None))

        def report(session: CommandSession) -> DryRun:
            findings: list[ImportFinding] = []
            expected = 0
            candidates: list[str] = []
            for path, finding in sorted(inspected.items()):
                item = finding.item
                if item is None:
                    findings.append(finding)
                    continue
                prior = session.evidence.get_event(plan.identity(item, "event"), scope)
                status = "selected" if path in selected else "not_selected"
                if prior is not None:
                    if prior.scope != scope:
                        status = "identity_conflict_unavailable"
                    elif prior.payload_hash != item.digest:
                        status = "conflict"
                    else:
                        status = "duplicate"
                elif session.evidence.event_identity_outside_scope(plan.identity(item, "event"), scope):
                    status = "identity_conflict_unavailable"
                elif path in selected:
                    expected += 1
                    if item.media_type.startswith("text/") and not any(
                        "invalid_" in warning or "wrong_log_month" in warning for warning in finding.warnings
                    ):
                        candidates.append(path)
                findings.append(replace(finding, status=status))
            return DryRun(plan, tuple(findings), expected, expected, tuple(candidates))

        return self._executor.inspect_import(actor, scope, report)

    def apply(self, actor: Actor, request_key: str, plan: ImportPlan, approved_hash: str) -> ImportResult:
        self._preflight(actor, plan.scope)
        if plan.dataset_id != self._dataset_id or approved_hash != plan.plan_hash or not plan.items:
            raise ValueError("explicit approval of a nonempty import plan is required")
        paths = tuple(item.path for item in plan.items)
        if paths != tuple(sorted(set(paths))):
            raise ValueError("import plan paths must be unique and sorted")
        reservation = CommandEnvelope(request_key, plan.scope, Operation.LEGACY_PLAN, approved_hash)
        available = frozenset(inventory(self._source))
        for item in plan.items:
            if item.path not in available or inspect_file(self._source, item.path, available).item != item:
                raise ImportPlanChanged("selected legacy file differs from the approved plan")
        self._executor.execute(actor, reservation, lambda _: CommandResult(plan.dataset_id, Outcome.PENDING))
        receipts: list[Receipt] = []
        for item in plan.items:
            try:
                with open_relative(self._source, item.path) as stream:
                    reference = self._files.publish(stream, item.digest, expected_size=item.size)
                envelope = CommandEnvelope(
                    "legacy-" + canonical_hash((request_key, item.path)), plan.scope,
                    Operation.LEGACY_IMPORT, canonical_hash((plan.plan_hash, item)),
                )
                receipts.append(self._executor.execute(
                    actor, envelope, partial(self._import_item, plan=plan, item=item, reference=reference),
                ))
            except PermissionError:
                raise
            except OSError:
                return ImportResult(tuple(receipts), item.path, "file_io_failure")
            except IdempotencyConflict:
                return ImportResult(tuple(receipts), item.path, "idempotency_conflict")
            except EventConflict:
                return ImportResult(tuple(receipts), item.path, "identity_conflict")
            except sqlite3.OperationalError:
                return ImportResult(tuple(receipts), item.path, "database_operational_error")
            except sqlite3.IntegrityError:
                return ImportResult(tuple(receipts), item.path, "database_integrity_error")
            except ValueError:
                return ImportResult(tuple(receipts), item.path, "file_or_input_conflict")
        return ImportResult(tuple(receipts))

    def _import_item(
        self, session: CommandSession, plan: ImportPlan, item: ImportItem, reference: str,
    ) -> CommandResult:
        scope = plan.scope
        now = session.access.now
        event_id = plan.identity(item, "event")
        artifact_id = plan.identity(item, "artifact")
        version_id = plan.identity(item, "version")
        source = SourceRef("whole", item.digest, event_id=event_id)
        version = ArtifactVersion(version_id, artifact_id, item.digest, item.media_type, reference, (source,))
        prior = session.evidence.get_event(event_id, scope)
        stored = session.evidence.ingest_event(Event(
            event_id, scope, f"legacy:{plan.dataset_id}", item.path, f"legacy.{item.kind}",
            now, now, reference, item.digest,
        ))
        if stored.id != event_id or stored.payload_ref != reference:
            raise EventConflict("legacy identity belongs to another original")
        if prior is not None:
            # Prior importers recorded the original path as an opaque locator.
            # Recognize exact historical replays without promoting them to current evidence.
            old = replace(version, provenance=(replace(source, locator=item.path),))
            if session.evidence.get_version(version_id, scope) not in (version, old):
                raise EventConflict("legacy identity has inconsistent stored provenance")
            return CommandResult(event_id, Outcome.REPLAYED, result_ref=version_id)
        owner = session.evidence.validate_source(source, scope)
        authorize(session.access.principal, session.access.grants, Action.READ, owner, now)
        session.evidence.create_artifact(Artifact(artifact_id, scope))
        session.evidence.append_version(version, scope)
        return CommandResult(event_id, result_ref=version_id)
