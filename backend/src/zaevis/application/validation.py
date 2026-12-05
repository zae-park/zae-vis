"""Deterministic, read-only validation of untrusted extraction results."""

import json
from dataclasses import replace
from typing import cast

from zaevis.adapters.manual_extraction import FACT_SCHEMA, ManualExtraction
from zaevis.application.extraction import bound_to_request, candidate_fingerprint
from zaevis.domain.core import Actor, Scope
from zaevis.domain.evidence import SourceStatus
from zaevis.domain.knowledge import (
    Candidate,
    FactComparison,
    ValidityPeriod,
    compare_facts,
    fact_identity,
)
from zaevis.domain.registry import Registry
from zaevis.ports.extraction import (
    ExtractionInput,
    ExtractionRequest,
    ExtractionResult,
    ExtractionSource,
    ExtractionSourceError,
    FingerprintedCandidate,
    IssueCode,
    KnowledgeSchema,
)
from zaevis.ports.validation import (
    BatchMatch,
    CandidateValidation,
    CanonicalMatch,
    CheckState,
    EvidenceSupport,
    ExistingFact,
    Reason,
    Recommendation,
    Relation,
    ValidationCatalog,
    ValidationReport,
)

POLICY_VERSION = 1

_RECOMMENDATIONS = {
    Relation.NEW: Recommendation.CREATE,
    Relation.DUPLICATE: Recommendation.NO_CHANGE,
    Relation.ADDITIONAL_EVIDENCE: Recommendation.ADD_EVIDENCE,
    Relation.CONFLICTING_VALUE: Recommendation.REVIEW_CONFLICT,
    Relation.DIFFERENT_PERIOD: Recommendation.HOLD,
    Relation.DIFFERENT_CONDITIONS: Recommendation.HOLD,
    Relation.DIFFERENT_SCOPE: Recommendation.HOLD,
    Relation.UNCERTAIN: Recommendation.HOLD,
}
_PRIORITY = (
    Relation.CONFLICTING_VALUE, Relation.UNCERTAIN, Relation.DUPLICATE, Relation.ADDITIONAL_EVIDENCE,
    Relation.DIFFERENT_PERIOD, Relation.DIFFERENT_CONDITIONS, Relation.DIFFERENT_SCOPE,
)


def _unit(candidate: Candidate) -> object:
    return cast(dict[str, object], json.loads(candidate.content.payload_json)).get("unit")


def _clear_identity(candidate: Candidate) -> bool:
    return candidate.content.type_id == FACT_SCHEMA.type_id and all(
        field.strip() for field in fact_identity(candidate.content)[:2]
    )


def classify(scope: Scope, candidate: Candidate, other_scope: Scope, other: Candidate) -> Relation | None:
    """Compare schema-validated candidates. None represents unrelated claims."""
    if scope != other_scope:
        return Relation.DIFFERENT_SCOPE
    if not _clear_identity(candidate) or not _clear_identity(other):
        return Relation.UNCERTAIN
    comparison = compare_facts(scope, candidate, other_scope, other)
    if comparison == FactComparison.DIFFERENT_FACT:
        if fact_identity(candidate.content)[:2] == fact_identity(other.content)[:2]:
            return Relation.DIFFERENT_CONDITIONS
        return None
    if comparison == FactComparison.DIFFERENT_PERIOD:
        return Relation.DIFFERENT_PERIOD
    if comparison == FactComparison.CONFLICT:
        return Relation.CONFLICTING_VALUE if _unit(candidate) == _unit(other) else Relation.UNCERTAIN
    if candidate.validity != other.validity:
        return Relation.DIFFERENT_PERIOD
    if set(candidate.sources).issubset(other.sources):
        return Relation.DUPLICATE
    return Relation.ADDITIONAL_EVIDENCE


def canonical_matches(scope: Scope, candidate: Candidate, facts: tuple[ExistingFact, ...]) -> tuple[CanonicalMatch, ...]:
    if not _clear_identity(candidate):
        return ()
    return tuple(
        CanonicalMatch(relation, fact.revision.asset_id, fact.revision.revision, fact.current_revision,
                       fact.revision.candidate.validity, fact.source_statuses)
        for fact in facts
        if (relation := classify(scope, candidate, scope, fact.revision.candidate)) is not None
    )


def _evidence_support(scope: Scope, candidate: Candidate, records: tuple[Candidate, ...], ambiguous: bool) -> EvidenceSupport:
    if ambiguous or not _clear_identity(candidate):
        return EvidenceSupport.UNKNOWN
    same_identity = tuple(record for record in records
                          if fact_identity(record.content) == fact_identity(candidate.content))
    if not same_identity:
        return EvidenceSupport.INSUFFICIENT
    if _unit(candidate) is not None:
        return EvidenceSupport.UNKNOWN
    # The manual format carries the claim. Valid Time is proposal metadata.
    claim = replace(candidate, validity=ValidityPeriod())
    matches = tuple(compare_facts(scope, claim, scope, record)
                    == FactComparison.ADDITIONAL_EVIDENCE for record in same_identity)
    if all(matches):
        return EvidenceSupport.MATCH
    return EvidenceSupport.UNKNOWN if any(matches) else EvidenceSupport.MISMATCH


def _source_failure(report: CandidateValidation, error: ExtractionSourceError) -> CandidateValidation:
    reference = CheckState.PASS if error.status is not None else CheckState.FAIL
    integrity = (CheckState.FAIL if error.code in (IssueCode.INVALID_LOCATOR, IssueCode.INTEGRITY_MISMATCH)
                 else CheckState.NOT_CHECKED)
    return replace(report, reference=reference, integrity=integrity, source_status=error.status,
                   reasons=(*report.reasons, error.code))


class ValidationService:
    def __init__(self, source: ExtractionSource, registry: Registry, catalog: ValidationCatalog) -> None:
        self._source = source
        self._registry = registry
        self._catalog = catalog

    def validate(
        self, actor: Actor, request: ExtractionRequest, extraction: ExtractionResult, *,
        previous: ValidationReport | None = None,
    ) -> ValidationReport:
        report = ValidationReport(request.scope, POLICY_VERSION)
        if (request.contract_version != 1 or extraction.contract_version != request.contract_version
                or extraction.request_id != request.id or len(extraction.candidates) > request.max_candidates
                or not 1 <= len(extraction.method.name) <= 128
                or type(extraction.method.version) is not int or extraction.method.version < 1):
            return replace(report, reasons=(Reason.EXTRACTION_CONTRACT,))
        if not extraction.candidates:
            return replace(report, reasons=(IssueCode.NO_EVIDENCE,))

        checks: set[CandidateValidation] = set()
        bound_drafts: dict[str, tuple[CandidateValidation, Candidate]] = {}
        for draft in extraction.candidates:
            check = self._validate_shape(request, extraction, draft)
            if check.schema == CheckState.PASS:
                bound_drafts[check.fingerprint] = check, draft.value.candidate
            else:
                checks.add(check)

        if bound_drafts:
            checks.update(self._validate_evidence(actor, request, bound_drafts, previous))
        return replace(report, candidates=tuple(sorted(checks, key=lambda row: (row.fingerprint, row.reasons))))

    def _validate_shape(
        self, request: ExtractionRequest, extraction: ExtractionResult, draft: FingerprintedCandidate,
    ) -> CandidateValidation:
        check = CandidateValidation(draft.fingerprint)
        if not bound_to_request(request, draft.value):
            return replace(check, binding=CheckState.FAIL, reasons=(Reason.SOURCE_BINDING,))
        if candidate_fingerprint(request, extraction.method, draft.value) != draft.fingerprint:
            return replace(check, binding=CheckState.FAIL, reasons=(Reason.FINGERPRINT,))
        content = draft.value.candidate.content
        check = replace(check, binding=CheckState.PASS)
        try:
            if KnowledgeSchema(content.type_id, content.schema_version) not in request.allowed:
                raise ValueError("candidate schema is outside the allow list")
            self._registry.validate(content.type_id, content.schema_version, content.payload_json)
        except Exception:  # noqa: BLE001 - validator-specific failures are private
            return replace(check, schema=CheckState.FAIL, reasons=(Reason.TYPE_SCHEMA,))
        return replace(check, schema=CheckState.PASS, reasons=(Reason.UNREVIEWED,))

    def _validate_evidence(
        self, actor: Actor, request: ExtractionRequest,
        bound_drafts: dict[str, tuple[CandidateValidation, Candidate]], previous: ValidationReport | None,
    ) -> tuple[CandidateValidation, ...]:
        drafts = tuple(bound_drafts[key] for key in sorted(bound_drafts))
        try:
            data = self._source.load(actor, request)
            if len(data) > request.max_bytes:
                raise ExtractionSourceError(IssueCode.LIMIT_EXCEEDED, SourceStatus.ACTIVE)
        except ExtractionSourceError as error:
            return tuple(_source_failure(check, error) for check, _ in drafts)

        # Reuse the v1 grammar independently of the method claimed by the result.
        manual = ManualExtraction().extract(
            ExtractionInput(replace(request, allowed=(FACT_SCHEMA,), max_candidates=100), data), lambda: None,
        )
        records = tuple(item.candidate for item in manual.candidates)
        ambiguous = any(issue.code in (IssueCode.AMBIGUOUS, IssueCode.LIMIT_EXCEEDED) for issue in manual.issues)
        try:
            windows = tuple(dict.fromkeys(candidate.validity for _, candidate in drafts))
            self._source.recheck(actor, request)
            snapshot = dict(zip(windows, self._catalog.facts(
                actor, request.scope, windows, source=request.source,
            ), strict=True))
        except ExtractionSourceError as error:
            return tuple(_source_failure(check, error) for check, _ in drafts)

        prior = ({check.fingerprint: check.canonical for check in previous.candidates
                  if check.reference == CheckState.PASS and check.integrity == CheckState.PASS}
                 if previous is not None and previous.scope == request.scope
                 and previous.policy_version == POLICY_VERSION else {})
        results: list[CandidateValidation] = []
        for check, candidate in drafts:
            canonical = canonical_matches(request.scope, candidate, snapshot[candidate.validity])
            batch = tuple(
                BatchMatch(relation, other.fingerprint) for other, other_candidate in drafts
                if other.fingerprint != check.fingerprint and _clear_identity(other_candidate)
                and (relation := classify(request.scope, candidate, request.scope, other_candidate)) is not None
            ) if _clear_identity(candidate) else ()
            relations = {match.relation for match in (*canonical, *batch)}
            primary = next((relation for relation in _PRIORITY if relation in relations), Relation.NEW)
            if not _clear_identity(candidate):
                primary = Relation.UNCERTAIN
            support = _evidence_support(request.scope, candidate, records, ambiguous)
            changed = check.fingerprint in prior and prior[check.fingerprint] != canonical
            recommendation = _RECOMMENDATIONS[primary]
            if recommendation in (Recommendation.ADD_EVIDENCE, Recommendation.NO_CHANGE) and not any(
                match.relation == primary for match in canonical
            ):
                recommendation = Recommendation.HOLD
            if changed or support in (EvidenceSupport.INSUFFICIENT, EvidenceSupport.UNKNOWN):
                recommendation = (Recommendation.REVIEW_CONFLICT if primary == Relation.CONFLICTING_VALUE
                                  else Recommendation.HOLD)
            reasons = (*check.reasons, Reason.EXISTING_CHANGED) if changed else check.reasons
            if request.scope.task_id is not None:
                reasons = (*reasons, Reason.TASK_SCOPE)
                recommendation = Recommendation.HOLD
            if support == EvidenceSupport.MISMATCH:
                recommendation = Recommendation.BLOCK
            results.append(replace(
                check, reference=CheckState.PASS, integrity=CheckState.PASS, source_status=SourceStatus.ACTIVE,
                support=support, canonical=canonical, batch=batch, relation=primary, recommendation=recommendation,
                reasons=reasons,
            ))
        return tuple(results)
