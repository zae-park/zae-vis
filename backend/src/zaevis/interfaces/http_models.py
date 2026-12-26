"""Versioned HTTP request models; identity travels outside request bodies."""

import json
from datetime import datetime, timedelta
from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, JsonValue, StrictBool

from zaevis.domain.command import Operation, Outcome, Receipt
from zaevis.domain.core import Scope
from zaevis.domain.evidence import SourceDisposition, SourceRef, SourceTarget
from zaevis.domain.knowledge import (
    Candidate,
    EpistemicState,
    EvidenceChange,
    Proposal,
    ProposalOperation,
    ReviewChoice,
    TypedContent,
    ValidityPeriod,
)
from zaevis.domain.work import (
    AcceptanceCriterion,
    CheckpointNotes,
    DecisionRef,
    HandoffStatus,
    Result,
    TaskDetails,
    TaskStatus,
    TestOutcome,
)
from zaevis.ports.work import TaskChange

type PositiveInt = Annotated[int, Field(gt=0, strict=True)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EventBody(Body):
    source_instance: str
    external_id: str
    event_kind: str
    occurred_at: AwareDatetime
    payload_ref: str
    payload_hash: str
    redaction: str | None = None


class SourceBody(Body):
    locator: str
    observed_hash: str
    event_id: UUID | None = None
    artifact_version_id: UUID | None = None

    def value(self) -> SourceRef:
        return SourceRef(self.locator, self.observed_hash, self.event_id, self.artifact_version_id)


class SourceTargetBody(Body):
    event_id: UUID | None = None
    artifact_version_id: UUID | None = None

    def value(self) -> SourceTarget:
        return SourceTarget(self.event_id, self.artifact_version_id)


class SourceDispositionBody(Body):
    target: SourceTargetBody
    replacement: SourceTargetBody | None = None

    def value(self) -> SourceDisposition:
        return SourceDisposition(self.target.value(), self.replacement.value() if self.replacement else None)


class CandidateBody(Body):
    type_id: str
    schema_version: PositiveInt
    payload: dict[str, JsonValue]
    sources: tuple[SourceBody, ...]
    epistemic_state: EpistemicState = EpistemicState.ASSERTED
    valid_from: AwareDatetime | None = None
    valid_until: AwareDatetime | None = None
    source_reliability: str | None = None
    extraction_confidence: float | None = None

    def value(self) -> Candidate:
        return Candidate(
            TypedContent(self.type_id, self.schema_version, json.dumps(self.payload)),
            tuple(source.value() for source in self.sources),
            self.epistemic_state, ValidityPeriod(self.valid_from, self.valid_until),
            self.source_reliability, self.extraction_confidence,
        )


class ProposalBody(Body):
    id: UUID
    operation: ProposalOperation
    candidate: CandidateBody | None = None
    target_id: UUID | None = None
    expected_revision: PositiveInt | None = None
    reason: str | None = None
    evidence_change: EvidenceChange = EvidenceChange.PRESERVE

    def value(self, scope: Scope) -> Proposal:
        return Proposal(self.id, scope, self.operation, self.candidate.value() if self.candidate else None,
                        self.target_id, self.expected_revision, self.reason, self.evidence_change)


class ReviewBody(Body):
    choice: ReviewChoice
    evidence_support_confirmed: StrictBool = False
    explanation: str | None = None


class CriterionBody(Body):
    id: str
    description: str
    result: Result = Result.NOT_RUN
    evidence: tuple[UUID, ...] = ()


class DetailsBody(Body):
    objective: str
    next_action: str = ""
    blockers: tuple[str, ...] = ()
    criteria: tuple[CriterionBody, ...] = ()

    def value(self) -> TaskDetails:
        return TaskDetails(self.objective, self.next_action, self.blockers, tuple(
            AcceptanceCriterion(item.id, item.description, item.result, item.evidence)
            for item in self.criteria
        ))


class CreateTaskBody(Body):
    task_id: UUID
    details: DetailsBody


class TaskChangeBody(Body):
    expected_revision: PositiveInt
    fence: int = Field(ge=0, strict=True)
    status: TaskStatus
    details: DetailsBody
    lease_seconds: int | None = Field(default=None, ge=1, le=86400, strict=True)

    def value(self) -> TaskChange:
        return TaskChange(self.expected_revision, self.fence, self.status, self.details.value(),
                          timedelta(seconds=self.lease_seconds) if self.lease_seconds else None)


class DecisionBody(Body):
    asset_id: UUID
    revision: PositiveInt


class TestBody(Body):
    name: str
    result: Result


class CheckpointBody(Body):
    task_revision: PositiveInt
    fence: PositiveInt
    summary: str
    completed: tuple[str, ...] = ()
    remaining: tuple[str, ...] = ()
    decisions: tuple[DecisionBody, ...] = ()
    artifacts: tuple[UUID, ...] = ()
    tests: tuple[TestBody, ...] = ()

    def value(self) -> CheckpointNotes:
        return CheckpointNotes(
            self.summary, self.completed, self.remaining,
            tuple(DecisionRef(item.asset_id, item.revision) for item in self.decisions),
            self.artifacts, tuple(TestOutcome(item.name, item.result) for item in self.tests),
        )


class OfferBody(Body):
    checkpoint_id: UUID
    expected_revision: PositiveInt
    fence: PositiveInt
    target_id: UUID
    expires_at: AwareDatetime


class AcceptBody(Body):
    lease_seconds: int = Field(ge=1, le=86400, strict=True)


class CloseBody(Body):
    outcome: HandoffStatus



class ReceiptResponse(Body):
    id: UUID
    scope: Scope
    operation: Operation
    status: str
    outcome: Outcome
    target_id: UUID
    before_revision: int | None
    after_revision: int | None
    result_ref: UUID | None
    processed_at: datetime


    @classmethod
    def from_domain(cls, record: Receipt) -> "ReceiptResponse":
        if not isinstance(record.envelope.operation, Operation):
            raise PermissionError
        result = record.result
        return cls(
            id=record.id, scope=record.envelope.scope, operation=record.envelope.operation,
            status=record.status, outcome=result.outcome, target_id=result.target_id,
            before_revision=result.before_revision, after_revision=result.after_revision,
            result_ref=result.result_ref, processed_at=record.processed_at,
        )


class ErrorDetail(Body):
    code: str
    retryable: bool


class ErrorResponse(Body):
    error: ErrorDetail
