"""Resolve and verify authorized local managed evidence for extraction."""

import re
from hashlib import sha256

from zaevis.domain.core import Actor, require_source_read
from zaevis.domain.evidence import SourceStatus, SourceTarget
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.managed_files import (
    MANAGED_PREFIX,
    managed_path,
    open_relative,
)
from zaevis.ports.command import CommandSession
from zaevis.ports.extraction import ExtractionRequest, ExtractionSourceError, IssueCode


class SQLiteExtractionSource:
    def __init__(self, reader: SQLiteCommandExecutor) -> None:
        self._reader = reader

    def _metadata(self, actor: Actor, request: ExtractionRequest) -> tuple[str, str]:
        def resolve(session: CommandSession) -> tuple[str, str]:
            target = SourceTarget.from_ref(request.source)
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
                owner = session.evidence.validate_source(parent, request.scope)
                access = session.access
                require_source_read(access.principal, access.grants, owner, access.now)
                if parent.event_id is not None:
                    event = session.evidence.get_event(parent.event_id, request.scope)
                    if event is None:
                        raise ExtractionSourceError(IssueCode.SOURCE_UNAVAILABLE)
                    if event.redaction is not None:
                        raise ExtractionSourceError(IssueCode.PROTECTED_SOURCE)
                    if parent == target:
                        storage = event.payload_ref, event.payload_hash
                else:
                    version = session.evidence.get_version(parent.id, request.scope)
                    if version is None:
                        raise ExtractionSourceError(IssueCode.SOURCE_UNAVAILABLE)
                    if parent == target:
                        storage = version.storage_ref, version.digest
                    queue.extend(SourceTarget.from_ref(source) for source in version.provenance)
            if session.evidence.current_status(target, request.scope) != SourceStatus.ACTIVE:
                raise ExtractionSourceError(IssueCode.SOURCE_INACTIVE)
            assert storage is not None
            return storage

        try:
            return self._reader.read(actor, request.scope, resolve)
        except (ValueError, PermissionError):
            raise ExtractionSourceError(IssueCode.SOURCE_UNAVAILABLE) from None

    def recheck(self, actor: Actor, request: ExtractionRequest) -> None:
        self._metadata(actor, request)

    def load(self, actor: Actor, request: ExtractionRequest) -> bytes:
        reference, digest = self._metadata(actor, request)
        if reference != MANAGED_PREFIX + digest:
            raise ExtractionSourceError(IssueCode.UNMANAGED_SOURCE)
        try:
            with open_relative(self._reader.database_path.parent, managed_path(digest)) as source:
                data = source.read(request.max_bytes + 1)
        except (OSError, ValueError):
            raise ExtractionSourceError(IssueCode.INTEGRITY_MISMATCH) from None
        if len(data) > request.max_bytes:
            raise ExtractionSourceError(IssueCode.LIMIT_EXCEEDED)
        if sha256(data).hexdigest() != digest:
            raise ExtractionSourceError(IssueCode.INTEGRITY_MISMATCH)
        locator = request.source.locator
        if locator != "whole":
            match = re.fullmatch(r"bytes:(0|[1-9][0-9]{0,6}):(0|[1-9][0-9]{0,6})", locator)
            if match is None:
                raise ExtractionSourceError(IssueCode.INVALID_LOCATOR)
            start, end = map(int, match.groups())
            if not 0 <= start < end <= len(data):
                raise ExtractionSourceError(IssueCode.INVALID_LOCATOR)
            data = data[start:end]
        if sha256(data).hexdigest() != request.source.observed_hash:
            raise ExtractionSourceError(IssueCode.INTEGRITY_MISMATCH)
        return data
