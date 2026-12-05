import json
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID

from test_extraction import Runtime, manual_facts

from zaevis.adapters.manual_extraction import FACT_SCHEMA
from zaevis.application.extraction import candidate_fingerprint
from zaevis.application.validation import ValidationService, classify
from zaevis.domain.core import Action, Grant, Scope, new_id
from zaevis.domain.evidence import SourceRef, SourceStatus
from zaevis.domain.knowledge import (
    Candidate,
    Proposal,
    ProposalOperation,
    ReviewChoice,
    TypedContent,
    ValidityPeriod,
)
from zaevis.infrastructure.extraction import SQLiteExtractionSource
from zaevis.infrastructure.knowledge import SQLiteKnowledgeRepository
from zaevis.infrastructure.sqlite import transaction
from zaevis.infrastructure.validation import SQLiteValidationCatalog
from zaevis.ports.extraction import (
    ExtractedCandidate,
    ExtractionMethod,
    ExtractionRequest,
    ExtractionResult,
    FingerprintedCandidate,
    IssueCode,
    KnowledgeSchema,
    Uncertainty,
)
from zaevis.ports.validation import (
    CheckState,
    EvidenceSupport,
    Reason,
    Recommendation,
    Relation,
)

pytest_plugins = ("test_extraction",)

_FACT: dict[str, object] = {"subject": "synthetic experiment", "predicate": "result", "value": 1}
_UNBOUNDED = ValidityPeriod()
_PERIOD = ValidityPeriod(datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 2, 1, tzinfo=UTC))
_LATER = ValidityPeriod(datetime(2026, 2, 1, tzinfo=UTC), datetime(2026, 3, 1, tzinfo=UTC))


def _validator(store: Runtime) -> ValidationService:
    return ValidationService(SQLiteExtractionSource(store.executor), store.registry,
                             SQLiteValidationCatalog(store.executor))


def _candidate(source: SourceRef, payload: dict[str, object], period: ValidityPeriod = _UNBOUNDED) -> Candidate:
    return Candidate(TypedContent(FACT_SCHEMA.type_id, FACT_SCHEMA.version, json.dumps(payload)), (source,),
                     validity=period, extraction_confidence=1)


def _result(request: ExtractionRequest, *candidates: Candidate) -> ExtractionResult:
    method = ExtractionMethod("untrusted-input", 1)
    items = tuple(ExtractedCandidate(candidate, Uncertainty.INFERRED) for candidate in candidates)
    return ExtractionResult(request.id, request.contract_version, method, tuple(
        FingerprintedCandidate(item, candidate_fingerprint(request, method, item)) for item in items
    ))


def _approve(store: Runtime, candidate: Candidate, *, scope: Scope | None = None,
             target: UUID | None = None) -> UUID:
    scope = scope or store.scope
    proposal_id = new_id()
    proposal = Proposal(proposal_id, scope, ProposalOperation.UPDATE if target else ProposalOperation.CREATE,
                        candidate, target, 1 if target else None)
    repo = SQLiteKnowledgeRepository(store.executor.database_path, store.registry)
    now = datetime.now(UTC)
    repo.submit(proposal, store.user, tuple(store.grants), now)
    result = repo.decide(proposal_id, ReviewChoice.APPROVE, store.user, tuple(store.grants), now)
    assert result.approved_asset_id is not None
    return result.approved_asset_id


def test_new_duplicate_add_evidence_and_revision_change(runtime: Runtime) -> None:
    source = runtime.event(manual_facts(_FACT))
    request = runtime.request(source)
    result = runtime.service().run(runtime.user, request)
    service = _validator(runtime)
    first = service.validate(runtime.user, request, result).candidates[0]
    assert (first.relation, first.support, first.recommendation, first.review) == (
        Relation.NEW, EvidenceSupport.MATCH, Recommendation.CREATE, CheckState.NOT_CHECKED,
    )
    id_ = _approve(runtime, _candidate(source, _FACT))
    previous = service.validate(runtime.user, request, result)
    duplicate = previous.candidates[0]
    assert duplicate.relation == Relation.DUPLICATE and duplicate.recommendation == Recommendation.NO_CHANGE
    assert (duplicate.canonical[0].asset_id, duplicate.canonical[0].revision) == (id_, 1)
    new_source = runtime.event(manual_facts(_FACT))
    newer = runtime.request(new_source)
    additional = service.validate(runtime.user, newer, runtime.service().run(runtime.user, newer)).candidates[0]
    assert additional.relation == Relation.ADDITIONAL_EVIDENCE
    assert additional.recommendation == Recommendation.ADD_EVIDENCE

    _approve(runtime, _candidate(source, _FACT, _LATER), target=id_)
    changed = service.validate(runtime.user, request, result, previous=previous).candidates[0]
    assert Reason.EXISTING_CHANGED in changed.reasons
    assert changed.recommendation == Recommendation.HOLD
    assert {match.current_revision for match in changed.canonical} == {2}
    assert {match.revision for match in changed.canonical} == {1, 2}


def test_scope_conditions_time_and_values(runtime: Runtime) -> None:
    source = runtime.event(manual_facts(_FACT))
    base = _candidate(source, _FACT, _PERIOD)
    _approve(runtime, base)
    values: list[tuple[dict[str, object], ValidityPeriod, Relation]] = [
        ({**_FACT, "value": True}, _PERIOD, Relation.CONFLICTING_VALUE),
        ({**_FACT, "value": "1"}, _PERIOD, Relation.CONFLICTING_VALUE),
        ({**_FACT, "value": 1.0}, _PERIOD, Relation.DUPLICATE),
        ({**_FACT, "unit": "cm"}, _PERIOD, Relation.UNCERTAIN),
        ({**_FACT, "qualifiers": {"run": "distinct"}}, _PERIOD, Relation.DIFFERENT_CONDITIONS),
        (_FACT, _LATER, Relation.DIFFERENT_PERIOD),
    ]
    request = runtime.request(source)
    service = _validator(runtime)
    for content, validity, relation in values:
        candidate = _candidate(source, content, validity)
        check = service.validate(runtime.user, request, _result(request, candidate)).candidates[0]
        assert check.relation == relation
        assert check.canonical[0].relation == relation
        if content.get("unit"):
            assert check.support == EvidenceSupport.UNKNOWN and check.recommendation == Recommendation.HOLD
    contradictory = runtime.request(runtime.event(manual_facts({**_FACT, "value": False})))
    contradicts = _candidate(contradictory.source, {**_FACT, "value": False}, _PERIOD)
    conflict = service.validate(runtime.user, contradictory, _result(contradictory, contradicts)).candidates[0]
    assert conflict.support == EvidenceSupport.MATCH
    assert conflict.recommendation == Recommendation.REVIEW_CONFLICT and not conflict.batch
    assert classify(runtime.scope, base, runtime.other, base) == Relation.DIFFERENT_SCOPE
    unrelated_source = runtime.event(manual_facts(_FACT), scope=runtime.other)
    other = replace(request, scope=runtime.other, source=unrelated_source)
    assert service.validate(runtime.user, other, runtime.service().run(runtime.user, other)).candidates[0].canonical == ()


def test_batch_conflicts_and_determinism(runtime: Runtime) -> None:
    request = runtime.request(runtime.event(manual_facts(_FACT, {**_FACT, "value": False})))
    extracted = runtime.service().run(runtime.user, request)
    service = _validator(runtime)
    with transaction(runtime.executor.database_path) as connection:
        before = tuple(connection.iterdump())
    first = service.validate(runtime.user, request, extracted)
    reversed_batch = replace(extracted, candidates=tuple(reversed(extracted.candidates)))
    assert first == service.validate(runtime.user, request, reversed_batch)
    assert len(first.candidates) == 2
    for check in first.candidates:
        assert check.canonical == () and len(check.batch) == 1
        assert check.batch[0].relation == Relation.CONFLICTING_VALUE
        assert check.recommendation == Recommendation.REVIEW_CONFLICT
        assert check.support == EvidenceSupport.UNKNOWN
    with transaction(runtime.executor.database_path) as connection:
        assert tuple(connection.iterdump()) == before


def test_binding_schema_integrity_and_evidence_support(runtime: Runtime) -> None:
    request = runtime.request(runtime.event(manual_facts(_FACT)))
    service = _validator(runtime)
    exact = _candidate(request.source, _FACT)
    result = _result(request, exact)
    wrong = _candidate(request.source, {**_FACT, "value": False})
    mismatch = service.validate(runtime.user, request, _result(request, wrong)).candidates[0]
    assert mismatch.integrity == CheckState.PASS and mismatch.reference == CheckState.PASS
    assert mismatch.support == EvidenceSupport.MISMATCH and mismatch.recommendation == Recommendation.BLOCK
    no_claim = _candidate(request.source, {**_FACT, "subject": "another claim"})
    assert service.validate(runtime.user, request, _result(request, no_claim)).candidates[0].support == (
        EvidenceSupport.INSUFFICIENT
    )
    unclear = _candidate(request.source, {**_FACT, "subject": "   "})
    uncertainty = service.validate(runtime.user, request, _result(request, unclear)).candidates[0]
    assert uncertainty.support == EvidenceSupport.UNKNOWN and uncertainty.recommendation == Recommendation.HOLD

    forged = replace(result, candidates=(replace(result.candidates[0], fingerprint="a" * 64),))
    assert service.validate(runtime.user, request, forged).candidates[0].reasons == (Reason.FINGERPRINT,)
    substituted = replace(exact, sources=(replace(request.source, locator="bytes:0:1"),))
    assert service.validate(runtime.user, request, _result(request, substituted)).candidates[0].reasons == (
        Reason.SOURCE_BINDING,
    )
    for source, issue in ((replace(request.source, locator="bytes:2:1"), IssueCode.INVALID_LOCATOR),
                          (replace(request.source, observed_hash="b" * 64), IssueCode.INTEGRITY_MISMATCH)):
        tampered = replace(request, source=source)
        check = service.validate(runtime.user, tampered, _result(tampered, replace(exact, sources=(source,)))).candidates[0]
        assert check.integrity == CheckState.FAIL and issue in check.reasons
    invalid = replace(exact, content=TypedContent("semantic.fact", 99, json.dumps(_FACT)))
    future = replace(request, allowed=(KnowledgeSchema("semantic.fact", 99),))
    assert service.validate(runtime.user, future, _result(future, invalid)).candidates[0].schema == CheckState.FAIL
    assert service.validate(runtime.user, request, replace(result, request_id=new_id())).reasons == (
        Reason.EXTRACTION_CONTRACT,
    )


def test_validation_permissions_retraction_and_no_writes(runtime: Runtime) -> None:
    document = manual_facts(_FACT)
    origin = runtime.event(document)
    version = runtime.artifact(origin, document)
    request = runtime.request(version)
    extracted = runtime.service().run(runtime.user, request)
    service = _validator(runtime)
    foreign_origin = runtime.event(document, scope=runtime.other)
    hidden_id = _approve(runtime, _candidate(foreign_origin, _FACT), scope=runtime.other)
    parent_source = runtime.event(document, scope=Scope(runtime.scope.workspace_id))
    hidden_provenance_id = _approve(runtime, _candidate(parent_source, _FACT))
    old_grants = runtime.grants[:]
    runtime.grants[:] = [Grant(runtime.user.id, runtime.scope, Action.READ)]
    kept = service.validate(runtime.user, request, extracted)
    assert str(hidden_id) not in repr(kept) and str(hidden_provenance_id) not in repr(kept)
    assert kept.candidates[0].canonical == ()

    runtime.grants.clear()
    revoked = service.validate(runtime.user, request, extracted).candidates[0]
    assert IssueCode.SOURCE_UNAVAILABLE in revoked.reasons and revoked.canonical == ()
    runtime.grants[:] = old_grants

    runtime.retract(origin)
    digest = sha256(document).hexdigest()
    assert version.observed_hash == digest
    with transaction(runtime.executor.database_path) as connection:
        before = tuple(connection.iterdump())
    retired = service.validate(runtime.user, request, extracted).candidates[0]
    assert retired.source_status == SourceStatus.DEPENDS_ON_INACTIVE
    assert IssueCode.SOURCE_INACTIVE in retired.reasons and retired.recommendation == Recommendation.BLOCK
    direct = runtime.request(origin)
    direct_check = service.validate(runtime.user, direct, _result(direct, _candidate(origin, _FACT))).candidates[0]
    assert direct_check.source_status == SourceStatus.RETRACTED
    with transaction(runtime.executor.database_path) as connection:
        assert tuple(connection.iterdump()) == before
