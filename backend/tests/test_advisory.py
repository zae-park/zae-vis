"""Issue #7 A10: advisory duplicate / contradiction hints. Hints only; synthetic data."""

import json
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from test_agent_access import Client
from test_context_required import approve

from zaevis.domain.advisory import Existing, HintKind, hints, negative, similarity
from zaevis.domain.core import Actor, ActorKind
from zaevis.domain.knowledge import Candidate, Proposal, ProposalOperation, TypedContent
from zaevis.infrastructure.advisory import advise, advise_proposal
from zaevis.infrastructure.knowledge import SQLiteKnowledgeRepository

pytest_plugins = ("test_agent_access",)
RULE = "procedural.instruction"


def rule(text: str) -> str:
    return json.dumps({"instruction": text, "applicability": "release", "priority": 1.0}, ensure_ascii=False)


def existing(*texts: str, type_id: str = RULE) -> tuple[tuple[Existing, ...], list[UUID]]:
    ids = [uuid4() for _ in texts]
    return tuple(Existing(i, 1, type_id, rule(t)) for i, t in zip(ids, texts, strict=True)), ids


SAME = [
    ("배포 전에 통합 테스트를 실행한다", "배포 전 통합 테스트를 실행한다"),
    ("회의록은 매주 금요일에 정리한다", "회의록은 매주 금요일 정리한다"),
]
DIFFERENT = [
    ("배포 전에 통합 테스트를 실행한다", "배포 전에 린트를 실행한다"),
    ("회의록은 매주 금요일에 정리한다", "회고는 매달 말일에 한다"),
    ("배포 전에 통합 테스트를 실행한다", "주말에는 배포하지 않는다"),
]
OPPOSITE = [
    ("배포 전에 통합 테스트를 실행한다", "배포 전에 통합 테스트를 실행하지 않는다"),
    ("main 브랜치에 직접 푸시한다", "main 브랜치에 직접 푸시하지 마라"),
    ("Run integration tests before deploy", "Do not run integration tests before deploy"),
]


@pytest.mark.parametrize(("new", "old"), SAME)
def test_near_duplicate(new: str, old: str) -> None:
    store, ids = existing(old)
    (hint,) = hints(RULE, rule(new), store)
    assert hint.kind == HintKind.NEAR_DUPLICATE and hint.asset_id == ids[0] and hint.score >= 0.8


@pytest.mark.parametrize(("new", "old"), DIFFERENT)
def test_different_rules_are_quiet(new: str, old: str) -> None:
    store, _ = existing(old)
    assert hints(RULE, rule(new), store) == ()


@pytest.mark.parametrize(("new", "old"), OPPOSITE)
def test_opposite_polarity_is_a_possible_contradiction(new: str, old: str) -> None:
    assert negative(old) and not negative(new)
    for a, b in ((new, old), (old, new)):
        store, _ = existing(b)
        (hint,) = hints(RULE, rule(a), store)
        assert hint.kind == HintKind.POSSIBLE_CONTRADICTION


def test_decisions_same_topic_different_choice() -> None:
    def decision(topic: str, choice: str) -> str:
        return json.dumps({"topic": topic, "decision": choice, "rationale": "r", "decision_status": "active"},
                          ensure_ascii=False)

    old = Existing(uuid4(), 3, "project.decision", decision("결제 대행사", "Stripe를 쓴다"))
    (hint,) = hints("project.decision", decision("결제 대행사", "토스페이먼츠로 바꾼다"), (old,))
    assert hint.kind == HintKind.SAME_TOPIC_DIFFERENT_DECISION and hint.revision == 3
    (dup,) = hints("project.decision", decision("결제 대행사", "Stripe를 쓴다"), (old,))
    assert dup.kind == HintKind.NEAR_DUPLICATE
    assert hints("project.decision", decision("배포 주기", "매주"), (old,)) == ()


def test_only_same_type_free_text_and_bounded() -> None:
    store, _ = existing("배포 전 통합 테스트를 실행한다", type_id="project.decision")
    assert hints(RULE, rule("배포 전 통합 테스트를 실행한다"), store) == ()
    fact = json.dumps({"subject": "room", "predicate": "seats", "value": 12})
    assert hints("semantic.fact", fact, store) == (), "structured facts are left to the existing validation"
    assert hints(RULE, "not json", store) == () and hints(RULE, "[]", store) == ()
    many, _ = existing(*(["배포 전 통합 테스트를 실행한다"] * 20))
    result = hints(RULE, rule("배포 전에 통합 테스트를 실행한다"), many)
    assert len(result) == 5 and [h.asset_id for h in result] == sorted(h.asset_id for h in result)
    assert similarity("", "x") == 0.0 and similarity("같다", "같다") == 1.0


def test_against_stored_knowledge(client: Client) -> None:
    r = client.runtime
    old = approve(client, r.scope, "배포 전 통합 테스트를 실행한다")
    approve(client, r.other, "배포 전 통합 테스트를 실행하지 않는다")  # other project: not compared
    (hint,) = advise(r.executor, r.user, r.scope, RULE, rule("배포 전에 통합 테스트를 실행한다"))
    assert (hint.kind, hint.asset_id) == (HintKind.NEAR_DUPLICATE, old)
    (contra,) = advise(r.executor, r.user, r.scope, RULE, rule("배포 전에 통합 테스트를 실행하지 마라"))
    assert contra.kind == HintKind.POSSIBLE_CONTRADICTION and contra.asset_id == old
    assert advise(r.executor, r.user, r.scope, RULE, rule("배포 전 통합 테스트를 실행한다"), exclude=old) == ()
    stranger = Actor(uuid4(), r.scope.workspace_id, ActorKind.USER)
    with pytest.raises(PermissionError):
        advise(r.executor, stranger, r.scope, RULE, rule("아무거나"))


def test_pending_proposal_is_hinted_but_not_changed(client: Client) -> None:
    r = client.runtime
    old = approve(client, r.scope, "배포 전 통합 테스트를 실행한다")
    repo = SQLiteKnowledgeRepository(client.api.path, r.registry)
    source = r.event("새 규칙".encode(), scope=r.scope)
    proposal = Proposal(uuid4(), r.scope, ProposalOperation.CREATE,
                        Candidate(TypedContent(RULE, 1, rule("배포 전에 통합 테스트를 실행하지 않는다")), (source,)))
    repo.submit(proposal, r.user, tuple(r.grants), datetime.now(UTC))
    before = repo.get_proposal(proposal.id, r.scope)
    (hint,) = advise_proposal(r.executor, r.user, r.scope, proposal.id)
    assert hint.kind == HintKind.POSSIBLE_CONTRADICTION and hint.asset_id == old
    assert repo.get_proposal(proposal.id, r.scope) == before, "advice never changes the proposal"
    assert advise_proposal(r.executor, r.user, r.scope, uuid4()) == ()
    # An update is not compared with the asset it replaces.
    latest = repo.get_latest(old, r.scope)
    assert latest is not None
    update = Proposal(uuid4(), r.scope, ProposalOperation.UPDATE,
                      Candidate(TypedContent(RULE, 1, rule("배포 전에 통합 테스트를 실행한다")), latest.candidate.sources),
                      old, 1)
    repo.submit(update, r.user, tuple(r.grants), datetime.now(UTC))
    assert advise_proposal(r.executor, r.user, r.scope, update.id) == ()
