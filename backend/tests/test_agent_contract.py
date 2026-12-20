import json
from collections.abc import Mapping
from pathlib import Path
from typing import Protocol, cast
from uuid import UUID

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from test_extraction import Runtime

from zaevis.domain.command import IdempotencyConflict, canonical_hash
from zaevis.domain.core import Scope
from zaevis.interfaces.agent_contract import (
    MAX_BYTES,
    ContractError,
    ListKnowledge,
    ProposeKnowledge,
    negotiate,
    operation_names,
    parse_request,
    request_schema,
)
from zaevis.interfaces.http_models import ProposalBody

pytest_plugins = ("test_extraction",)
W = str(UUID(int=1))
P = str(UUID(int=2))
ID = str(UUID(int=3))
BASE = {"version": "1.0", "workspace_id": W}
SOURCE = {"event_id": ID, "observed_hash": "a" * 64}
FACT = {"subject": "회의실", "predicate": "좌석", "value": 12}
PROPOSE: dict[str, object] = {
    "operation": "propose_knowledge",
    "proposal_id": ID,
    "request_key": "offer-1",
    "source": SOURCE,
    "fact": FACT,
}


def wire(fields: Mapping[str, object]) -> bytes:
    return json.dumps({**BASE, **fields}, ensure_ascii=False).encode()


class _Validator(Protocol):
    def is_valid(self, instance: object) -> bool: ...
    def validate(self, instance: object) -> None: ...


def test_contract_snapshot_and_examples() -> None:
    schema = request_schema()
    assert schema == json.loads((Path(__file__).parent / "fixtures/agent-v1.0.schema.json").read_bytes())
    Draft202012Validator.check_schema(schema)
    validator = cast(_Validator, Draft202012Validator(schema))
    examples: list[dict[str, object]] = [
        {"operation": "get_capabilities"},
        {"operation": "list_knowledge"},
        {"operation": "get_knowledge", "asset_id": ID, "revision": 2},
        {"operation": "get_task", "project_id": P, "task_id": ID},
        {"operation": "get_receipt", "request_key": "offer-1"},
        PROPOSE,
    ]
    assert set(operation_names()) == {item["operation"] for item in examples}
    for fields in examples:
        data = wire(fields)
        validator.validate(json.loads(data))
        model = parse_request(data)
        assert parse_request(model.model_dump_json().encode()) == model
        if isinstance(model, ListKnowledge):
            assert model.limit == 25 and model.after is None
    assert negotiate(("2.0", "1.0")) == "1.0"
    with pytest.raises(ContractError, match="UNSUPPORTED_VERSION"):
        negotiate(())
    with pytest.raises(ContractError, match="UNSUPPORTED_VERSION"):
        parse_request(wire({"operation": "get_capabilities", "version": "1.1"}))


@pytest.mark.parametrize("kind", ["event_id", "artifact_version_id"])
@pytest.mark.parametrize("value", [True, 1, 1.0, -0.0, 1.5, "1"])
def test_http_proposal_equivalence(kind: str, value: object) -> None:
    source = {kind: ID, "observed_hash": "a" * 64}
    fact = {**FACT, "value": value}
    request = parse_request(wire({**PROPOSE, "project_id": P, "source": source, "fact": fact}))
    assert isinstance(request, ProposeKnowledge)
    proposal = request.proposal()
    canonical = int(value) if isinstance(value, float) and value.is_integer() else value
    existing = ProposalBody.model_validate(
        {
            "id": ID,
            "operation": "create",
            "candidate": {
                "type_id": "semantic.fact",
                "schema_version": 2,
                "payload": {**fact, "value": canonical},
                "sources": [{**source, "locator": "whole"}],
            },
        }
    )
    assert canonical_hash(proposal) == canonical_hash(existing.value(Scope(UUID(W), UUID(P))))
    assert proposal.candidate and proposal.candidate.epistemic_state == "asserted"
    assert type(json.loads(proposal.candidate.content.payload_json)["value"]) is type(canonical)


@pytest.mark.parametrize(
    "fields",
    [
        {"operation": "approve"},
        {"operation": "apply_activation"},
        {"operation": "get_task", "task_id": ID},
        {"operation": "get_knowledge", "asset_id": ID, "revision": True},
        {"operation": "get_knowledge", "asset_id": "bad"},
        {"operation": "list_knowledge", "limit": 101},
        {"operation": "list_knowledge", "limit": "1"},
        {"operation": "get_capabilities", "request_key": "key"},
        {"operation": "get_receipt", "request_key": "invalid key"},
        {**PROPOSE, "version": 1},
        {**PROPOSE, "actor": ID},
        {**PROPOSE, "grants": ["read"]},
        {**PROPOSE, "token": "secret"},
        {**PROPOSE, "source": {**SOURCE, "artifact_version_id": ID}},
        {**PROPOSE, "source": {"observed_hash": "a" * 64}},
        {**PROPOSE, "source": {**SOURCE, "observed_hash": "wrong"}},
        {**PROPOSE, "fact": {**FACT, "verified": True}},
        {**PROPOSE, "fact": {**FACT, "subject": " "}},
        {**PROPOSE, "fact": {**FACT, "value": float("nan")}},
        {**PROPOSE, "fact": {**FACT, "value": 2**53}},
        {**PROPOSE, "fact": {**FACT, "value": {}}},
    ],
)
def test_invalid(fields: dict[str, object]) -> None:
    with pytest.raises(ContractError, match="^INVALID_REQUEST$"):
        parse_request(wire(fields))


def test_wire_limits_and_duplicates() -> None:
    data = wire(PROPOSE)
    assert parse_request(data.ljust(MAX_BYTES)) == parse_request(data)
    for invalid in (
        data.ljust(MAX_BYTES + 1),
        b"{}",
        b"[]",
        b"\xff",
        data + data,
        data.replace(b'"value":', b'"value":true,"value":'),
        data.replace(b'"version":', b'"version":"2.0","version":'),
    ):
        with pytest.raises(ContractError, match="^INVALID_REQUEST$"):
            parse_request(invalid)


def number(token: str) -> bytes:
    return wire({**PROPOSE, "fact": {**FACT, "value": "TOKEN"}}).replace(b'"TOKEN"', token.encode())


@pytest.mark.parametrize(
    "token",
    [
        "9007199254740992.0",
        "-9007199254740993.0",
        "9007199254740993e0",
        "1e-400",
        "1e400",
        "1e9999999999999999999999",
        "0.10000000000000001",
        "9007199254740990.9",
    ],
)
def test_lossy_number(token: str) -> None:
    with pytest.raises(ContractError, match="INVALID_REQUEST"):
        parse_request(number(token))


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("9007199254740991.0", 2**53 - 1),
        ("-9007199254740991e0", 1 - 2**53),
        ("0.100", 0.1),
        ("1.25e-1", 0.125),
    ],
)
def test_exact_number(token: str, expected: float) -> None:
    request = parse_request(number(token))
    assert isinstance(request, ProposeKnowledge) and request.fact.value == expected


@pytest.mark.parametrize(("first", "retry"), [("1.0", "1"), ("1e0", "1"), ("-0.0", "0"), ("1.50", "1.5")])
def test_retry_receipt(runtime: Runtime, first: str, retry: str) -> None:
    source = runtime.event(b"fixture")

    def proposal(token: str) -> ProposeKnowledge:
        body = wire(
            {
                **PROPOSE,
                "workspace_id": str(runtime.scope.workspace_id),
                "project_id": str(runtime.scope.project_id),
                "source": {"event_id": str(source.event_id), "observed_hash": source.observed_hash},
                "fact": {**FACT, "value": "TOKEN"},
            }
        )
        request = parse_request(body.replace(b'"TOKEN"', token.encode()))
        assert isinstance(request, ProposeKnowledge)
        return request

    a, b = proposal(first), proposal(retry)
    assert canonical_hash(a.proposal()) == canonical_hash(b.proposal())
    submit = runtime.commands.submit_knowledge
    receipt = submit(runtime.user, a.request_key, a.proposal())
    assert submit(runtime.user, b.request_key, b.proposal()) == receipt
    for changed in ("true", '"1"', "2"):
        with pytest.raises(IdempotencyConflict):
            submit(runtime.user, a.request_key, proposal(changed).proposal())


@pytest.mark.parametrize("offered", ["11.0", "1.01", ["1.0"], ("1.0", 1), None])
def test_bad_offer(offered: object) -> None:
    with pytest.raises(ContractError, match="INVALID_REQUEST"):
        negotiate(offered)


@pytest.mark.parametrize("checker", [None, FormatChecker()])
def test_uuid_grammar(checker: FormatChecker | None) -> None:
    validator = cast(_Validator, Draft202012Validator(request_schema(), format_checker=checker))
    standard = "ABCDEF01-2345-6789-ABCD-EF0123456789"
    for value in (
        standard,
        standard.lower(),
        standard.replace("-", ""),
        "{" + standard + "}",
        "urn:uuid:" + standard,
        standard + "\n",
    ):
        valid = value.lower() == standard.lower()
        for fields in (
            {"operation": "get_capabilities", "workspace_id": value},
            {"operation": "list_knowledge", "after": value},
            {"operation": "get_knowledge", "asset_id": value},
            {"operation": "get_task", "task_id": value, "project_id": P},
            {"operation": "get_task", "task_id": ID, "project_id": value},
            {**PROPOSE, "project_id": value},
            {**PROPOSE, "proposal_id": value},
            {**PROPOSE, "source": {**SOURCE, "event_id": value}},
            {**PROPOSE, "source": {"artifact_version_id": value, "observed_hash": SOURCE["observed_hash"]}},
        ):
            raw = wire(fields)
            assert validator.is_valid(json.loads(raw)) == valid
            if valid:
                parse_request(raw)
            else:
                with pytest.raises(ContractError, match="INVALID_REQUEST"):
                    parse_request(raw)
