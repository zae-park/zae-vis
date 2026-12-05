"""Read the authorized canonical facts for a validation batch in one snapshot."""

from zaevis.domain.core import Actor, Scope
from zaevis.domain.knowledge import ValidityPeriod
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.extraction import inspect_source
from zaevis.ports.command import CommandSession
from zaevis.ports.extraction import ExtractionSourceError, IssueCode
from zaevis.ports.validation import ExistingFact


class SQLiteValidationCatalog:
    def __init__(self, reader: SQLiteCommandExecutor) -> None:
        self._reader = reader

    def facts(
        self, actor: Actor, scope: Scope, windows: tuple[ValidityPeriod, ...],
    ) -> tuple[tuple[ExistingFact, ...], ...]:
        def query(session: CommandSession) -> tuple[tuple[ExistingFact, ...], ...]:
            if scope.task_id is not None:
                return tuple(() for _ in windows)
            results: list[tuple[ExistingFact, ...]] = []
            for window in windows:
                visible: list[ExistingFact] = []
                for current, revision in session.knowledge.fact_revisions(scope, window):
                    try:
                        statuses = tuple(inspect_source(session, scope, source)[2]
                                         for source in revision.candidate.sources)
                    except (ExtractionSourceError, PermissionError, ValueError):
                        continue
                    visible.append(ExistingFact(current, revision, statuses))
                results.append(tuple(visible))
            return tuple(results)

        try:
            return self._reader.read(actor, scope, query)
        except (PermissionError, ValueError):
            raise ExtractionSourceError(IssueCode.SOURCE_UNAVAILABLE) from None
