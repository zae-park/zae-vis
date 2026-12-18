"""Resolve and verify authorized local managed evidence for extraction."""

from __future__ import annotations

import re
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING

from zaevis.domain.core import Actor, Scope, require_source_read
from zaevis.domain.evidence import SourceRef, SourceStatus, SourceTarget
from zaevis.infrastructure.managed_files import (
    MANAGED_PREFIX,
    managed_path,
    open_relative,
)
from zaevis.ports.command import CommandSession
from zaevis.ports.evidence import ProvenanceLimit
from zaevis.ports.extraction import ExtractionRequest, ExtractionSourceError, IssueCode

if TYPE_CHECKING:
    from zaevis.infrastructure.command import SQLiteCommandExecutor


def inspect_source(
    session: CommandSession, scope: Scope, source: SourceRef, *,
    ancestor: Callable[[str, str], None] | None = None,
) -> tuple[str, str, SourceStatus]:
    """Resolve the source and require visibility of the complete explicit provenance."""
    target = SourceTarget.from_ref(source)
    queue = [target]
    seen: set[SourceTarget] = set()
    budget = 1024
    storage: tuple[str, str] | None = None
    while queue:
        parent = queue.pop()
        if parent in seen:
            continue
        seen.add(parent)
        if len(seen) > 256:
            raise ExtractionSourceError(IssueCode.LIMIT_EXCEEDED)
        reference, digest, provenance = source_storage(session, scope, parent, provenance_limit=budget)
        budget -= len(provenance)
        if parent == target:
            storage = reference, digest
        elif ancestor is not None:
            ancestor(reference, digest)
        queue.extend(SourceTarget.from_ref(source) for source in provenance)
    assert storage is not None
    return (*storage, session.evidence.current_status(target, scope))

def source_storage(
    session: CommandSession, scope: Scope, target: SourceTarget, *, provenance_limit: int,
) -> tuple[str, str, tuple[SourceRef, ...]]:
    owner = session.evidence.validate_source(target, scope)
    access = session.access
    require_source_read(access.principal, access.grants, owner, access.now)
    if target.event_id is not None:
        event = session.evidence.get_event(target.event_id, scope)
        if event is None:
            raise ExtractionSourceError(IssueCode.SOURCE_UNAVAILABLE)
        if event.redaction is not None:
            raise ExtractionSourceError(IssueCode.PROTECTED_SOURCE)
        return event.payload_ref, event.payload_hash, ()
    try:
        version = session.evidence.get_version(target.id, scope, provenance_limit=provenance_limit)
    except ProvenanceLimit:
        raise ExtractionSourceError(IssueCode.LIMIT_EXCEEDED) from None
    if version is None:
        raise ExtractionSourceError(IssueCode.SOURCE_UNAVAILABLE)
    return version.storage_ref, version.digest, version.provenance


class SQLiteExtractionSource:
    def __init__(self, reader: SQLiteCommandExecutor) -> None:
        self._reader = reader

    def _metadata(self, actor: Actor, request: ExtractionRequest) -> tuple[str, str]:
        def resolve(session: CommandSession) -> tuple[str, str]:
            reference, digest, status = inspect_source(session, request.scope, request.source)
            if status != SourceStatus.ACTIVE:
                raise ExtractionSourceError(IssueCode.SOURCE_INACTIVE, status)
            return reference, digest

        try:
            return self._reader.read(actor, request.scope, resolve)
        except (ValueError, PermissionError):
            raise ExtractionSourceError(IssueCode.SOURCE_UNAVAILABLE) from None

    def recheck(self, actor: Actor, request: ExtractionRequest) -> None:
        self._metadata(actor, request)

    def load(self, actor: Actor, request: ExtractionRequest) -> bytes:
        reference, digest = self._metadata(actor, request)
        return read_managed_source(self._reader.database_path.parent, request.source, reference, digest,
                                   request.max_bytes)


def read_managed_source(root: Path, ref: SourceRef, reference: str, digest: str, max_bytes: int) -> bytes:
    return verify_observation(ref, verified_managed_bytes(root, reference, digest, max_bytes))


def verified_managed_bytes(root: Path, reference: str, digest: str, max_bytes: int) -> bytes:
    if reference != MANAGED_PREFIX + digest:
        raise ExtractionSourceError(IssueCode.UNMANAGED_SOURCE, SourceStatus.ACTIVE)
    try:
        with open_relative(root, managed_path(digest)) as source:
            data = source.read(max_bytes + 1)
    except (OSError, ValueError):
        raise ExtractionSourceError(IssueCode.INTEGRITY_MISMATCH, SourceStatus.ACTIVE) from None
    if len(data) > max_bytes:
        raise ExtractionSourceError(IssueCode.LIMIT_EXCEEDED, SourceStatus.ACTIVE)
    if sha256(data).hexdigest() != digest:
        raise ExtractionSourceError(IssueCode.INTEGRITY_MISMATCH, SourceStatus.ACTIVE)
    return data


def verify_observation(ref: SourceRef, data: bytes) -> bytes:
    locator = ref.locator
    if locator != "whole":
        match = re.fullmatch(r"bytes:(0|[1-9][0-9]{0,6}):(0|[1-9][0-9]{0,6})", locator)
        if match is None:
            raise ExtractionSourceError(IssueCode.INVALID_LOCATOR, SourceStatus.ACTIVE)
        start, end = map(int, match.groups())
        if not 0 <= start < end <= len(data):
            raise ExtractionSourceError(IssueCode.INVALID_LOCATOR, SourceStatus.ACTIVE)
        data = data[start:end]
    if sha256(data).hexdigest() != ref.observed_hash:
        raise ExtractionSourceError(IssueCode.INTEGRITY_MISMATCH, SourceStatus.ACTIVE)
    return data
