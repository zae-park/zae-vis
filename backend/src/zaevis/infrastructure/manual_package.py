"""Selected, unsigned Event and Artifact packages for a trusted local operator."""

import hashlib
import json
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import UUID, uuid5

from pydantic import AwareDatetime, BaseModel, ConfigDict

from zaevis.domain.command import (
    CommandEnvelope,
    CommandResult,
    Operation,
    Outcome,
    Receipt,
    canonical_hash,
)
from zaevis.domain.core import Action, Actor, ActorKind, Scope, authorize, new_id
from zaevis.domain.evidence import (
    Artifact,
    ArtifactVersion,
    Event,
    SourceInactive,
    SourceRef,
    SourceStatus,
    SourceTarget,
    require_digest,
)
from zaevis.infrastructure.backup import (
    FileEntry,
    copy_verified_entry,
    publish_bundle,
    write_synced_text,
)
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.managed_files import (
    DATABASE_FILE,
    MANAGED_PREFIX,
    ManagedFiles,
    checked_root,
    disjoint,
    managed_path,
    measure,
    open_relative,
    sync_directory,
)
from zaevis.ports.command import CommandSession
from zaevis.ports.evidence import EventConflict

_MANIFEST = "package.json"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class PackageScope(_Model):
    workspace_id: UUID
    project_id: UUID | None

    def value(self) -> Scope:
        return Scope(self.workspace_id, self.project_id)


class PackageEvent(_Model):
    id: UUID
    event_kind: str
    occurred_at: AwareDatetime
    digest: str


class PackageSource(_Model):
    event_id: UUID
    observed_hash: str


class PackageVersion(_Model):
    id: UUID
    artifact_id: UUID
    digest: str
    media_type: str
    sources: tuple[PackageSource, ...]


class PackageExclusion(_Model):
    id: UUID
    kind: Literal["event", "artifact_version"]
    reason: Literal["unmanaged_content", "unsupported_or_unselected_source", "redaction_unsupported"]


class PackageManifest(_Model):
    format_version: Literal[1]
    schema_version: Literal[1]
    authenticity: Literal["unsigned"]
    package_id: UUID
    created_at: AwareDatetime
    source_scope: PackageScope
    created_by: UUID
    events: tuple[PackageEvent, ...]
    versions: tuple[PackageVersion, ...]
    files: tuple[FileEntry, ...]
    exclusions: tuple[PackageExclusion, ...]


class PackageDryRun(_Model):
    package_id: UUID
    target: PackageScope
    plan_hash: str
    status: Literal["ready", "duplicate", "conflict"]
    event_count: int
    version_count: int
    exclusions: tuple[PackageExclusion, ...]


def _owned(session: CommandSession, scope: Scope) -> None:
    access = session.access
    authorize(access.principal, access.grants, Action.READ, scope, access.now)


def _protected_lineage(session: CommandSession, scope: Scope, version: ArtifactVersion) -> bool:
    """Check all owners before revealing even an exclusion reason."""
    pending = [(scope, version)]
    seen: set[UUID] = {version.id}
    protected = False
    budget = 1024
    while pending:
        consumer, item = pending.pop()
        budget -= len(item.provenance)
        if budget < 0 or len(seen) > 256:
            raise PermissionError("package resource unavailable")
        for source in item.provenance:
            owner = session.evidence.validate_source(source, consumer)
            _owned(session, owner)
            if source.event_id is not None:
                event = session.evidence.get_event(source.event_id, owner)
                if event is None:
                    raise PermissionError("package resource unavailable")
                protected |= event.redaction is not None
            elif source.artifact_version_id is not None:
                if source.artifact_version_id in seen:
                    continue
                seen.add(source.artifact_version_id)
                parent = session.evidence.get_version(source.artifact_version_id, owner, provenance_limit=budget)
                if parent is None:
                    raise PermissionError("package resource unavailable")
                pending.append((owner, parent))
    return protected


def _scope_model(scope: Scope) -> PackageScope:
    if scope.task_id is not None:
        raise ValueError("manual package requires workspace or project scope")
    return PackageScope(workspace_id=scope.workspace_id, project_id=scope.project_id)


def _manifest_digest(manifest: PackageManifest) -> str:
    return hashlib.sha256(manifest.model_dump_json().encode("utf-8")).hexdigest()


def _id(manifest: PackageManifest, scope: Scope, kind: str, original: UUID) -> UUID:
    return uuid5(manifest.package_id, canonical_hash((scope.workspace_id, kind, original)))


def _canonical_paths(events: tuple[PackageEvent, ...], versions: tuple[PackageVersion, ...]) -> tuple[str, ...]:
    return tuple(sorted({managed_path(item.digest) for item in (*events, *versions)}))


def _read_manifest(directory: Path) -> PackageManifest:
    with open_relative(directory, _MANIFEST) as handle:
        raw = handle.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("package manifest too large")

    def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate package manifest key")
        return result

    json.loads(raw, object_pairs_hook=unique)
    manifest = PackageManifest.model_validate_json(raw)
    event_ids = {event.id for event in manifest.events}
    if len(event_ids) != len(manifest.events) or len({item.id for item in manifest.versions}) != len(manifest.versions):
        raise ValueError("duplicate package resource")
    paths = _canonical_paths(manifest.events, manifest.versions)
    if not paths or tuple(item.path for item in manifest.files) != paths:
        raise ValueError("package file inventory disagrees with selected resources")
    for item in manifest.files:
        if item.path != managed_path(item.sha256):
            raise ValueError("invalid package file path")
    for version in manifest.versions:
        if not version.media_type.strip():
            raise ValueError("invalid package media type")
        for source in version.sources:
            if source.event_id not in event_ids:
                raise ValueError("missing selected package source")
            require_digest(source.observed_hash)
    if any(not event.event_kind.strip() for event in manifest.events):
        raise ValueError("invalid package event kind")
    return manifest


class ManualPackageService:
    def __init__(self, data_root: Path, executor: SQLiteCommandExecutor) -> None:
        self._files = ManagedFiles(data_root)
        if executor.database_path != self._files.root / DATABASE_FILE:
            raise ValueError("package files and database must share the v2 root")
        self._executor = executor

    def export(
        self, actor: Actor, scope: Scope, destination: Path, *,
        events: tuple[UUID, ...] = (), versions: tuple[UUID, ...] = (),
    ) -> PackageManifest:
        if actor.kind != ActorKind.USER:
            raise PermissionError("manual package export requires a user principal")
        source_scope = _scope_model(scope)
        destination = checked_root(destination.parent) / destination.name
        disjoint(self._files.root, destination)
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(destination)
        if not 1 <= len(events) + len(versions) <= 100:
            raise ValueError("select between one and 100 package resources")
        if len(set(events)) != len(events) or len(set(versions)) != len(versions):
            raise ValueError("duplicate package selection")

        def select(session: CommandSession) -> tuple[
            tuple[PackageEvent, ...], tuple[PackageVersion, ...], tuple[PackageExclusion, ...],
        ]:
            selected_events: list[PackageEvent] = []
            selected_versions: list[PackageVersion] = []
            exclusions: list[PackageExclusion] = []
            for id_ in sorted(events):
                item = session.evidence.get_event(id_, scope)
                if item is None or item.scope != scope:
                    raise PermissionError("package resource unavailable")
                _owned(session, item.scope)
                if session.evidence.current_status(SourceTarget(event_id=id_), scope) != SourceStatus.ACTIVE:
                    raise SourceInactive("package cannot transfer inactive evidence")
                if item.redaction is not None:
                    exclusions.append(PackageExclusion(id=id_, kind="event", reason="redaction_unsupported"))
                elif item.payload_ref != MANAGED_PREFIX + item.payload_hash:
                    exclusions.append(PackageExclusion(id=id_, kind="event", reason="unmanaged_content"))
                else:
                    selected_events.append(PackageEvent(id=id_, event_kind=item.event_kind,
                                                        occurred_at=item.occurred_at, digest=item.payload_hash))
            event_ids = {entry.id for entry in selected_events}
            for id_ in sorted(versions):
                version = session.evidence.get_version(id_, scope, provenance_limit=1024)
                if version is None:
                    raise PermissionError("package resource unavailable")
                owner = session.evidence.get_artifact(version.artifact_id, scope)
                if owner is None or owner.scope != scope:
                    raise PermissionError("package resource unavailable")
                _owned(session, owner.scope)
                protected = _protected_lineage(session, scope, version)
                if session.evidence.current_status(SourceTarget(artifact_version_id=id_), scope) != SourceStatus.ACTIVE:
                    raise SourceInactive("package cannot transfer inactive evidence")
                if protected:
                    exclusions.append(PackageExclusion(
                        id=id_, kind="artifact_version", reason="redaction_unsupported",
                    ))
                elif version.storage_ref != MANAGED_PREFIX + version.digest:
                    exclusions.append(PackageExclusion(id=id_, kind="artifact_version", reason="unmanaged_content"))
                elif any(source.event_id not in event_ids for source in version.provenance):
                    exclusions.append(PackageExclusion(id=id_, kind="artifact_version",
                                                       reason="unsupported_or_unselected_source"))
                else:
                    refs = tuple(PackageSource(event_id=source.event_id, observed_hash=source.observed_hash)
                                 for source in version.provenance if source.event_id is not None)
                    selected_versions.append(PackageVersion(id=id_, artifact_id=version.artifact_id,
                                                          digest=version.digest, media_type=version.media_type,
                                                          sources=refs))
            return tuple(selected_events), tuple(selected_versions), tuple(exclusions)

        entries, artifacts, exclusions = self._executor.read(actor, scope, select)
        paths = _canonical_paths(entries, artifacts)
        if not paths:
            if any(exclusion.reason == "redaction_unsupported" for exclusion in exclusions):
                raise ValueError("package v1 cannot export the selected redaction-protected content")
            raise ValueError("selection has no supported managed originals")
        with TemporaryDirectory(prefix=".package-", dir=destination.parent) as temporary:
            stage = Path(temporary)
            files: list[FileEntry] = []
            for relative in paths:
                digest = relative.rsplit("/", 1)[-1]
                with open_relative(self._files.root, relative) as source:
                    size, actual = measure(source)
                if digest != actual:
                    raise ValueError("managed file checksum mismatch")
                entry = FileEntry(path=relative, size=size, sha256=digest)
                copy_verified_entry(self._files.root, stage, entry)
                sync_directory((stage / relative).parent)
                sync_directory((stage / relative).parent.parent)
                files.append(entry)
            manifest = PackageManifest(
                format_version=1, schema_version=1, authenticity="unsigned", package_id=new_id(),
                created_at=datetime.now(UTC), source_scope=source_scope, created_by=actor.id,
                events=entries, versions=artifacts, files=tuple(files), exclusions=exclusions,
            )
            write_synced_text(stage / _MANIFEST, manifest.model_dump_json())
            publish_bundle(stage, destination, _MANIFEST)
        return manifest

    def inspect(self, directory: Path) -> PackageManifest:
        directory = checked_root(directory)
        disjoint(self._files.root, directory)
        manifest = _read_manifest(directory)
        for item in manifest.files:
            with open_relative(directory, item.path) as stream:
                if measure(stream, limit=item.size) != (item.size, item.sha256):
                    raise ValueError("package file checksum mismatch")
        return manifest

    def dry_run(self, actor: Actor, target: Scope, directory: Path) -> PackageDryRun:
        mapping = _scope_model(target)
        self._executor.inspect_import(actor, target, lambda _: None, operation=Operation.PACKAGE_IMPORT)
        manifest = self.inspect(directory)
        digest = _manifest_digest(manifest)
        marker_id = _id(manifest, target, "manifest", manifest.package_id)

        def inspect_identity(session: CommandSession) -> PackageDryRun:
            event = session.evidence.get_event(marker_id, target)
            status: Literal["ready", "duplicate", "conflict"] = "ready"
            if event is not None:
                status = "duplicate" if event.scope == target and event.payload_hash == digest else "conflict"
            elif session.evidence.event_identity_outside_scope(marker_id, target):
                status = "conflict"
            return PackageDryRun(package_id=manifest.package_id, target=mapping,
                                 plan_hash=canonical_hash((target, digest)), status=status,
                                 event_count=len(manifest.events), version_count=len(manifest.versions),
                                 exclusions=manifest.exclusions)

        return self._executor.inspect_import(actor, target, inspect_identity, operation=Operation.PACKAGE_IMPORT)

    def apply(
        self, actor: Actor, target: Scope, directory: Path, request_key: str, approved_hash: str,
    ) -> Receipt:
        _scope_model(target)
        self._executor.inspect_import(actor, target, lambda _: None, operation=Operation.PACKAGE_IMPORT)
        manifest = self.inspect(directory)
        digest = _manifest_digest(manifest)
        if approved_hash != canonical_hash((target, digest)):
            raise ValueError("explicit approval of the mapped package is required")
        envelope = CommandEnvelope(request_key, target, Operation.PACKAGE_IMPORT, approved_hash)
        if manifest.package_id.int == 0:
            raise ValueError("invalid package identity")
        for item in manifest.files:
            with open_relative(directory, item.path) as stream:
                self._files.publish(stream, item.sha256, expected_size=item.size)
        manifest_bytes = manifest.model_dump_json().encode("utf-8")
        marker_ref = self._files.publish(BytesIO(manifest_bytes), digest, expected_size=len(manifest_bytes))
        return self._executor.execute(actor, envelope, lambda session: self._persist(
            session, target, manifest, digest, marker_ref,
        ))

    @staticmethod
    def _persist(
        session: CommandSession, scope: Scope, manifest: PackageManifest, digest: str, marker_ref: str,
    ) -> CommandResult:
        now = session.access.now
        namespace = f"package:{manifest.package_id}"
        marker_id = _id(manifest, scope, "manifest", manifest.package_id)
        prior = session.evidence.get_event(marker_id, scope)
        marker = session.evidence.ingest_event(Event(
            marker_id, scope, namespace, "manifest", "package.import", now, now, marker_ref, digest,
        ))
        if marker.id != marker_id or marker.payload_ref != marker_ref:
            raise EventConflict("package identity has incompatible history")
        if prior is not None:
            return CommandResult(marker_id, Outcome.REPLAYED)
        for event in manifest.events:
            session.evidence.ingest_event(Event(
                _id(manifest, scope, "event", event.id), scope, namespace, f"event:{event.id}",
                event.event_kind, event.occurred_at, now, MANAGED_PREFIX + event.digest, event.digest,
            ))
        for version in manifest.versions:
            artifact_id = _id(manifest, scope, "artifact", version.artifact_id)
            if session.evidence.get_artifact(artifact_id, scope) is None:
                session.evidence.create_artifact(Artifact(artifact_id, scope))
            refs = tuple(SourceRef("package-event", source.observed_hash,
                                   event_id=_id(manifest, scope, "event", source.event_id))
                         for source in version.sources)
            session.evidence.append_version(ArtifactVersion(
                _id(manifest, scope, "version", version.id), artifact_id, version.digest,
                version.media_type, MANAGED_PREFIX + version.digest, refs,
            ), scope)
        return CommandResult(marker_id)
