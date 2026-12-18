import json
from pathlib import Path
from typing import Protocol, cast
from uuid import UUID

import pytest
from jsonschema import Draft202012Validator

from zaevis.domain.command import canonical_hash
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


def wire(fields: dict[str, object]) -> bytes:
    return json.dumps({**BASE, **fields}, ensure_ascii=False).encode()


class _Validator(Protocol):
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
@pytest.mark.parametrize("value", [True, 1, 1.5, "1"])
def test_http_proposal_equivalence(kind: str, value: object) -> None:
    source = {kind: ID, "observed_hash": "a" * 64}
    fact = {**FACT, "value": value}
    request = parse_request(wire({**PROPOSE, "project_id": P, "source": source, "fact": fact}))
    assert isinstance(request, ProposeKnowledge)
    proposal = request.proposal()
    existing = ProposalBody.model_validate(
        {
            "id": ID,
            "operation": "create",
            "candidate": {
                "type_id": "semantic.fact",
                "schema_version": 2,
                "payload": fact,
                "sources": [{**source, "locator": "whole"}],
            },
        }
    )
    assert canonical_hash(proposal) == canonical_hash(existing.value(Scope(UUID(W), UUID(P))))
    assert proposal.candidate and proposal.candidate.epistemic_state == "asserted"
    assert type(json.loads(proposal.candidate.content.payload_json)["value"]) is type(value)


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
