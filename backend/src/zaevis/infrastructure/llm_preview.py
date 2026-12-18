"""Opt-in, offline previews for explicitly registered synthetic inputs."""

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from zaevis.adapters.llm_extraction import Citation, LLMExtraction
from zaevis.adapters.manual_extraction import FACT_SCHEMA
from zaevis.adapters.providers.offline import (
    CompatibleProvider,
    FakeProvider,
    MemoryTransport,
)
from zaevis.application.extraction import ExtractionService
from zaevis.application.validation import ValidationService
from zaevis.domain.command import canonical_hash
from zaevis.domain.core import Actor, Scope
from zaevis.domain.evidence import SourceInactive, SourceRef
from zaevis.domain.registry import Registry
from zaevis.infrastructure.activation_evidence import verify_activation_evidence
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.extraction import SQLiteExtractionSource
from zaevis.infrastructure.validation import SQLiteValidationCatalog
from zaevis.ports.extraction import (
    ExtractionRequest,
    ExtractionResult,
    ExtractionSourceError,
    IssueCode,
)
from zaevis.ports.validation import ValidationReport


@dataclass(frozen=True, slots=True)
class OfflineFixture:
    scope: Scope
    source: SourceRef
    provider: FakeProvider | CompatibleProvider

    def __post_init__(self) -> None:
        if type(self.provider) not in (FakeProvider, CompatibleProvider):
            raise ValueError("offline providers only")
        if isinstance(self.provider, CompatibleProvider) and type(self.provider.transport) is not MemoryTransport:
            raise ValueError("memory transport only")
        if self.scope.task_id or self.source.locator != "whole":
            raise ValueError("whole workspace or project fixture required")


class CheckedSource(SQLiteExtractionSource):
    def __init__(self, executor: SQLiteCommandExecutor) -> None:
        super().__init__(executor)
        self.executor = executor

    def recheck(self, actor: Actor, request: ExtractionRequest) -> None:
        super().recheck(actor, request)
        try:
            self.executor.read(
                actor,
                request.scope,
                lambda s: verify_activation_evidence(
                    s, request.scope, (request.source,), self.executor.database_path.parent
                ),
            )
        except SourceInactive:
            raise ExtractionSourceError(IssueCode.SOURCE_INACTIVE) from None
        except (PermissionError, ValueError):
            raise ExtractionSourceError(IssueCode.SOURCE_UNAVAILABLE) from None


@dataclass(frozen=True, slots=True)
class ModelPreview:
    extraction: ExtractionResult
    report: ValidationReport
    citations: dict[str, Citation]
    duplicates: int
    versions: dict[str, str]
    digest: str


def preview_model(
    executor: SQLiteCommandExecutor,
    registry: Registry,
    actor: Actor,
    request_id: UUID,
    fixture: OfflineFixture,
    *,
    cancelled: Callable[[], bool] = lambda: False,
) -> ModelPreview:
    request = ExtractionRequest(request_id, fixture.scope, fixture.source, (FACT_SCHEMA,))
    source = CheckedSource(executor)
    adapter = LLMExtraction(fixture.provider)
    extraction = ExtractionService(source, registry, adapter).run(actor, request, cancelled=cancelled)
    if any(i.code in (IssueCode.SOURCE_UNAVAILABLE, IssueCode.PROTECTED_SOURCE) for i in extraction.issues):
        raise ExtractionSourceError(IssueCode.SOURCE_UNAVAILABLE)
    report = ValidationService(source, registry, SQLiteValidationCatalog(executor)).validate(
        actor, request, extraction
    )
    if extraction.candidates:
        source.recheck(actor, request)
    citations = {c.fingerprint: adapter.citations[c.fingerprint] for c in extraction.candidates}
    versions = {
        "provider": fixture.provider.name,
        "model": "fixture-v1",
        "prompt": "1",
        "output": "1",
        "policy": "1",
    }
    digest = canonical_hash(
        (
            versions,
            request.scope,
            request.source,
            extraction.method,
            extraction.candidates,
            extraction.issues,
            citations,
            report,
        )
    )
    return ModelPreview(extraction, report, citations, adapter.duplicates if citations else 0, versions, digest)
