"""Read the authorized canonical facts for a validation batch in one snapshot."""

from __future__ import annotations

from typing import TYPE_CHECKING

from zaevis.domain.core import Actor, Scope
from zaevis.domain.evidence import SourceRef, SourceStatus
from zaevis.domain.knowledge import ValidityPeriod
from zaevis.infrastructure.extraction import inspect_source
from zaevis.ports.command import CommandSession
from zaevis.ports.extraction import ExtractionSourceError, IssueCode
from zaevis.ports.validation import ExistingFact

if TYPE_CHECKING:
    from zaevis.infrastructure.command import SQLiteCommandExecutor


def visible_facts(session: CommandSession, scope: Scope, window: ValidityPeriod) -> tuple[ExistingFact, ...]:
    if scope.task_id is not None:
        return ()
    visible: list[ExistingFact] = []
    for current, revision in session.knowledge.fact_revisions(scope, window):
        try:
            if revision.revision != current:
                head = session.knowledge.get_revision(revision.asset_id, current, scope)
                if head is None:
                    continue
                for source in head.candidate.sources:
                    inspect_source(session, scope, source)
            statuses = tuple(inspect_source(session, scope, source)[2] for source in revision.candidate.sources)
        except (ExtractionSourceError, PermissionError, ValueError):
            continue
        visible.append(ExistingFact(current, revision, statuses))
    return tuple(visible)


class SQLiteValidationCatalog:
    def __init__(self, reader: SQLiteCommandExecutor) -> None:
        self._reader = reader

    def facts(
        self, actor: Actor, scope: Scope, windows: tuple[ValidityPeriod, ...], *, source: SourceRef | None = None,
    ) -> tuple[tuple[ExistingFact, ...], ...]:
        def query(session: CommandSession) -> tuple[tuple[ExistingFact, ...], ...]:
            if source is not None:
                status = inspect_source(session, scope, source)[2]
                if status != SourceStatus.ACTIVE:
                    raise ExtractionSourceError(IssueCode.SOURCE_INACTIVE, status)
            return tuple(visible_facts(session, scope, window) for window in windows)

        try:
            return self._reader.read(actor, scope, query)
        except (PermissionError, ValueError):
            raise ExtractionSourceError(IssueCode.SOURCE_UNAVAILABLE) from None
