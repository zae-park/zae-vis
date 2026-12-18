"""Bounded proof of managed bytes and each explicit observation in a source graph."""

from pathlib import Path

from zaevis.domain.core import Scope
from zaevis.domain.evidence import SourceInactive, SourceRef, SourceStatus, SourceTarget
from zaevis.infrastructure.extraction import (
    source_storage,
    verified_managed_bytes,
    verify_observation,
)
from zaevis.infrastructure.managed_files import MANAGED_PREFIX
from zaevis.ports.command import CommandSession
from zaevis.ports.extraction import ExtractionSourceError, IssueCode

_FILE_LIMIT = 256 * 1024
_TOTAL_LIMIT = 1024 * 1024


def verify_activation_evidence(
    session: CommandSession, scope: Scope, sources: tuple[SourceRef, ...], root: Path,
) -> None:
    if not 1 <= len(sources) <= 8:
        raise ExtractionSourceError(IssueCode.LIMIT_EXCEEDED)
    queue = list(sources)
    edge_count = len(queue)
    verified: set[SourceRef] = set()
    targets: dict[SourceTarget, bytes] = {}
    objects: dict[str, bytes] = {}
    remaining = _TOTAL_LIMIT
    while queue:
        ref = queue.pop()
        if ref in verified:
            continue
        target = SourceTarget.from_ref(ref)
        data = targets.get(target)
        if data is None:
            if len(targets) >= 64:
                raise ExtractionSourceError(IssueCode.LIMIT_EXCEEDED)
            reference, digest, provenance = source_storage(session, scope, target, provenance_limit=128 - edge_count)
            if reference != MANAGED_PREFIX + digest:
                raise ExtractionSourceError(IssueCode.UNMANAGED_SOURCE)
            data = objects.get(digest)
            if data is None:
                data = verified_managed_bytes(root, reference, digest, min(remaining, _FILE_LIMIT))
                remaining -= len(data)
                objects[digest] = data
            targets[target] = data
            edge_count += len(provenance)
            if edge_count > 128:
                raise ExtractionSourceError(IssueCode.LIMIT_EXCEEDED)
            queue.extend(provenance)
        verify_observation(ref, data)
        verified.add(ref)
    for ref in sources:
        if session.evidence.current_status(SourceTarget.from_ref(ref), scope) != SourceStatus.ACTIVE:
            raise SourceInactive("activation provenance is inactive")
