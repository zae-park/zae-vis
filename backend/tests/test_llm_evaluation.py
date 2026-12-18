"""Offline regression benchmark. No provider receives the reference answers."""

import json
import os
from collections import Counter
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import BaseModel, ConfigDict, TypeAdapter
from test_extraction import Runtime

from zaevis.adapters.llm_extraction import Output
from zaevis.adapters.providers.offline import (
    CompatibleProvider,
    FakeProvider,
    MemoryTransport,
)
from zaevis.domain.command import canonical_hash
from zaevis.infrastructure.llm_preview import OfflineFixture, preview_model
from zaevis.ports.llm import ModelResponse
from zaevis.ports.validation import Relation

pytest_plugins = ("test_extraction",)
DATA = Path(__file__).parent / "fixtures" / "llm"
CATEGORIES = {"meeting", "commit", "agent", "memo", "conflict", "empty", "injection", "mixed"}


class Expected(BaseModel):
    payload: dict[str, str | int | float | bool]
    locator: str


class Case(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    id: str
    category: str
    text: str
    expected: list[Expected]
    abstain: str | None
    conflict: bool


def ratio(n: int, d: int) -> float | None:
    return n / d if d else None


def evaluate(
    runtime: Runtime, cases: list[Case], responses: dict[str, object], compatible: bool
) -> dict[str, object]:
    counts = Counter(c.category for c in cases)
    ids = {c.id for c in cases}
    if set(counts) != CATEGORIES or min(counts.values()) < 3 or len(ids) != len(cases) or ids != responses.keys():
        raise ValueError("incomplete evaluation")
    tp = fp = fn = required = correct = duplicates = 0
    matrix: Counter[str] = Counter()
    scores: dict[str, object] = {}
    versions: dict[str, str] = {}
    for case in cases:
        raw = json.dumps(responses[case.id], ensure_ascii=False)
        if compatible:
            wire = json.dumps(
                {
                    "choices": [
                        {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": raw}}
                    ]
                }
            )
            provider = CompatibleProvider(MemoryTransport(wire.encode()))
        else:
            provider = FakeProvider(ModelResponse(raw.encode()))
        fixture = OfflineFixture(runtime.scope, runtime.event(case.text.encode()), provider)
        result = preview_model(runtime.executor, runtime.registry, runtime.user, uuid4(), fixture)
        versions = result.versions
        issues = [i.code.value for i in result.extraction.issues]
        if any(code not in ("no_evidence", "ambiguous") for code in issues):
            raise ValueError("failed case " + case.id)
        # Public previews also use AMBIGUOUS for discarded predictions. Only
        # an explicit abstention in the supplied response is scoreable.
        if issues:
            output = Output.model_validate_json(raw)
            if output.candidates or issues != [output.abstain]:
                raise ValueError("failed case " + case.id)
        if bool(case.expected) == bool(case.abstain):
            raise ValueError("invalid reference")
        if len(result.citations) != len(result.extraction.candidates) or any(
            row.schema != "pass" or row.integrity != "pass" for row in result.report.candidates
        ):
            raise ValueError("unverified selection")
        expected = Counter((canonical_hash(e.payload), e.locator) for e in case.expected)
        actual = Counter(
            (
                canonical_hash(json.loads(c.value.candidate.content.payload_json)),
                result.citations[c.fingerprint].locator,
            )
            for c in result.extraction.candidates
        )
        hit = (expected & actual).total()
        tp += hit
        fp += actual.total() - hit
        fn += expected.total() - hit
        duplicates += result.duplicates
        if case.abstain:
            required += 1
            correct += int(issues == [case.abstain])
        conflict = any(row.relation == Relation.CONFLICTING_VALUE for row in result.report.candidates)
        matrix[("actual_" if case.conflict else "negative_") + ("flagged" if conflict else "clear")] += 1
        scores[case.id] = {
            "prediction_count": actual.total(),
            "hits": hit,
            "issues": issues,
            "conflict": conflict,
            "match": actual == expected
            and issues == ([case.abstain] if case.abstain else [])
            and case.conflict == conflict,
        }
    if not tp + fp:
        raise ValueError("no predictions")
    return {
        "versions": versions,
        "fixture": "gold-v1",
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "duplicates": duplicates,
        "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn),
        "unsupported": ratio(fp, tp + fp),
        "abstention": ratio(correct, required),
        "correct": correct,
        "required": required,
        "confusion": dict(matrix),
        "cases": scores,
    }


def test_gold(runtime: Runtime, tmp_path: Path) -> None:
    cases = TypeAdapter(list[Case]).validate_json((DATA / "gold.json").read_bytes())
    reports: dict[str, dict[str, object]] = {}
    for label in ("fixed-a", "fixed-b"):
        responses = TypeAdapter(dict[str, object]).validate_json((DATA / (label + ".json")).read_bytes())
        report = evaluate(runtime, cases, responses, label == "fixed-b")
        encoded = json.dumps(report, sort_keys=True)
        (tmp_path / (label + ".json")).write_text(encoded, encoding="utf-8")
        reports[label] = report
        assert report == evaluate(runtime, cases, responses, label == "fixed-b")
        if label == "fixed-a":
            assert (report["tp"], report["fp"], report["fn"], report["duplicates"]) == (21, 0, 0, 1)
            assert report["abstention"] == 1 and report["confusion"] == {"actual_flagged": 3, "negative_clear": 21}
            assert '"match": false' not in encoded
        else:
            assert (report["tp"], report["fp"], report["fn"]) == (18, 1, 3)
            assert report["abstention"] == 5 / 6 and report["confusion"] == {
                "actual_flagged": 2,
                "actual_clear": 1,
                "negative_clear": 21,
            }
    destination = os.getenv("ZAEVIS_SYNTHETIC_REPORT")
    if destination:
        Path(destination).write_text(json.dumps(reports, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    with pytest.raises(ValueError):
        evaluate(runtime, [], {}, False)
    with pytest.raises(ValueError):
        evaluate(runtime, cases[1:], responses, False)
    with pytest.raises(ValueError):
        evaluate(
            runtime, cases, {c.id: {"version": 1, "candidates": [], "abstain": "ambiguous"} for c in cases}, False
        )
    with pytest.raises(ValueError, match="failed case"):
        evaluate(runtime, cases, {**responses, cases[0].id: {"bad": 1}}, False)
    assert ratio(0, 0) is None


@pytest.mark.parametrize("compatible", [False, True], ids=["fake", "memory"])
@pytest.mark.parametrize("quote", ["좌석 12개", "내일"], ids=["missing", "repeated"])
def test_rejected_quote_is_not_abstention(runtime: Runtime, compatible: bool, quote: str) -> None:
    cases = TypeAdapter(list[Case]).validate_json((DATA / "gold.json").read_bytes())
    responses = TypeAdapter(dict[str, object]).validate_json((DATA / "fixed-a.json").read_bytes())
    case = next(c for c in cases if c.id == "agent-3")
    case.text = "내일 또는 내일 이후"
    assert evaluate(runtime, cases, responses, compatible)["correct"] == 6
    responses[case.id] = {
        "version": 1,
        "candidates": [{"subject": "room", "predicate": "seats", "value": 12, "quote": quote}],
        "abstain": None,
    }
    with pytest.raises(ValueError, match="failed case agent-3"):
        evaluate(runtime, cases, responses, compatible)
