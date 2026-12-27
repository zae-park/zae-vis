"""Current evidence in the caller's transaction. Never follow external references."""

import os
import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from uuid import UUID

from zaevis.domain.core import ReferenceUnavailable, Scope, require_source_read
from zaevis.domain.evidence import ArtifactVersion, SourceRef, SourceTarget
from zaevis.infrastructure.managed_files import (
    MANAGED_PREFIX,
    managed_path,
    open_relative,
)
from zaevis.ports.evidence import EvidenceRepository
from zaevis.ports.work import WorkAccess


def observation_range(locator: str, size: int) -> tuple[int, int]:
    if locator == "whole":
        return 0, size
    match = re.fullmatch(r"bytes:(0|[1-9][0-9]{0,6}):(0|[1-9][0-9]{0,6})", locator)
    if not match:
        raise ValueError
    start, end = map(int, match.groups())
    if not 0 <= start < end <= size:
        raise ValueError
    return start, end


CONTENT_LIMIT = 65536


@dataclass(frozen=True, slots=True)
class Selection:
    locator: str
    observed_hash: str | None
    content: bool


@dataclass(frozen=True, slots=True)
class Observation:
    length: int
    digest: str
    content: bytes | None


def check_bytes(
    root: Path,
    reference: str,
    digest: str,
    source: SourceTarget | SourceRef,
    selection: Selection | None = None,
) -> Observation:
    if reference != MANAGED_PREFIX + digest:
        raise ValueError
    with open_relative(root, managed_path(digest)) as stream:
        size = os.fstat(stream.fileno()).st_size
        locator = source.locator if isinstance(source, SourceRef) else "whole"
        start, end = observation_range(
            selection.locator if selection else locator, size
        )
        # Still verify oversized observations and their provenance before disclosing size.
        buffer = (
            bytearray()
            if selection and selection.content and end - start <= CONTENT_LIMIT
            else None
        )
        full, observed = sha256(), sha256()
        offset = 0
        while offset < size:
            chunk = stream.read(min(1024 * 1024, size - offset))
            if not chunk:
                raise ValueError
            full.update(chunk)
            if offset < end and offset + len(chunk) > start:
                part = chunk[max(0, start - offset) : end - offset]
                observed.update(part)
                if buffer is not None:
                    buffer.extend(part)
            offset += len(chunk)
        if stream.read(1) or full.hexdigest() != digest:
            raise ValueError
        expected = source.observed_hash if isinstance(source, SourceRef) else None
        if selection:
            expected = selection.observed_hash
        if expected is not None and observed.hexdigest() != expected:
            raise ValueError
        return Observation(
            end - start,
            observed.hexdigest(),
            bytes(buffer) if buffer is not None else None,
        )


def _verify(
    repo: EvidenceRepository,
    root: Path,
    scope: Scope,
    sources: tuple[SourceRef | SourceTarget, ...],
    access: WorkAccess,
    selection: Selection | None = None,
) -> tuple[ArtifactVersion, Observation] | None:
    remaining = 256
    selected: tuple[ArtifactVersion, Observation] | None = None

    def visit(
        source: SourceRef | SourceTarget, consumer: Scope, path: frozenset[UUID]
    ) -> None:
        nonlocal remaining, selected
        remaining -= 1
        if remaining < 0 or len(path) >= 32:
            raise ValueError
        target = (
            SourceTarget.from_ref(source) if isinstance(source, SourceRef) else source
        )
        owner = repo.validate_source(target, consumer)
        require_source_read(access.principal, access.grants, owner, access.now)
        # Each edge is visited, so a direct decision check also covers inherited invalidity.
        if repo.source_decision(target, consumer) is not None:
            raise ValueError
        if target.event_id is not None:
            event = repo.get_event(target.id, consumer)
            if event is None or event.redaction is not None:
                raise ValueError
            check_bytes(root, event.payload_ref, event.payload_hash, source)
            return
        if target.id in path:
            raise ValueError
        version = repo.get_version(target.id, consumer, provenance_limit=remaining)
        if version is None:
            raise ValueError
        observation = check_bytes(
            root,
            version.storage_ref,
            version.digest,
            source,
            selection if not path else None,
        )
        if selection and not path:
            selected = (version, observation)
        for parent in version.provenance:
            visit(parent, owner, path | {target.id})

    for source in sources:
        visit(source, scope, frozenset())
    return selected


def observe_version(
    repo: EvidenceRepository,
    root: Path,
    scope: Scope,
    version: UUID,
    access: WorkAccess,
    selection: Selection,
) -> tuple[ArtifactVersion, Observation]:
    target = SourceTarget(artifact_version_id=version)
    selected = _verify(repo, root, scope, (target,), access, selection)
    if selected is None:
        raise ReferenceUnavailable("unavailable")
    return selected


def verify(
    repo: EvidenceRepository,
    root: Path,
    scope: Scope,
    sources: tuple[SourceRef | SourceTarget, ...],
    access: WorkAccess,
) -> None:
    try:
        _verify(repo, root, scope, sources, access)
    except (OSError, ValueError, PermissionError):
        raise ReferenceUnavailable("unavailable") from None


def require_invalid_version(
    repo: EvidenceRepository,
    root: Path,
    scope: Scope,
    version: UUID,
    access: WorkAccess,
) -> None:
    """Repair requires a real accessible version. Denied reads never prove invalidity."""
    target = SourceTarget(artifact_version_id=version)
    owner = repo.validate_source(target, scope)
    require_source_read(access.principal, access.grants, owner, access.now)
    try:
        _verify(repo, root, scope, (target,), access)
    except (ValueError, FileNotFoundError):
        return
    raise PermissionError
