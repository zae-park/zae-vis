"""Optional sources. Search supplies references, never trusted payloads."""

import json
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from uuid import UUID

from zaevis.application.context import ContextRequest, Evidence, History, Reference
from zaevis.domain.core import Scope
from zaevis.domain.evidence import SourceTarget
from zaevis.domain.knowledge import EpistemicState
from zaevis.interfaces.agent_access import verify_sources
from zaevis.ports.command import CommandSession

type Search = Callable[[CommandSession, tuple[Scope, ...], str], tuple[Reference, ...]]
KINDS = ("reference.document", "episodic.experience", "semantic.fact")


def search_local(
    session: CommandSession, owners: tuple[Scope, ...], query: str
) -> tuple[Reference, ...]:
    hits: list[tuple[int, UUID, int]] = []
    needle = query.casefold()
    for owner in owners:
        after = None
        while True:
            page = session.knowledge.list_assets(owner, after, 100)
            for asset in page:
                if asset.type_id not in KINDS:
                    continue
                try:
                    value = session.knowledge.get_current(
                        asset.id, owner, session.access.now
                    )
                    if value is None:
                        continue
                    text = json.dumps(
                        json.loads(value.candidate.content.payload_json),
                        ensure_ascii=False,
                    )
                except (ValueError, PermissionError):
                    continue
                score = text.casefold().count(needle)
                if score:
                    hits.append((-score, asset.id, value.revision))
            if len(page) < 100:
                break
            after = page[-1].id
    return tuple(Reference(asset_id=k, revision=v) for _, k, v in sorted(hits))


def resolve(
    session: CommandSession, owners: tuple[Scope, ...], ref: Reference
) -> Evidence | None:
    repo = session.knowledge
    asset = repo.get_asset(ref.asset_id, owners[-1])
    if asset is None or asset.scope not in owners or asset.type_id not in KINDS:
        return None
    value = repo.get_current(asset.id, asset.scope, session.access.now)
    if (
        value is None
        or value.revision != ref.revision
        or value.epistemic_state == EpistemicState.DISPUTED
    ):
        return None
    candidate = value.candidate
    verify_sources(session, asset.scope, candidate.sources)
    payload = json.loads(candidate.content.payload_json)
    if asset.type_id == "reference.document":
        verify_sources(
            session,
            asset.scope,
            (SourceTarget(artifact_version_id=UUID(payload["artifact_version_id"])),),
        )
    return Evidence.model_validate(
        {
            "ref": ref,
            "scope": asset.scope,
            "type_id": asset.type_id,
            "epistemic_state": value.epistemic_state,
            "sources": candidate.sources,
            "text": json.dumps(payload, ensure_ascii=False, sort_keys=True),
        }
    )


def history(session: CommandSession, request: ContextRequest) -> History | None:
    if request.checkpoint_id is None or request.task_id is None:
        return None
    cp = session.work.get_checkpoint(request.scope, request.checkpoint_id)
    if cp is None or cp.task.scope != request.scope:
        return None
    artifacts = (
        *cp.notes.artifacts,
        *(v for c in cp.task.details.criteria for v in c.evidence),
    )
    verify_sources(
        session,
        request.scope,
        tuple(SourceTarget(artifact_version_id=v) for v in artifacts),
    )
    parent = replace(request.scope, task_id=None)
    for ref in cp.notes.decisions:
        asset = session.knowledge.get_asset(ref.asset_id, parent)
        item = session.knowledge.get_current(ref.asset_id, parent, session.access.now)
        if (
            asset is None
            or item is None
            or asset.type_id != "project.decision"
            or item.revision != ref.revision
        ):
            return None
        verify_sources(session, asset.scope, item.candidate.sources)
    return History(
        checkpoint_id=cp.id,
        task_id=request.task_id,
        task_revision=cp.task.revision,
        summary=cp.notes.summary,
    )


def optional(
    session: CommandSession,
    request: ContextRequest,
    owners: tuple[Scope, ...],
    search: Search,
) -> tuple[tuple[History | Evidence, ...], bool]:
    selected: list[History | Evidence] = []
    try:
        point = history(session, request)
        if point:
            selected.append(point)
    except (ValueError, PermissionError):
        pass
    if not request.query:
        return tuple(selected), False
    try:
        hits = search(session, owners, request.query)
    except (OSError, RuntimeError, ValueError, sqlite3.Error):
        return tuple(selected), True
    seen: set[UUID] = set()
    for ref in hits:
        if ref.asset_id in seen:
            continue
        try:
            item = resolve(session, owners, ref)
        except (ValueError, PermissionError):
            continue
        if item:
            seen.add(ref.asset_id)
            selected.append(item)
            if len(seen) == 100:
                break
    return tuple(selected), False
