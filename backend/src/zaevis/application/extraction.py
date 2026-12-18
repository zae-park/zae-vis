"""Authorize evidence around a read-only extraction call and bind its results."""

from collections.abc import Callable

from zaevis.domain.command import canonical_hash
from zaevis.domain.core import Actor
from zaevis.domain.knowledge import EpistemicState
from zaevis.domain.registry import Registry
from zaevis.ports.extraction import (
    AdapterResult,
    ExtractedCandidate,
    ExtractionInput,
    ExtractionIssue,
    ExtractionMethod,
    ExtractionPort,
    ExtractionRequest,
    ExtractionResult,
    ExtractionSource,
    ExtractionSourceError,
    ExtractionStopped,
    FingerprintedCandidate,
    IssueCode,
    KnowledgeSchema,
    Uncertainty,
)


def candidate_fingerprint(
    request: ExtractionRequest, method: ExtractionMethod, item: ExtractedCandidate,
) -> str:
    return canonical_hash((
        request.contract_version, request.scope, request.allowed, request.max_bytes,
        request.max_candidates, method, item,
    ))


def bound_to_request(request: ExtractionRequest, item: ExtractedCandidate) -> bool:
    candidate = item.candidate
    return (
        candidate.sources == (request.source,)
        and type(item.uncertainty) is Uncertainty
        and candidate.epistemic_state in (EpistemicState.ASSERTED, EpistemicState.INFERRED)
        and len(candidate.content.payload_json.encode()) <= request.max_bytes
    )


class ExtractionService:
    def __init__(self, source: ExtractionSource, registry: Registry, adapter: ExtractionPort) -> None:
        self._source = source
        self._registry = registry
        self._adapter = adapter

    def run(
        self, actor: Actor, request: ExtractionRequest, *, cancelled: Callable[[], bool] = lambda: False,
    ) -> ExtractionResult:
        method = self._adapter.method

        def failed(code: IssueCode) -> ExtractionResult:
            return ExtractionResult(request.id, request.contract_version, method, issues=(ExtractionIssue(code),))

        def checkpoint() -> None:
            if cancelled():
                raise ExtractionStopped

        try:
            checkpoint()
            if request.contract_version != 1:
                return failed(IssueCode.UNSUPPORTED_CONTRACT)
            data = self._source.load(actor, request)
            checkpoint()
            if len(data) > request.max_bytes:
                return failed(IssueCode.LIMIT_EXCEEDED)
            self._source.recheck(actor, request)
            checkpoint()
            try:
                raw = self._adapter.extract(ExtractionInput(request, data), checkpoint)
            except ExtractionStopped:
                raise
            except Exception:  # noqa: BLE001 - injected adapter and validator errors are private
                return failed(IssueCode.ADAPTER_FAILURE)
            checkpoint()
            try:
                candidates = self._normalize(request, method, raw)
            except Exception:  # noqa: BLE001 - injected adapter and validator errors are private
                # Registry validators may use different exception types. Publish no adapter details.
                return failed(IssueCode.INVALID_OUTPUT)
            self._source.recheck(actor, request)
            checkpoint()
        except ExtractionStopped:
            return failed(IssueCode.CANCELLED)
        except ExtractionSourceError as error:
            return failed(error.code)
        return ExtractionResult(request.id, request.contract_version, method, candidates, raw.issues)

    def _normalize(
        self, request: ExtractionRequest, method: ExtractionMethod, raw: AdapterResult,
    ) -> tuple[FingerprintedCandidate, ...]:
        if len(raw.candidates) > request.max_candidates or len(raw.issues) > 33:
            raise ValueError("adapter output exceeds extraction limits")
        for issue in raw.issues:
            if type(issue.code) is not IssueCode or (issue.schema is not None and issue.schema not in request.allowed):
                raise ValueError("invalid adapter issue")
        result: dict[str, FingerprintedCandidate] = {}
        permitted = set(request.allowed)
        for item in raw.candidates:
            candidate = item.candidate
            content = candidate.content
            if (not bound_to_request(request, item)
                    or KnowledgeSchema(content.type_id, content.schema_version) not in permitted):
                raise ValueError("invalid extracted candidate")
            self._registry.validate(content.type_id, content.schema_version, content.payload_json)
            digest = candidate_fingerprint(request, method, item)
            result[digest] = FingerprintedCandidate(item, digest)
        return tuple(result[key] for key in sorted(result))
