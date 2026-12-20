import json

from test_context_contract import TARGET, package

from zaevis.application.context import ContextFailure, ContextPackage, Evidence
from zaevis.application.context_budget import assemble, content_bytes


def build(
    limit: int, optional: bool = False, reverse: bool = False
) -> ContextPackage | ContextFailure:
    p = package(TARGET, extra=True)
    e = p.optional_evidence[0]
    assert isinstance(e, Evidence)
    doc = Evidence.model_validate({**dict(e), "text": '한글😀"\n\\'})
    return assemble(
        scope=p.scope,
        generated_at=p.generated_at,
        project_revision=p.project_revision,
        task_revision=p.task_revision,
        state=p.state,
        rules=p.mandatory_rules[::-1] if reverse else p.mandatory_rules,
        decisions=p.decisions,
        limit=limit,
        ranked=(doc, doc) if optional else (),
    )


def test_content_limit() -> None:
    p = build(8192)
    assert isinstance(p, ContextPackage)
    n = p.budget.used
    assert build(n - 1) == ContextFailure(code="CONTEXT_BUDGET_EXCEEDED")
    exact = build(n, True)
    assert isinstance(exact, ContextPackage) and exact.omitted == ("BUDGET",)
    assert content_bytes(exact) == content_bytes(p)
    assert build(8192, reverse=True) == p


def test_escaping_and_atomic_references() -> None:
    p = build(8192, True)
    assert isinstance(p, ContextPackage)
    assert len(p.optional_evidence) == 1 and len(p.asset_revision_refs) == 3
    obj = json.loads(p.model_dump_json())
    body = {
        k: obj[k]
        for k in (
            "state",
            "mandatory_rules",
            "decisions",
            "asset_revision_refs",
            "optional_evidence",
        )
    }
    n = len(
        json.dumps(
            body, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    )
    assert p.budget.used == n
    exact = build(n, True)
    assert (
        isinstance(exact, ContextPackage)
        and exact.optional_evidence == p.optional_evidence
    )
    small = build(n - 1, True)
    assert (
        isinstance(small, ContextPackage)
        and not small.optional_evidence
        and len(small.asset_revision_refs) == 2
    )
