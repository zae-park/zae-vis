import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier
from uuid import UUID

import pytest

from zaevis.application.commands import CommandService
from zaevis.domain.command import Outcome
from zaevis.domain.core import Action, Actor, ActorKind, Grant, Scope, new_id
from zaevis.domain.evidence import Artifact, ArtifactVersion, Event, SourceRef
from zaevis.domain.legacy import ImportPlanChanged, ImportResult
from zaevis.domain.registry import BUILTIN_TYPES, Registry
from zaevis.domain.work import ProjectState
from zaevis.infrastructure import managed_files
from zaevis.infrastructure.backup import BackupService
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.legacy_import import LegacyImportService
from zaevis.infrastructure.managed_files import DATABASE_FILE, managed_path
from zaevis.infrastructure.schema import JsonSchemaValidator
from zaevis.infrastructure.settings import initialize_runtime
from zaevis.infrastructure.sqlite import migrate, transaction
from zaevis.ports.workspace import Workspace

_NOW = datetime(2026, 11, 30, tzinfo=UTC)
_SOURCE = "sources/git/2026-10-06.md"
_LOG = "log/2026-10.md"
_SESSION = "inbox/claude-sessions/2026-10-06_notes.md"
_AUDIO = "processed/audio/2026-10-06.wav"
_SUMMARY = "summaries/2026-10.md"
_PROJECT = "projects/demo.md"


@dataclass
class Setup:
    root: Path
    legacy: Path
    actor: Actor
    scope: Scope
    grants: dict[UUID, tuple[Grant, ...]]
    executor: SQLiteCommandExecutor
    importer: LegacyImportService
    commands: CommandService


def _put(root: Path, relative: str, content: str | bytes) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode() if isinstance(content, str) else content)


def _contents(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def setup(tmp_path: Path) -> Setup:
    base = tmp_path.resolve()
    root, legacy = base / "v2", base / "legacy"
    root.mkdir()
    legacy.mkdir()
    files = {
        _SOURCE: "# Synthetic git\n- abc1234\n",
        _LOG: "# Synthetic\n- 10-06 [[demo]] #done example (src: git 2026-10-06)\n"
              "- 10-07 #done example (src: missing 2026-10-07)\n- 13-40 invalid date\n",
        _SESSION: "# Synthetic note\n",
        _AUDIO: b"RIFF\x00\x00\x00\x00WAVEsynthetic",
        _SUMMARY: "# Synthetic summary\n",
        _PROJECT: "---\nstatus: example\n---\n# Demo\n",
        "processed/transcripts/2026-10-06_example.txt": "Synthetic transcript",
        "inbox/transcripts/credential.txt": "password=synthetic-excluded",
        "inbox/transcripts/not-utf8.txt": b"\xff\xfe",
        "inbox/transcripts/binary.exe": b"not executed",
        "log/2026-13.md": "malformed month",
        "log/bad-format.md": "unsupported name",
        ".state.md": "not scanned",
    }
    for path, content in files.items():
        _put(legacy, path, content)
    db = root / DATABASE_FILE
    migrate(db)
    initialize_runtime(db, adopt=True)
    scope = Scope(new_id())
    actor = Actor(new_id(), scope.workspace_id, ActorKind.USER)
    grants = {actor.id: tuple(Grant(actor.id, scope, action) for action in (
        Action.WRITE, Action.READ, Action.IMPORT_LEGACY,
    ))}

    def load(_: sqlite3.Connection, principal: Actor) -> tuple[Grant, ...]:
        return grants.get(principal.id, ())

    executor = SQLiteCommandExecutor(db, Registry(JsonSchemaValidator(), BUILTIN_TYPES), load, clock=lambda: _NOW)
    commands = CommandService(executor)
    commands.create_workspace(actor, "workspace", Workspace(scope.workspace_id, "Synthetic"))
    return Setup(root, legacy, actor, scope, grants, executor,
                 LegacyImportService(legacy, new_id(), root, executor, workspace_id=scope.workspace_id), commands)


def _count(root: Path, table: str) -> int:
    with transaction(root / DATABASE_FILE) as connection:
        row = connection.execute(f"SELECT count(*) FROM {table}").fetchone()
        assert row is not None
        return int(row[0])


def test_dry_run_is_read_only_with_provenance_and_format_report(setup: Setup) -> None:
    s = setup
    before = _contents(s.legacy)
    database = (s.root / DATABASE_FILE).read_bytes()
    selected = (_SOURCE, _LOG, _SESSION, _AUDIO, _SUMMARY, _PROJECT, "log/missing.md")
    report = s.importer.dry_run(s.actor, s.scope, selected)
    assert report.plan == s.importer.dry_run(s.actor, s.scope, tuple(reversed(selected))).plan
    assert report.expected_events == report.expected_artifacts == 6
    assert _LOG not in report.reference_proposal_candidates and _PROJECT in report.reference_proposal_candidates
    entries = {finding.path: finding for finding in report.files}
    item = entries[_SOURCE].item
    assert item is not None and item.digest == before[_SOURCE]
    assert entries[_SESSION].status == "selected"
    assert "line:2:unverified_source" in entries[_LOG].warnings
    assert "line:2:project_mapping_unconfirmed" in entries[_LOG].warnings
    assert "line:3:unresolved_source" in entries[_LOG].warnings
    assert "line:4:invalid_log_date" in entries[_LOG].warnings
    assert entries["log/2026-13.md"].status == "invalid"
    assert entries["log/missing.md"].status == "missing_or_outside_supported_layout"
    assert entries["inbox/transcripts/credential.txt"].status == "excluded"
    assert entries["inbox/transcripts/not-utf8.txt"].status == "invalid"
    assert entries["inbox/transcripts/binary.exe"].status == "unsupported"
    assert _contents(s.legacy) == before and (s.root / DATABASE_FILE).read_bytes() == database
    assert not (s.root / "objects").exists()


def test_repeated_and_concurrent_import_is_idempotent(setup: Setup) -> None:
    s = setup
    before = _contents(s.legacy)
    plan = s.importer.dry_run(s.actor, s.scope, (_SOURCE, _LOG)).plan
    with pytest.raises(ValueError, match="explicit approval"):
        s.importer.apply(s.actor, "unapproved", plan, "wrong")
    barrier = Barrier(2, timeout=5)

    def apply() -> ImportResult:
        barrier.wait()
        return s.importer.apply(s.actor, "same", plan, plan.plan_hash)

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(apply), pool.submit(apply)
        first = a.result(timeout=10)
        assert b.result(timeout=10) == first
    assert first.failed_path is None and len(first.receipts) == 2
    assert s.importer.apply(s.actor, "same", plan, plan.plan_hash) == first
    unrelated_request = s.importer.apply(s.actor, "different", plan, plan.plan_hash)
    assert all(receipt.result.outcome == Outcome.REPLAYED for receipt in unrelated_request.receipts)
    for table in ("event", "artifact_version", "artifact_version_source"):
        assert _count(s.root, table) == 2
    for table in ("knowledge_asset", "knowledge_proposal", "work_task", "project_state"):
        assert _count(s.root, table) == 0
    assert _count(s.root, "command_receipt") == _count(s.root, "command_audit") == 7
    assert _count(s.root, "outbox_event") == 3
    assert _contents(s.legacy) == before
    duplicate_report = s.importer.dry_run(s.actor, s.scope, (_SOURCE,))
    assert duplicate_report.expected_events == 0
    assert any(finding.path == _SOURCE and finding.status == "duplicate" for finding in duplicate_report.files)
    manifest = BackupService(s.root).backup(s.root.with_name("imported"))
    assert len(manifest.files) == 2 and manifest.completeness == "complete"


def test_changed_import_identity_and_stale_plan_are_rejected(setup: Setup) -> None:
    s = setup
    original = s.importer.dry_run(s.actor, s.scope, (_SOURCE,)).plan
    assert s.importer.apply(s.actor, "old", original, original.plan_hash).failed_path is None
    _put(s.legacy, _SOURCE, "New synthetic content")
    with pytest.raises(ImportPlanChanged):
        s.importer.apply(s.actor, "retry", original, original.plan_hash)
    report = s.importer.dry_run(s.actor, s.scope, (_SOURCE,))
    assert any(finding.path == _SOURCE and finding.status == "conflict" for finding in report.files)
    result = s.importer.apply(s.actor, "conflict", report.plan, report.plan.plan_hash)
    assert result.failed_path == _SOURCE and result.failure_code == "identity_conflict"
    assert _count(s.root, "event") == _count(s.root, "artifact_version") == 1
    assert (s.legacy / _SOURCE).read_text(encoding="utf-8") == "New synthetic content"


def test_import_recovers_after_filesystem_and_database_failures(
    setup: Setup, monkeypatch: pytest.MonkeyPatch,
) -> None:
    s = setup
    before = _contents(s.legacy)
    plan = s.importer.dry_run(s.actor, s.scope, (_SOURCE, _SUMMARY)).plan
    source, summary = plan.items
    publish = managed_files.ManagedFiles.publish

    def fail_publish(
        store: managed_files.ManagedFiles, stream: managed_files.BinaryIO, expected_digest: str,
        *, expected_size: int | None = None,
    ) -> str:
        if expected_digest == summary.digest:
            raise OSError("synthetic disk failure")
        return publish(store, stream, expected_digest, expected_size=expected_size)

    with monkeypatch.context() as patch:
        patch.setattr(managed_files.ManagedFiles, "publish", fail_publish)
        partial = s.importer.apply(s.actor, "resume", plan, plan.plan_hash)
    assert partial.failure_code == "file_io_failure" and len(partial.receipts) == 1
    assert (s.root / managed_path(source.digest)).exists()
    with transaction(s.root / DATABASE_FILE) as connection:
        connection.execute("""
            CREATE TRIGGER injected_error BEFORE INSERT ON command_audit
            WHEN NEW.operation = 'legacy.import'
            BEGIN SELECT RAISE(ABORT, 'synthetic'); END
        """)
    failed = s.importer.apply(s.actor, "resume", plan, plan.plan_hash)
    assert failed.failure_code == "database_integrity_error" and failed.receipts == partial.receipts
    assert (s.root / managed_path(summary.digest)).exists()
    assert _count(s.root, "event") == _count(s.root, "artifact_version") == 1
    with transaction(s.root / DATABASE_FILE) as connection:
        connection.execute("DROP TRIGGER injected_error")
    completed = s.importer.apply(s.actor, "resume", plan, plan.plan_hash)
    assert completed.failed_path is None and len(completed.receipts) == 2
    assert completed.receipts[0] == partial.receipts[0]
    assert _contents(s.legacy) == before


def test_import_permission_and_artifact_provenance_read_grant(setup: Setup) -> None:
    s = setup
    foreign = Scope(new_id())
    foreign_user = Actor(new_id(), foreign.workspace_id, ActorKind.USER)
    s.grants[foreign_user.id] = tuple(Grant(foreign_user.id, foreign, action) for action in (
        Action.WRITE, Action.READ, Action.IMPORT_LEGACY,
    ))
    s.commands.create_workspace(foreign_user, "foreign", Workspace(foreign.workspace_id, "Foreign"))
    agent = replace(s.actor, kind=ActorKind.AGENT)
    with pytest.raises(PermissionError):
        s.importer.dry_run(agent, s.scope, (_SOURCE,))
    with pytest.raises(PermissionError):
        s.importer.dry_run(s.actor, foreign, (_SOURCE,))
    with pytest.raises(PermissionError, match="dataset unavailable"):
        s.importer.dry_run(foreign_user, foreign, (_SOURCE,))
    plan = s.importer.dry_run(s.actor, s.scope, (_SOURCE,)).plan
    old_grants = s.grants[s.actor.id]
    s.grants[s.actor.id] = (Grant(s.actor.id, s.scope, Action.WRITE),)
    with pytest.raises(PermissionError):
        s.importer.apply(s.actor, "unpermitted", plan, plan.plan_hash)
    assert not (s.root / "objects").exists()
    s.grants[s.actor.id] = old_grants

    project, sibling = (Scope(s.scope.workspace_id, new_id()) for _ in range(2))
    for scope in (project, sibling):
        s.commands.create_project(s.actor, str(scope.project_id), ProjectState(scope, "Synthetic"))
    digest = "b" * 64
    parent_event = Event(new_id(), s.scope, "synthetic", "parent", "note", _NOW, _NOW, "external", digest)
    parent_id = s.commands.ingest_event(s.actor, "parent", parent_event).result.target_id
    sibling_id = s.commands.ingest_event(s.actor, "sibling", replace(
        parent_event, scope=sibling, external_id="sibling",
    )).result.target_id
    foreign_id = s.commands.ingest_event(foreign_user, "foreign", replace(
        parent_event, scope=foreign,
    )).result.target_id
    artifact = Artifact(new_id(), project)
    s.commands.create_artifact(s.actor, "artifact", artifact)
    version = ArtifactVersion(new_id(), artifact.id, digest, "text/plain", "ref",
                              (SourceRef("whole", digest, event_id=parent_id),))
    s.grants[s.actor.id] = tuple(Grant(s.actor.id, project, action) for action in (Action.WRITE, Action.READ))
    with pytest.raises(PermissionError):
        s.commands.append_artifact(s.actor, "parent-ref", project, version)
    s.grants[s.actor.id] = old_grants
    s.commands.append_artifact(s.actor, "parent-ref", project, version)
    for target in (sibling_id, foreign_id):
        wrong = replace(version, id=new_id(), provenance=(replace(version.provenance[0], event_id=target),))
        with pytest.raises(PermissionError, match="outside consumer scope"):
            s.commands.append_artifact(s.actor, "wrong-ref", project, wrong)


def test_legacy_reports_links_without_following_them(setup: Setup) -> None:
    s = setup
    link = s.legacy / "inbox" / "transcripts" / "symlink.txt"
    try:
        link.symlink_to(s.legacy / _SOURCE)
    except (OSError, NotImplementedError):
        pytest.skip("creating symlinks is unavailable")
    report = s.importer.dry_run(s.actor, s.scope, ("inbox/transcripts/symlink.txt", "../v2/canonical.sqlite3"))
    assert not report.plan.items
    entries = {finding.path: finding for finding in report.files}
    assert entries["inbox/transcripts/symlink.txt"].status == "invalid"
    assert entries["../v2/canonical.sqlite3"].status == "missing_or_outside_supported_layout"


def test_managed_file_publish_failure_cleans_staging(
    setup: Setup, monkeypatch: pytest.MonkeyPatch,
) -> None:
    s = setup
    plan = s.importer.dry_run(s.actor, s.scope, (_SOURCE,)).plan

    def fail_link(_: Path, __: Path) -> None:
        raise OSError("synthetic publish failure")

    with monkeypatch.context() as patch:
        patch.setattr(managed_files.os, "link", fail_link)
        result = s.importer.apply(s.actor, "publish-retry", plan, plan.plan_hash)
    assert result.failure_code == "file_io_failure" and _count(s.root, "event") == 0
    assert not tuple((s.root / "objects").rglob(".staging-*"))
    assert not (s.root / managed_path(plan.items[0].digest)).exists()
    assert s.importer.apply(s.actor, "publish-retry", plan, plan.plan_hash).failure_code is None


def test_whole_legacy_plan_key_and_hidden_scope_collision(setup: Setup) -> None:
    from zaevis.domain.command import IdempotencyConflict

    s = setup
    plan = s.importer.dry_run(s.actor, s.scope, (_SOURCE,)).plan
    assert s.importer.apply(s.actor, "batch-key", plan, plan.plan_hash).failure_code is None
    other = s.importer.dry_run(s.actor, s.scope, (_LOG,)).plan
    with pytest.raises(IdempotencyConflict):
        s.importer.apply(s.actor, "batch-key", other, other.plan_hash)
    assert _count(s.root, "event") == 1

    project_a, project_b = (Scope(s.scope.workspace_id, new_id()) for _ in range(2))
    for scope in (project_a, project_b):
        s.commands.create_project(s.actor, str(scope.project_id), ProjectState(scope, "Synthetic"))
    first = s.importer.dry_run(s.actor, project_a, (_SUMMARY,)).plan
    s.importer.apply(s.actor, "first-project", first, first.plan_hash)
    s.grants[s.actor.id] = tuple(Grant(s.actor.id, project_b, action) for action in (
        Action.IMPORT_LEGACY, Action.READ,
    ))
    dry = s.importer.dry_run(s.actor, project_b, (_SUMMARY,))
    assert str(project_a.project_id) not in repr(dry)
    assert any(item.path == _SUMMARY and item.status == "identity_conflict_unavailable" for item in dry.files)
