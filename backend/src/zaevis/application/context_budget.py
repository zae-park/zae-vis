"""Byte accounting for the content portion of a context response."""

import json
from datetime import datetime
from uuid import UUID

from zaevis.application.context import (
    Budget,
    ContextFailure,
    ContextPackage,
    Decision,
    Evidence,
    History,
    Reference,
    Rule,
    State,
)
from zaevis.domain.core import Scope

CONTENT = frozenset(
    {
        "state",
        "mandatory_rules",
        "decisions",
        "asset_revision_refs",
        "optional_evidence",
    }
)


def content_bytes(package: ContextPackage) -> bytes:
    fields = package.model_dump(mode="json", include=set(CONTENT))
    return json.dumps(
        fields,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def assemble(
    *,
    scope: Scope,
    generated_at: datetime,
    project_revision: int | None,
    task_revision: int | None,
    state: State,
    rules: tuple[Rule, ...],
    decisions: tuple[Decision, ...],
    limit: int,
    ranked: tuple[History | Evidence, ...] = (),
    search_failed: bool = False,
) -> ContextPackage | ContextFailure:
    """Keep supplied ranking. Reprice references, separators and escaping for each whole item."""
    rules = tuple(
        sorted(
            rules,
            key=lambda r: (-r.priority, r.scope.project_id is not None, r.ref.asset_id),
        )
    )
    unique: dict[UUID, Decision] = {}
    for decision in decisions:
        if unique.setdefault(decision.ref.asset_id, decision) != decision:
            return ContextFailure(code="UNAVAILABLE")
    decisions = tuple(unique[key] for key in sorted(unique))
    refs = tuple(a.ref for a in (*rules, *decisions))
    selected: tuple[History | Evidence, ...] = ()
    skipped = False

    def package(
        items: tuple[History | Evidence, ...],
        references: tuple[Reference, ...],
        used: int,
    ) -> ContextPackage:
        return ContextPackage(
            scope=scope,
            generated_at=generated_at,
            project_revision=project_revision,
            task_revision=task_revision,
            state=state,
            mandatory_rules=rules,
            decisions=decisions,
            asset_revision_refs=references,
            optional_evidence=items,
            omitted=("BUDGET",) if skipped else (),
            warnings=("SEARCH_UNAVAILABLE",) if search_failed else (),
            budget=Budget(limit=limit, used=used),
        )

    used = len(content_bytes(package(selected, refs, 0)))
    if used > limit:
        return ContextFailure(code="CONTEXT_BUDGET_EXCEEDED")
    for item in ranked:
        if isinstance(item, Evidence) and item.ref in refs:
            continue
        if isinstance(item, History) and item in selected:
            continue
        trial = (*selected, item)
        trial_refs = (*refs, item.ref) if isinstance(item, Evidence) else refs
        size = len(content_bytes(package(trial, trial_refs, 0)))
        if size <= limit:
            selected, refs, used = trial, trial_refs, size
        else:
            skipped = True
    return package(selected, refs, used)
