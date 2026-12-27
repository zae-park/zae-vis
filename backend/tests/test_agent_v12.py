"""Offline contract tests. No new authorization or command implementation."""

import base64
import json
from hashlib import sha256
from pathlib import Path
from typing import Any, Protocol, cast, get_args

import pytest
from jsonschema import Draft202012Validator

from zaevis.domain.command import Operation
from zaevis.interfaces import agent_contract as public
from zaevis.interfaces import agent_contract_v12 as draft
from zaevis.interfaces import agent_result_v12 as results

type Obj = dict[str, Any]
ROOT = Path(__file__).parent


def fixture(name: str) -> Any:
    return json.loads((ROOT / "fixtures" / f"agent-v1.2.{name}.json").read_bytes())


EXAMPLES: list[Obj] = fixture("examples")
POLICY: Obj = fixture("policy")
W, P, T, V = (f"00000000-0000-0000-0000-{i:012x}" for i in range(10, 14))


def wire(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False).encode()


def example(op: str) -> Obj:
    return next(item for item in EXAMPLES if item["request"]["operation"] == op)


def request(op: str, **fields: object) -> Obj:
    return {**example(op)["request"], **fields}


def result(op: str, **fields: object) -> Obj:
    envelope = example(op)["response"]
    return {**envelope, "result": {**envelope["result"], **fields}}


class Validator(Protocol):
    def is_valid(self, instance: object) -> bool: ...


def validator(name: str) -> Validator:
    schema = fixture(name)
    Draft202012Validator.check_schema(schema)
    return cast(Validator, Draft202012Validator(schema))


REQ = validator("schema")
RES = validator("result.schema")


def test_snapshots_and_isolation() -> None:
    assert draft.request_schema() == fixture("schema")
    assert results.result_schema() == fixture("result.schema")
    ops = {ex["request"]["operation"] for ex in EXAMPLES}
    assert len(ops) == 20 and ops == set(public.operation_names("1.1")) | set(
        draft.MATRIX
    )
    assert ops == set(fixture("schema")["discriminator"]["mapping"])
    assert public.SUPPORTED_VERSIONS == ("1.2","1.1", "1.0")
    assert public.negotiate(("1.0","1.2", "1.1")) == "1.2"
    assert set(public.operation_names("1.2")) == ops
    with pytest.raises(public.ContractError, match="UNSUPPORTED_VERSION"):
        public.negotiate(("1.3",))
    for ver in public.LEGACY_VERSIONS:
        assert not set(public.operation_names(ver)).intersection(draft.MATRIX)
        for op in draft.MATRIX:
            with pytest.raises(public.ContractError, match="INVALID_REQUEST"):
                public.parse_request(wire(request(op, version=ver)))
    for path in (ROOT.parent / "src" / "zaevis").rglob("*.py"):
        if not path.name.endswith("_v12.py") and path.name != "agent_contract.py":
            assert "agent_contract_v12" not in path.read_text("utf-8")
            assert "agent_result_v12" not in path.read_text("utf-8")


@pytest.mark.parametrize(
    "sample", EXAMPLES, ids=[s["request"]["operation"] for s in EXAMPLES]
)
def test_examples(sample: Obj) -> None:
    req, ans = sample["request"], sample["response"]
    assert REQ.is_valid(req) and RES.is_valid(ans)
    parsed = draft.parse_request(wire(req))
    results.check_pair(parsed, results.parse_result(wire(ans)))
    with pytest.raises(public.ContractError, match="UNSUPPORTED_VERSION"):
        public.parse_request(wire(req))
    if isinstance(parsed, draft.Write):
        assert isinstance(parsed, draft.Mutation)
        assert draft.request_hash(parsed) == sample["hash"]
    for bad in (
        "actor_id",
        "owner_id",
        "grant",
        "clock",
        "lease_until",
        "path",
        "body",
        "objective",
    ):
        invalid = {**req, bad: "internal"}
        assert not REQ.is_valid(invalid)
        with pytest.raises(public.ContractError):
            draft.parse_request(wire(invalid))
    for bad in (
        "secret",
        "path",
        "grant",
        "owner_id",
        "source_fence",
        "target_profile_id",
        "exception",
    ):
        invalid = {**ans, "result": {**ans["result"], bad: "internal"}}
        assert not RES.is_valid(invalid)
        with pytest.raises(ValueError):
            results.parse_result(wire(invalid))


@pytest.mark.parametrize("op", sorted(draft.MATRIX))
def test_exact_scope(op: str) -> None:
    for field in ("workspace_id", "project_id", "task_id", "version", "operation"):
        raw = request(op)
        del raw[field]
        assert not REQ.is_valid(raw)
        with pytest.raises(public.ContractError):
            draft.parse_request(wire(raw))


@pytest.mark.parametrize(
    "bad",
    [
        b"[]",
        b"null",
        b"\xff",
        b'{"version":"1.2","version":"1.2"}',
        wire(request("create_checkpoint")).replace(
            b'"summary":', b'"summary":"a","summary":'
        ),
        *(
            wire(request("claim_task")).replace(
                b'"expected_revision": 2', b'"expected_revision": ' + val
            )
            for val in (
                b"NaN",
                b"Infinity",
                b"true",
                b"2.0",
                b"2e0",
                b"9007199254740992",
                b"1.00000000000000001",
            )
        ),
        wire(request("propose_knowledge")).replace(
            b'"value": 5', b'"value": 0.123456789123456789'
        ),
    ],
)
def test_raw(bad: bytes) -> None:
    with pytest.raises(public.ContractError):
        draft.parse_request(bad)


def test_size_and_unicode() -> None:
    raw = wire(request("claim_task")).ljust(65536)
    draft.parse_request(raw)
    with pytest.raises(public.ContractError):
        draft.parse_request(raw + b" ")
    draft.parse_request(wire(request("update_task", next_action="🙂" * 1024)))
    with pytest.raises(public.ContractError):
        draft.parse_request(wire(request("update_task", next_action="🙂" * 1025)))
    draft.parse_request(
        wire(
            request(
                "claim_task",
                expected_revision=2**53 - 1,
                lease_seconds=86400,
                request_key="A" * 128,
            )
        )
    )
    passed = request("update_task")["criterion_results"][0]
    for items in (
        [passed, passed],
        [{**passed, "criterion_id": "가" * 86}],
        [{**passed, "evidence_artifact_version_ids": [V, V.upper()]}],
    ):
        with pytest.raises(public.ContractError):
            draft.parse_request(wire(request("update_task", criterion_results=items)))


@pytest.mark.parametrize(
    "bad",
    [
        request("get_receipt", task_id=T, project_id=P),
        request("get_receipt", command="claim_task"),
        request("get_receipt", command="task.claim", task_id=T, project_id=P),
        request("get_capabilities", task_id=T),
        request("get_context", checkpoint_id=V),
        request("claim_task", expected_fence=-1),
        request("renew_task", expected_fence=0),
        request("reacquire_task", lease_seconds=86401),
        request("offer_handoff", offer_seconds=0),
        request("update_task", status="blocked"),
        request("update_task", blockers=["x"] * 33),
        request(
            "update_task",
            criterion_results=[
                {
                    "criterion_id": "x",
                    "result": "passed",
                    "evidence_artifact_version_ids": list[str](),
                }
            ],
        ),
        request("update_task", details={"objective": "replace"}),
        request("finish_task", status="completed"),
        request("create_checkpoint", notes={"summary": "x", "artifacts": [V] * 65}),
        request(
            "create_checkpoint",
            notes={"summary": "x", "tests": [{"name": "x", "result": "passed"}] * 33},
        ),
        request("offer_handoff", target_actor_id=T),
        request("accept_handoff", expected_fence=1),
        request("end_handoff", outcome="accepted"),
        request("list_handoffs", after=None),
        request("get_evidence", locator="bytes:01:2"),
        request("get_evidence", locator="https://invalid.test"),
        request("get_evidence", observed_hash="A" * 64),
        request("get_evidence", observed_hash=None),
        request("get_evidence", event_id=V),
        request("get_evidence", mode="execute"),
        request("claim_task", task_id=T.replace("-", "")),
        request("claim_task", request_key="a" * 129),
        request("claim_task", version="1.1"),
        request("get_handoff", operation="recover_task"),
    ],
)
def test_invalid_schema_and_parser(bad: Obj) -> None:
    assert not REQ.is_valid(bad)
    with pytest.raises(public.ContractError):
        draft.parse_request(wire(bad))


def test_evidence() -> None:
    for locator in ("bytes:1:1", "bytes:2:1", "bytes:0:10000000"):
        with pytest.raises(public.ContractError):
            draft.parse_request(wire(request("get_evidence", locator=locator)))
    for n in (65536, 65537):
        data = b"x" * n
        digest = sha256(data).hexdigest()
        res = result(
            "get_evidence",
            byte_length=n,
            content_base64=base64.b64encode(data).decode(),
            observed_hash=digest,
            digest=digest,
        )
        if n == 65536:
            results.parse_result(wire(res))
        else:
            with pytest.raises(ValueError):
                results.parse_result(wire(res))
    selection = b"abc"
    digest = sha256(selection).hexdigest()
    ans = result(
        "get_evidence",
        locator="bytes:1:4",
        observed_hash=digest,
        content_base64="YWJj",
        byte_length=3,
    )
    value = results.parse_result(wire(ans))
    results.check_pair(
        draft.parse_request(
            wire(request("get_evidence", mode="content", locator="bytes:1:4"))
        ),
        value,
    )
    with pytest.raises(ValueError):
        results.check_pair(draft.parse_request(wire(request("get_evidence"))), value)
    ans["result"]["content_base64"] = "YWJk"
    with pytest.raises(ValueError):
        results.parse_result(wire(ans))


def test_failure_and_terminal() -> None:
    for code in (
        "TEMPORARY_FAILURE",
        "UNAVAILABLE",
        "INVALID_REQUEST",
        "UNSUPPORTED_VERSION",
        "UNAUTHENTICATED",
        "IDEMPOTENCY_CONFLICT",
        "INTERNAL_ERROR",
        "RESPONSE_TOO_LARGE",
        "CONTEXT_BUDGET_EXCEEDED",
    ):
        retry = code == "TEMPORARY_FAILURE"
        good = {"version": "1.2", "code": code, "retryable": retry}
        results.parse_result(wire(good))
        for bad in (
            {**good, "retryable": not retry},
            {**good, "retryable": int(retry)},
            {**good, "message": "private"},
        ):
            with pytest.raises(ValueError):
                results.parse_result(wire(bad))
    expired = result(
        "accept_handoff",
        outcome="expired",
        before_revision=None,
        after_revision=None,
        result_ref=None,
    )
    results.parse_result(wire(expired))
    for bad in (
        result("accept_handoff", outcome="expired"),
        result("claim_task", command="renew_task"),
        result("offer_handoff", result_ref=None),
        result("get_own_lease", lease_until="2026-01-01T00:00:00+01:00"),
        result("get_handoff", status="accepted"),
        result("get_own_lease", lease_active=1),
    ):
        with pytest.raises(ValueError):
            results.parse_result(wire(bad))
    with pytest.raises(ValueError):
        results.parse_result(wire(expired).ljust(1048577))


def test_hash_contract() -> None:
    def fingerprint(req: Obj) -> str:
        parsed = draft.parse_request(wire(req))
        assert isinstance(parsed, draft.Mutation)
        return draft.request_hash(parsed)

    assert set(draft.COMMANDS.values()).isdisjoint(Operation)
    assert draft.COMMANDS == POLICY["commands"]
    for op in draft.COMMANDS:
        raw = request(op)
        assert fingerprint(raw) == fingerprint(
            dict(
                reversed(
                    list(request(op, task_id=T.upper(), request_key="another").items())
                )
            )
        )
        assert fingerprint(raw) != fingerprint(request(op, expected_revision=33))
    assert fingerprint(request("claim_task")) != fingerprint(
        request("claim_task", lease_seconds=10)
    )
    assert fingerprint(request("offer_handoff")) != fingerprint(
        request("offer_handoff", target_profile_id=W)
    )

    def note(**fields: object) -> str:
        return fingerprint(
            request("create_checkpoint", notes={"summary": "x", **fields})
        )

    assert note() == note(
        completed=[], remaining=[], decisions=[], artifacts=[], tests=[]
    )
    assert note(artifacts=[W, T]) != note(artifacts=[T, W])


@pytest.mark.parametrize("operation", sorted(draft.MATRIX))
def test_static_scope_matrix(operation: str) -> None:
    # Synthetic exact grant and effective READ paths only. No principal lookup.
    assert POLICY["matrix"] == json.loads(wire(draft.MATRIX))
    allowed = draft.MATRIX[operation]
    scope = (W, P, T)
    ancestors = {scope[:n] for n in (1, 2, 3)}

    def eligible(
        permission: str, grant: tuple[str, ...], reads: set[tuple[str, ...]]
    ) -> bool:
        return ancestors <= reads and (
            operation == "get_evidence" or (grant == scope and permission in allowed)
        )

    for action in ("read", "propose", "write", *get_args(draft.Permission)):
        expected = action in allowed or operation == "get_evidence"
        assert eligible(action, scope, ancestors) == expected
        for parent in ancestors:
            assert not eligible(action, scope, ancestors - {parent})
        if operation != "get_evidence":
            for wrong in ((W,), (W, P), (V, P, T), (W, V, T), (W, P, V)):
                assert not eligible(action, wrong, ancestors)
    assert bool(allowed) == (operation != "get_evidence")


def test_roles_and_recovery_boundary() -> None:
    assert len(set(get_args(draft.Permission))) == 6
    assert POLICY["roles"]["end_handoff"] == {
        "expired": ["source", "target"],
        "rejected": ["target"],
        "revoked": ["source"],
    }
    assert (
        POLICY["roles"]["list_handoffs"]
        == POLICY["roles"]["accept_handoff"]
        == ["target"]
    )
    assert POLICY["owner"]["claim_task"] == "ready"
    assert POLICY["owner"]["renew_task"] == "active"
    assert POLICY["owner"]["reacquire_task"] == "expired"
    for op in (
        *POLICY["user_only"],
        "task.repair",
        "task.recover",
        "task.change",
        "handoff.accept",
    ):
        with pytest.raises(public.ContractError):
            draft.parse_request(wire(request("claim_task", operation=op)))
        with pytest.raises(public.ContractError):
            draft.parse_request(
                wire(request("get_receipt", project_id=P, task_id=T, command=op))
            )
    caps = results.parse_result(
        wire(
            result(
                "get_capabilities",
                actions=["read", "task_claim"],
                server_operations=["claim_task"],
                grant_eligible=["claim_task"],
            )
        )
    )
    with pytest.raises(ValueError):
        results.check_pair(draft.parse_request(wire(request("get_capabilities"))), caps)
    results.check_pair(
        draft.parse_request(wire(request("get_capabilities", project_id=P, task_id=T))),
        caps,
    )


def test_receipt_identity() -> None:
    lookup = request("get_receipt", project_id=P, task_id=T, command="claim_task")
    receipt = results.parse_result(
        wire(result("claim_task") | {"operation": "get_receipt"})
    )
    results.check_pair(draft.parse_request(wire(lookup)), receipt)
    for other in (
        request("get_receipt"),
        {**lookup, "command": "renew_task"},
        {**lookup, "request_key": "other"},
        {**lookup, "task_id": V},
    ):
        with pytest.raises(ValueError):
            results.check_pair(draft.parse_request(wire(other)), receipt)
    assert POLICY["replay"] == {
        "lost_response": "lookup_same_identity",
        "unauthorized": "UNAVAILABLE",
        "missing": "UNAVAILABLE",
        "same_hash": "same_receipt",
        "changed_hash": "IDEMPOTENCY_CONFLICT",
        "terminal_new_key": "UNAVAILABLE",
        "expired_accept": "expired_without_transfer",
    }


def test_existing_work_codec() -> None:
    from zaevis.domain.work import (
        AcceptanceCriterion,
        CheckpointNotes,
        DecisionRef,
        Result,
        TaskDetails,
        TestOutcome,
    )
    from zaevis.infrastructure.work_codec import (
        dump_details,
        dump_notes,
        load_details,
        load_notes,
    )

    point = draft.parse_request(wire(request("create_checkpoint")))
    update = draft.parse_request(wire(request("update_task")))
    proposal = draft.parse_request(wire(request("propose_knowledge")))
    assert (
        isinstance(point, draft.Checkpoint)
        and isinstance(update, draft.Update)
        and isinstance(proposal, draft.Proposal)
    )
    notes = point.notes
    stored = CheckpointNotes(
        notes.summary,
        notes.completed,
        notes.remaining,
        tuple(DecisionRef(d.asset_id, d.revision) for d in notes.decisions),
        notes.artifacts,
        tuple(TestOutcome(t.name, Result(t.result)) for t in notes.tests),
    )
    assert load_notes(dump_notes(stored)) == stored
    row = update.criterion_results[0]
    observed = proposal.source.reference()
    assert (
        observed.locator == "whole"
        and observed.artifact_version_id == notes.artifacts[0]
    )
    assert row.evidence_artifact_version_ids == notes.artifacts
    task = TaskDetails(
        "synthetic",
        criteria=(
            AcceptanceCriterion(
                row.criterion_id,
                "review",
                Result(row.result),
                row.evidence_artifact_version_ids,
            ),
        ),
    )
    assert load_details(dump_details(task)) == task


def test_grant_does_not_change_receipt_namespace() -> None:
    from uuid import UUID

    from zaevis.domain.core import Scope

    # Synthetic identity tuple matches ADR-0007. No lookup or persistence.
    def identity(actor: str, req: Obj) -> tuple[UUID, Scope, str, str]:
        write = draft.parse_request(wire(req))
        assert isinstance(write, draft.Mutation)
        return (
            UUID(actor),
            Scope(write.workspace_id, write.project_id, write.task_id),
            draft.COMMANDS[write.operation],
            write.request_key,
        )

    base = identity(W, request("claim_task"))
    assert base == identity(W, request("claim_task", lease_seconds=1))
    assert base != identity(P, request("claim_task"))
    assert base != identity(W, request("renew_task"))
    for name in ("request_key", "task_id", "workspace_id", "project_id"):
        assert base != identity(W, request("claim_task", **{name: V}))


def test_boundaries_and_user_only_policy() -> None:
    for op in ("claim_task", "renew_task", "reacquire_task", "accept_handoff"):
        for bad in (0, False, 1.0, 86401):
            with pytest.raises(public.ContractError):
                draft.parse_request(wire(request(op, lease_seconds=bad)))
    for op in draft.COMMANDS:
        for name in ("expected_revision", "request_key"):
            body = request(op)
            del body[name]
            with pytest.raises(public.ContractError):
                draft.parse_request(wire(body))
    draft.parse_request(
        wire(request("update_task", blockers=["검토 필요"], status="blocked"))
    )
    with pytest.raises(public.ContractError):
        draft.parse_request(
            wire(
                request(
                    "create_checkpoint",
                    notes={
                        "summary": "report",
                        "decisions": [{"asset_id": V, "revision": x} for x in (1, 2)],
                    },
                )
            )
        )
    with pytest.raises(ValueError):
        results.check_pair(
            draft.parse_request(wire(request("get_handoff", offer_id=W))),
            results.parse_result(wire(result("get_handoff"))),
        )


@pytest.mark.parametrize("case", fixture("rejections"))
def test_review_counterexamples(case: Obj) -> None:
    op = case["operation"]
    answer = result(op, **case.get("patch", {}))
    if "remove" in case:
        del answer["result"][case["remove"]]
    if case["reject"] == "schema":
        with pytest.raises(ValueError):
            results.parse_result(wire(answer))
        assert not RES.is_valid(answer)
    else:
        assert RES.is_valid(answer)
        parsed = results.parse_result(wire(answer))
        with pytest.raises(ValueError):
            results.check_pair(draft.parse_request(wire(request(op))), parsed)


@pytest.mark.parametrize("op", sorted(draft.COMMANDS))
def test_revision_policy_direct_and_lookup(op: str) -> None:
    original = result(op)
    receipt = original["result"]
    before = receipt["before_revision"]
    after = receipt["after_revision"]
    for operation in (op, "get_receipt"):
        answer = {**original, "operation": operation}
        assert RES.is_valid(answer)
        results.parse_result(wire(answer))
        for field, number in (("before_revision", before), ("after_revision", after)):
            bad = {
                **answer,
                "result": {**receipt, field: None if number is not None else 3},
            }
            assert not RES.is_valid(bad)
            with pytest.raises(ValueError):
                results.parse_result(wire(bad))
        if before is not None:
            with pytest.raises(ValueError):
                results.parse_result(
                    wire(
                        {**answer, "result": {**receipt, "after_revision": before + 2}}
                    )
                )
    if after is not None:
        with pytest.raises(ValueError):
            results.check_pair(
                draft.parse_request(wire(request(op, expected_revision=99))),
                results.parse_result(wire(original)),
            )


def test_expired_accept_is_not_a_transition() -> None:
    expired = result(
        "accept_handoff",
        outcome="expired",
        result_ref=None,
        before_revision=None,
        after_revision=None,
    )
    assert RES.is_valid(expired)
    results.check_pair(
        draft.parse_request(wire(request("accept_handoff"))),
        results.parse_result(wire(expired)),
    )
    for field in ("before_revision", "after_revision"):
        bad = {**expired, "result": {**expired["result"], field: 3}}
        assert not RES.is_valid(bad)
        with pytest.raises(ValueError):
            results.parse_result(wire(bad))


@pytest.mark.parametrize("action", get_args(draft.Permission))
def test_task_actions_need_exact_scope_and_read(action: str) -> None:
    def caps(actions: list[str]) -> Obj:
        return result("get_capabilities", actions=actions, grant_eligible=[])

    answer = caps(["read", action])
    assert RES.is_valid(answer)
    parsed = results.parse_result(wire(answer))
    for scope in (
        request("get_capabilities"),
        request("get_capabilities", project_id=P),
    ):
        with pytest.raises(ValueError):
            results.check_pair(draft.parse_request(wire(scope)), parsed)
    exact = draft.parse_request(
        wire(request("get_capabilities", project_id=P, task_id=T))
    )
    results.check_pair(exact, parsed)
    assert not RES.is_valid(caps([action]))
    with pytest.raises(ValueError):
        results.parse_result(wire(caps([action])))


@pytest.mark.parametrize("op", sorted(draft.MATRIX))
def test_eligibility_is_not_server_support(op: str) -> None:
    def caps(actions: list[str], eligible: bool) -> Obj:
        return result(
            "get_capabilities",
            actions=actions,
            server_operations=[op],
            grant_eligible=[op] if eligible else [],
        )

    workspace = draft.parse_request(wire(request("get_capabilities")))
    exact = draft.parse_request(
        wire(request("get_capabilities", project_id=P, task_id=T))
    )
    results.check_pair(workspace, results.parse_result(wire(caps(["read"], False))))
    valid = caps(["read", *draft.MATRIX[op][:1]], True)
    assert RES.is_valid(valid)
    results.check_pair(exact, results.parse_result(wire(valid)))
    with pytest.raises(ValueError):
        results.check_pair(workspace, results.parse_result(wire(valid)))
    wrong = caps(["read", "propose"] if draft.MATRIX[op] else ["propose"], True)
    assert not RES.is_valid(wrong)
    with pytest.raises(ValueError):
        results.parse_result(wire(wrong))


def test_unavailable_handoff_and_detail_binding() -> None:
    req = draft.parse_request(wire(request("get_handoff")))
    denied = {"version": "1.2", "code": "UNAVAILABLE", "retryable": False}
    results.check_pair(req, results.parse_result(wire(denied)))
    with pytest.raises(ValueError):
        results.parse_result(wire({**denied, "checkpoint_id": T}))
    detail = result("get_handoff")["result"]["checkpoint"]
    for change in ({"task_revision": 99}, {"checkpoint_id": W}):
        with pytest.raises(ValueError):
            results.parse_result(
                wire(result("get_handoff", checkpoint={**detail, **change}))
            )
    metadata = result("get_handoff", availability="closed")
    del metadata["result"]["checkpoint"]
    assert not RES.is_valid(metadata)
    with pytest.raises(ValueError):
        results.parse_result(wire(metadata))
