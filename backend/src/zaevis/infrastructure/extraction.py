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
    storage: tuple[str, str] | None = None
    while queue:
        parent = queue.pop()
        if parent in seen:
            continue
        seen.add(parent)
        if len(seen) > 256:
            raise ExtractionSourceError(IssueCode.LIMIT_EXCEEDED)
        owner = session.evidence.validate_source(parent, scope)
        access = session.access
        require_source_read(access.principal, access.grants, owner, access.now)
        if parent.event_id is not None:
            event = session.evidence.get_event(parent.event_id, scope)
            if event is None:
                raise ExtractionSourceError(IssueCode.SOURCE_UNAVAILABLE)
            if event.redaction is not None:
                raise ExtractionSourceError(IssueCode.PROTECTED_SOURCE)
            if parent == target:
                storage = event.payload_ref, event.payload_hash
            elif ancestor is not None:
                ancestor(event.payload_ref, event.payload_hash)
        else:
            version = session.evidence.get_version(parent.id, scope)
            if version is None:
                raise ExtractionSourceError(IssueCode.SOURCE_UNAVAILABLE)
            if parent == target:
                storage = version.storage_ref, version.digest
            elif ancestor is not None:
                ancestor(version.storage_ref, version.digest)
            queue.extend(SourceTarget.from_ref(source) for source in version.provenance)
    assert storage is not None
    return (*storage, session.evidence.current_status(target, scope))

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
