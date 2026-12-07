import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest
from test_extraction import Runtime, manual_facts

from zaevis.application.extraction import candidate_fingerprint
from zaevis.application.lifecycle import Draft, Submission
from zaevis.application.validation import ValidationService
from zaevis.domain.command import IdempotencyConflict, Outcome, Receipt
from zaevis.domain.core import Action, Actor, ActorKind, Grant, Scope, new_id
from zaevis.domain.evidence import SourceInactive, SourceRef
from zaevis.domain.knowledge import (
    Candidate,
    EvidenceChange,
    Proposal,
    ProposalOperation,
    ProposalStatus,
    ReviewChoice,
    TypedContent,
)
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.extraction import SQLiteExtractionSource
from zaevis.infrastructure.lifecycle_reader import local_lifecycle
from zaevis.infrastructure.sqlite import transaction
from zaevis.infrastructure.validation import SQLiteValidationCatalog
from zaevis.ports.extraction import ExtractionRequest
from zaevis.ports.lifecycle import LifecycleConflict
from zaevis.ports.validation import Recommendation

pytest_plugins = ("test_extraction",)

_FACT: dict[str, object] = {"subject": "sample", "predicate": "observed", "value": 1}


def _draft(runtime: Runtime, *facts: dict[str, object]) -> Draft:
    request = runtime.request(runtime.event(manual_facts(*(facts or (_FACT,)))))
    return local_lifecycle(runtime.executor, runtime.registry).preview(runtime.user, request)


def _selection(draft: Draft) -> Submission:
    return Submission(new_id(), draft.report.candidates[0].fingerprint)


def test_lifecycle_create_add_duplicate_archive_and_restart(runtime: Runtime) -> None:
    service = local_lifecycle(runtime.executor, runtime.registry)
    draft = _draft(runtime)
    select = _selection(draft)
    receipt = service.submit(runtime.user, "first", draft, select)
    assert receipt.result.outcome == Outcome.PENDING
    assert service.submit(runtime.user, "first", draft, select) == receipt
    with pytest.raises(IdempotencyConflict):
        service.submit(runtime.user, "first", draft, replace(select, reason="different"))
    pending = service.reader.pending(runtime.user, runtime.scope).items[0]
    assert pending.record.status == ProposalStatus.PENDING
    assert pending.fingerprint == select.fingerprint and ReviewChoice.APPROVE in pending.actions

    restarted = SQLiteCommandExecutor(
        runtime.executor.database_path, runtime.registry,
        lambda _, actor: tuple(runtime.grants) if actor == runtime.user else (),
    )
    service = local_lifecycle(restarted, runtime.registry)
    exists = service.reader.proposal(runtime.user, runtime.scope, select.proposal_id)
    assert exists == pending
    approved = service.review(runtime.user, "approve", runtime.scope, select.proposal_id, ReviewChoice.APPROVE)
    asset = approved.result.result_ref
    assert asset is not None and approved.result.after_revision == 1
    history = service.reader.proposal(runtime.user, runtime.scope, select.proposal_id)
    assert history is not None and history.record.review is not None and history.record.status == ProposalStatus.APPROVED
    assert service.submit(runtime.user, "first", draft, select) == receipt

    duplicate = service.preview(runtime.user, draft.request)
    assert duplicate.report.candidates[0].recommendation == Recommendation.NO_CHANGE
    with pytest.raises(LifecycleConflict):
        service.submit(runtime.user, "duplicate", duplicate, _selection(duplicate))

    new_evidence = _draft(runtime)
    assert new_evidence.report.candidates[0].recommendation == Recommendation.ADD_EVIDENCE
    add = replace(_selection(new_evidence), target_id=asset, expected_revision=1)
    service.submit(runtime.user, "evidence", new_evidence, add)
    result = service.review(runtime.user, "approve-add", runtime.scope, add.proposal_id, ReviewChoice.APPROVE)
    assert result.result.after_revision == 2
    revision = service.reader.revision(runtime.user, runtime.scope, asset, 2)
    assert revision is not None and len(revision.candidate.sources) == 2 and revision.epistemic_state != "verified"

    archive = new_id()
    service.archive(runtime.user, "archive", runtime.scope, archive, asset, 2, "superseded")
    assert service.review(runtime.user, "approve-archive", runtime.scope, archive, ReviewChoice.APPROVE).result.outcome == (
        Outcome.APPROVED
    )
    assert service.reader.revision(runtime.user, runtime.scope, asset, 1) is not None
    assert restarted.read(runtime.user, runtime.scope, lambda s: s.knowledge.get_current(
        asset, runtime.scope, s.access.now,
    )) is None


def test_batch_and_untrusted_report_cannot_be_narrowed(runtime: Runtime) -> None:
    service = local_lifecycle(runtime.executor, runtime.registry)
    draft = _draft(runtime, _FACT, {**_FACT, "value": False})
    select = _selection(draft)
    with pytest.raises(LifecycleConflict):
        service.submit(runtime.user, "conflict", draft, select)
    revised = replace(draft.report.candidates[0], recommendation=Recommendation.CREATE, batch=())
    for forged in (
        replace(draft, report=replace(draft.report, candidates=(revised,))),
        replace(draft, extraction=replace(draft.extraction, candidates=draft.extraction.candidates[:1])),
    ):
        with pytest.raises(LifecycleConflict, match="preview"):
            service.submit(runtime.user, "forged", forged, select)
    candidate = draft.extraction.candidates[0].value.candidate
    with pytest.raises(LifecycleConflict, match="require lifecycle"):
        runtime.commands.submit_knowledge(runtime.user, "bypass",
                                          Proposal(new_id(), runtime.scope, ProposalOperation.CREATE, candidate))
    normal = _draft(runtime)
    item = normal.extraction.candidates[0]
    wrong = replace(item.value, candidate=replace(item.value.candidate, content=TypedContent(
        "semantic.fact", 2, json.dumps({**_FACT, "value": 9}),
    )))
    fingerprint = candidate_fingerprint(normal.request, normal.extraction.method, wrong)
    fabricated = replace(normal.extraction, candidates=(replace(item, value=wrong, fingerprint=fingerprint),))
    source = SQLiteExtractionSource(runtime.executor)
    blocked = ValidationService(source, runtime.registry, SQLiteValidationCatalog(runtime.executor)).validate(
        runtime.user, normal.request, fabricated,
    )
    assert blocked.candidates[0].recommendation == Recommendation.BLOCK
    with pytest.raises(LifecycleConflict):
        service.submit(runtime.user, "blocked", replace(normal, extraction=fabricated, report=blocked),
                       Submission(new_id(), fingerprint))
    with transaction(runtime.executor.database_path) as connection:
        assert connection.execute("SELECT count(*) FROM knowledge_proposal").fetchone() == (0,)


def test_stale_and_withdrawn_inputs_cannot_approve(runtime: Runtime) -> None:
    service = local_lifecycle(runtime.executor, runtime.registry)
    first, second = _draft(runtime), _draft(runtime)
    submissions = (_selection(first), _selection(second))
    service.submit(runtime.user, "first", first, submissions[0])
    service.submit(runtime.user, "second", second, submissions[1])
    barrier = Barrier(2)

    def approve(selection: Submission) -> Outcome:
        barrier.wait(timeout=10)
        try:
            return service.review(runtime.user, str(selection.proposal_id), runtime.scope,
                                  selection.proposal_id, ReviewChoice.APPROVE).result.outcome
        except LifecycleConflict:
            return Outcome.CONFLICT

    with ThreadPoolExecutor(2) as pool:
        assert set(pool.map(approve, submissions)) == {Outcome.APPROVED, Outcome.CONFLICT}
    with pytest.raises(LifecycleConflict, match="preview"):
        service.submit(runtime.user, "stale", _draft_with_changed_request(first), _selection(first))

    other = _draft(runtime, {**_FACT, "subject": "other"})
    select = _selection(other)
    service.submit(runtime.user, "other", other, select)
    runtime.retract(other.request.source)
    with pytest.raises(SourceInactive):
        service.review(runtime.user, "retracted", runtime.scope, select.proposal_id, ReviewChoice.APPROVE)
    assert service.review(runtime.user, "reject", runtime.scope, select.proposal_id, ReviewChoice.REJECT).result.outcome == (
        Outcome.REJECTED
    )


def _draft_with_changed_request(draft: Draft) -> Draft:
    return replace(draft, request=replace(draft.request, id=new_id()))


def test_command_atomicity_and_actor_read_policy(runtime: Runtime) -> None:
    service = local_lifecycle(runtime.executor, runtime.registry)
    draft = _draft(runtime)
    selection = _selection(draft)
    path = runtime.executor.database_path
    with transaction(path) as connection:
        connection.execute("""
            CREATE TRIGGER failure BEFORE INSERT ON outbox_event
            WHEN NEW.event_type IN ('knowledge.submit', 'knowledge.review')
            BEGIN SELECT RAISE(ABORT, 'fault injected'); END
        """)
        before = tuple(connection.iterdump())
    with pytest.raises(sqlite3.IntegrityError):
        service.submit(runtime.user, "fault", draft, selection)
    with transaction(path) as connection:
        assert tuple(connection.iterdump()) == before
        connection.execute("DROP TRIGGER failure")
    service.submit(runtime.user, "fault", draft, selection)
    agent = Actor(new_id(), runtime.scope.workspace_id, ActorKind.AGENT)
    executor = SQLiteCommandExecutor(
        path, runtime.registry, lambda _, actor: (
            Grant(agent.id, runtime.scope, Action.APPROVE_KNOWLEDGE),
        ) if actor == agent else tuple(runtime.grants),
    )
    with pytest.raises(PermissionError):
        local_lifecycle(executor, runtime.registry).review(
            agent, "forged", runtime.scope, selection.proposal_id, ReviewChoice.APPROVE,
        )
    with transaction(path) as connection:
        connection.execute("""
            CREATE TRIGGER failure BEFORE INSERT ON outbox_event WHEN NEW.event_type = 'knowledge.review'
            BEGIN SELECT RAISE(ABORT, 'fault injected'); END
        """)
        before = tuple(connection.iterdump())
    with pytest.raises(sqlite3.IntegrityError):
        service.review(runtime.user, "fault-review", runtime.scope, selection.proposal_id, ReviewChoice.APPROVE)
    with transaction(path) as connection:
        assert tuple(connection.iterdump()) == before
        connection.execute("DROP TRIGGER failure")
    assert service.review(runtime.user, "withdraw", runtime.scope, selection.proposal_id, ReviewChoice.WITHDRAW).result.outcome == (
        Outcome.WITHDRAWN
    )


def test_final_snapshot_drops_previously_read_comparisons(runtime: Runtime) -> None:
    workspace = Scope(runtime.scope.workspace_id)
    shared = runtime.event(manual_facts(_FACT), scope=workspace)
    service = local_lifecycle(runtime.executor, runtime.registry)
    seed = service.preview(runtime.user, runtime.request(shared))
    selection = _selection(seed)
    service.submit(runtime.user, "seed", seed, selection)
    approved = service.review(runtime.user, "approve", runtime.scope, selection.proposal_id, ReviewChoice.APPROVE)
    found = approved.result.result_ref
    assert found is not None
    catalog = SQLiteValidationCatalog(runtime.executor)
    draft = _draft(runtime)

    class RevokeAfterRead(SQLiteExtractionSource):
        def recheck(self, actor: Actor, request: ExtractionRequest) -> None:
            super().recheck(actor, request)
            visible = catalog.facts(actor, request.scope, (draft.extraction.candidates[0].value.candidate.validity,))
            assert visible[0][0].revision.asset_id == found
            runtime.grants[:] = [Grant(actor.id, request.scope, Action.READ)]

    report = ValidationService(RevokeAfterRead(runtime.executor), runtime.registry, catalog).validate(
        runtime.user, draft.request, draft.extraction,
    )
    assert len(report.candidates) == 1 and report.candidates[0].canonical == ()
    assert str(found) not in repr(report)


def test_explicit_correction_and_stale_revision(runtime: Runtime) -> None:
    service = local_lifecycle(runtime.executor, runtime.registry)
    initial = _draft(runtime)
    first = _selection(initial)
    service.submit(runtime.user, "first", initial, first)
    asset = service.review(runtime.user, "first-review", runtime.scope, first.proposal_id,
                           ReviewChoice.APPROVE, evidence_support_confirmed=True).result.result_ref
    assert asset is not None

    old = _draft(runtime)
    stale = replace(_selection(old), target_id=asset, expected_revision=1)
    correction = _draft(runtime, {**_FACT, "value": 2})
    change = replace(_selection(correction), target_id=asset, expected_revision=1,
                     evidence_change=EvidenceChange.CORRECT)
    with pytest.raises(LifecycleConflict):
        service.submit(runtime.user, "no-reason", correction, change)
    change = replace(change, reason="corrected instrument reading")
    service.submit(runtime.user, "correct", correction, change)
    applied = service.review(runtime.user, "correct-review", runtime.scope, change.proposal_id, ReviewChoice.APPROVE)
    assert applied.result.after_revision == 2
    previous = service.reader.revision(runtime.user, runtime.scope, asset, 1)
    current = service.reader.revision(runtime.user, runtime.scope, asset, 2)
    assert previous is not None and previous.epistemic_state == "verified"
    assert current is not None and current.epistemic_state != "verified"
    assert current.candidate.sources == (correction.request.source,)
    with pytest.raises(LifecycleConflict, match="preview"):
        service.submit(runtime.user, "stale", old, stale)


def test_managed_locator_and_derived_fact_batches_cannot_bypass_lifecycle(runtime: Runtime) -> None:
    def manual(ref: SourceRef) -> Receipt:
        candidate = Candidate(TypedContent("semantic.fact", 2, json.dumps(_FACT)), (ref,))
        return runtime.commands.submit_knowledge(runtime.user, str(new_id()),
                                                Proposal(new_id(), runtime.scope, ProposalOperation.CREATE, candidate))

    plain = runtime.event(b"synthetic manual note")
    with pytest.raises(LifecycleConflict, match="whole source"):
        manual(replace(plain, locator="descriptive section", observed_hash="a" * 64))
    assert manual(replace(plain, locator="descriptive section")).result.outcome == Outcome.PENDING

    batch = runtime.event(manual_facts(_FACT, {**_FACT, "value": 2}))
    plain_derivative = runtime.artifact(batch, b"narrowed manual note")
    with pytest.raises(LifecycleConflict, match="original fact batch"):
        manual(plain_derivative)
    narrowed = runtime.artifact(plain_derivative, manual_facts(_FACT))
    service = local_lifecycle(runtime.executor, runtime.registry)
    preview = service.preview(runtime.user, runtime.request(narrowed))
    with pytest.raises(LifecycleConflict, match="original fact batch"):
        service.submit(runtime.user, "narrowed", preview, _selection(preview))
