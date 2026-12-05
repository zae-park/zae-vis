"""Explicit UTF-8 fact records for manual use and synthetic fixtures."""

import json
from typing import cast

from zaevis.domain.knowledge import Candidate, TypedContent
from zaevis.ports.extraction import (
    AdapterResult,
    CheckCancellation,
    ExtractedCandidate,
    ExtractionInput,
    ExtractionIssue,
    ExtractionMethod,
    IssueCode,
    KnowledgeSchema,
    Uncertainty,
)

FACT_SCHEMA = KnowledgeSchema("semantic.fact", 2)
MANUAL_HEADER = "zaevis.manual-facts/v1"
_FIELDS = {"subject", "predicate", "value"}


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate fact property")
    return result


class ManualExtraction:
    method = ExtractionMethod("manual-facts", 1)

    def extract(self, input_: ExtractionInput, check_cancelled: CheckCancellation) -> AdapterResult:
        check_cancelled()
        request = input_.request
        if request.contract_version != 1:
            return AdapterResult(issues=(ExtractionIssue(IssueCode.UNSUPPORTED_CONTRACT),))
        issues = tuple(ExtractionIssue(IssueCode.UNSUPPORTED_SCHEMA, schema)
                       for schema in request.allowed if schema != FACT_SCHEMA)
        if FACT_SCHEMA not in request.allowed:
            return AdapterResult(issues=issues)
        try:
            text = input_.content.decode("utf-8")
        except UnicodeError:
            return AdapterResult(issues=(*issues, ExtractionIssue(IssueCode.NO_EVIDENCE)))
        header, _, body = text.partition("\n")
        if header.rstrip("\r") != MANUAL_HEADER or not body.strip():
            return AdapterResult(issues=(*issues, ExtractionIssue(IssueCode.NO_EVIDENCE)))

        candidates: dict[str, ExtractedCandidate] = {}
        try:
            for line in body.split("\n"):
                check_cancelled()
                if not line.strip():
                    continue
                raw = json.loads(line, object_pairs_hook=_unique_object)
                if not isinstance(raw, dict):
                    raise TypeError("expected a fact object")
                fact = cast(dict[str, object], raw)
                if (set(fact) != _FIELDS or not isinstance(fact["subject"], str) or not fact["subject"].strip()
                        or not isinstance(fact["predicate"], str) or not fact["predicate"].strip()
                        or type(fact["value"]) not in (str, int, float, bool)):
                    raise ValueError("incomplete or ambiguous fact")
                content = TypedContent(FACT_SCHEMA.type_id, FACT_SCHEMA.version, json.dumps(fact, allow_nan=False))
                candidates[content.payload_json] = ExtractedCandidate(
                    Candidate(content, (request.source,)), Uncertainty.UNREVIEWED_ASSERTION,
                )
                if len(candidates) > request.max_candidates:
                    return AdapterResult(issues=(*issues, ExtractionIssue(IssueCode.LIMIT_EXCEEDED)))
        except (TypeError, ValueError, RecursionError):
            return AdapterResult(issues=(*issues, ExtractionIssue(IssueCode.AMBIGUOUS)))
        return AdapterResult(tuple(candidates[key] for key in sorted(candidates)), issues)
