"""Encoding of immutable work details and checkpoint notes."""

import json
from typing import TypedDict, cast
from uuid import UUID

from zaevis.domain.work import (
    AcceptanceCriterion,
    CheckpointNotes,
    DecisionRef,
    Result,
    TaskDetails,
    TestOutcome,
)


class _Criterion(TypedDict):
    id: str
    description: str
    result: str
    evidence: list[str]


class _Details(TypedDict):
    objective: str
    next_action: str
    blockers: list[str]
    criteria: list[_Criterion]


class _Notes(TypedDict):
    summary: str
    completed: list[str]
    remaining: list[str]
    decisions: list[tuple[str, int]]
    artifacts: list[str]
    tests: list[tuple[str, str]]


def encode_decisions(decisions: tuple[DecisionRef, ...]) -> list[tuple[str, int]]:
    return [(str(ref.asset_id), ref.revision) for ref in decisions]


def decode_decisions(decisions: list[tuple[str, int]]) -> tuple[DecisionRef, ...]:
    return tuple(DecisionRef(UUID(id_), revision) for id_, revision in decisions)


def dump_details(details: TaskDetails) -> str:
    return json.dumps({
        "objective": details.objective, "next_action": details.next_action,
        "blockers": details.blockers,
        "criteria": [
            {"id": criterion.id, "description": criterion.description,
             "result": criterion.result, "evidence": [str(id_) for id_ in criterion.evidence]}
            for criterion in details.criteria
        ],
    })


def load_details(value: str) -> TaskDetails:
    data = cast(_Details, json.loads(value))
    return TaskDetails(data["objective"], data["next_action"], tuple(data["blockers"]), tuple(
        AcceptanceCriterion(item["id"], item["description"], Result(item["result"]),
                            tuple(UUID(id_) for id_ in item["evidence"]))
        for item in data["criteria"]
    ))


def dump_notes(notes: CheckpointNotes) -> str:
    return json.dumps({
        "summary": notes.summary, "completed": notes.completed, "remaining": notes.remaining,
        "decisions": encode_decisions(notes.decisions),
        "artifacts": [str(id_) for id_ in notes.artifacts],
        "tests": [(test.name, test.result) for test in notes.tests],
    })


def load_notes(value: str) -> CheckpointNotes:
    data = cast(_Notes, json.loads(value))
    return CheckpointNotes(
        data["summary"], tuple(data["completed"]), tuple(data["remaining"]),
        decode_decisions(data["decisions"]), tuple(UUID(id_) for id_ in data["artifacts"]),
        tuple(TestOutcome(name, Result(result)) for name, result in data["tests"]),
    )
