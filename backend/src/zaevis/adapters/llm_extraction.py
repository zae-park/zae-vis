"""One extraction per adapter. Bind verified excerpts without rewriting SourceRef."""

import json
from dataclasses import dataclass
from hashlib import sha256
from time import monotonic
from typing import Literal

from pydantic import BaseModel, ConfigDict

from zaevis.adapters.manual_extraction import FACT_SCHEMA
from zaevis.adapters.providers.offline import decode
from zaevis.application.extraction import candidate_fingerprint
from zaevis.domain.knowledge import Candidate, TypedContent
from zaevis.ports.extraction import (
    AdapterResult,
    CheckCancellation,
    ExtractedCandidate,
    ExtractionInput,
    ExtractionIssue,
    ExtractionMethod,
    IssueCode,
    Uncertainty,
)
from zaevis.ports.llm import MAX_OUTPUT, ModelRequest, Provider


class Fact(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    subject: str
    predicate: str
    value: str | int | float | bool
    quote: str


class Output(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: int
    candidates: list[Fact]
    abstain: Literal["ambiguous", "no_evidence"] | None


@dataclass(frozen=True, slots=True)
class Citation:
    text: str
    locator: str
    digest: str


def issue(code: IssueCode) -> AdapterResult:
    return AdapterResult(issues=(ExtractionIssue(code),))


class LLMExtraction:
    method = ExtractionMethod("llm-fact", 1)

    def __init__(self, provider: Provider) -> None:
        self.provider = provider
        self.citations: dict[str, Citation] = {}
        self.duplicates = 0

    def extract(self, input_: ExtractionInput, check_cancelled: CheckCancellation) -> AdapterResult:
        request, data = input_.request, input_.content
        self.citations = {}
        self.duplicates = 0
        check_cancelled()
        if request.contract_version != 1:
            return issue(IssueCode.UNSUPPORTED_CONTRACT)
        if request.allowed != (FACT_SCHEMA,):
            return issue(IssueCode.UNSUPPORTED_SCHEMA)
        if request.source.locator != "whole":
            return issue(IssueCode.INVALID_LOCATOR)
        if len(data) > min(request.max_bytes, 262144):
            return issue(IssueCode.LIMIT_EXCEEDED)
        try:
            text = data.decode()
        except UnicodeError:
            return issue(IssueCode.NO_EVIDENCE)
        if not text.strip() or "\x00" in text:
            return issue(IssueCode.NO_EVIDENCE)
        deadline = monotonic() + 30

        def checkpoint() -> None:
            check_cancelled()
            if monotonic() >= deadline:
                raise TimeoutError

        response = self.provider.complete(ModelRequest(text), checkpoint)
        checkpoint()
        if len(response.body) > MAX_OUTPUT:
            return issue(IssueCode.LIMIT_EXCEEDED)
        try:
            output = Output.model_validate(decode(response.body))
            if output.version != 1 or bool(output.candidates) == bool(output.abstain):
                return issue(IssueCode.INVALID_OUTPUT)
            if output.abstain:
                return issue(IssueCode(output.abstain))
            if len(output.candidates) > min(request.max_candidates, 32):
                return issue(IssueCode.LIMIT_EXCEEDED)
            items: dict[str, ExtractedCandidate] = {}
            citations: dict[str, Citation] = {}
            for fact in output.candidates:
                checkpoint()
                if any(
                    isinstance(v, str) and not v.strip()
                    for v in (fact.subject, fact.predicate, fact.value, fact.quote)
                ):
                    return issue(IssueCode.INVALID_OUTPUT)
                quote = fact.quote.encode()
                if len(quote) > 2048:
                    return issue(IssueCode.LIMIT_EXCEEDED)
                start = data.find(quote)
                if start < 0 or data.find(quote, start + 1) >= 0:
                    return issue(IssueCode.AMBIGUOUS)
                citation = Citation(fact.quote, f"bytes:{start}:{start + len(quote)}", sha256(quote).hexdigest())
                payload = json.dumps(
                    fact.model_dump(exclude={"quote"}), sort_keys=True, ensure_ascii=False, allow_nan=False
                )
                payload.encode()
                candidate = Candidate(
                    TypedContent(FACT_SCHEMA.type_id, FACT_SCHEMA.version, payload), (request.source,)
                )
                item = ExtractedCandidate(candidate, Uncertainty.UNREVIEWED_ASSERTION)
                key = candidate_fingerprint(request, self.method, item)
                if key in citations and citations[key] != citation:
                    return issue(IssueCode.AMBIGUOUS)
                citations[key] = citation
                items[key] = item
            self.citations = citations
            self.duplicates = len(output.candidates) - len(items)
            return AdapterResult(tuple(items[k] for k in sorted(items)))
        except (ValueError, RecursionError, OverflowError):
            return issue(IssueCode.INVALID_OUTPUT)
