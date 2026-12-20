"""Internal context values. No transport registration or repository access."""

from datetime import datetime, timedelta
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from zaevis.domain.core import Scope
from zaevis.domain.evidence import SourceRef
from zaevis.domain.knowledge import EpistemicState
from zaevis.domain.work import AcceptanceCriterion, ProjectStatus, Result, TaskStatus

Revision = Annotated[int, Field(ge=1, le=2**53 - 1)]
ByteLimit = Annotated[int, Field(ge=1, le=65536)]
Text = Annotated[str, Field(pattern=r"\S")]


class _Value(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", frozen=True, revalidate_instances="always"
    )


class ContextRequest(_Value):
    workspace_id: UUID
    project_id: UUID | None = None
    task_id: UUID | None = None
    expected_task_revision: Revision | None = None
    checkpoint_id: UUID | None = None
    query: Text | None = None
    budget_bytes: ByteLimit = 8192

    @property
    def scope(self) -> Scope:
        return Scope(self.workspace_id, self.project_id, self.task_id)

    @model_validator(mode="after")
    def check_target(self) -> Self:
        if self.scope.task_id is None and (
            self.expected_task_revision is not None or self.checkpoint_id is not None
        ):
            raise ValueError("task required")
        if self.query is not None and (
            not self.query.strip() or len(self.query.encode()) > 1024
        ):
            raise ValueError("invalid query")
        return self


class Reference(_Value):
    asset_id: UUID
    revision: Revision


class _Asset(_Value):
    ref: Reference
    scope: Scope
    epistemic_state: EpistemicState
    sources: Annotated[tuple[SourceRef, ...], Field(min_length=1)]


class Rule(_Asset):
    type_id: Literal["procedural.instruction"] = "procedural.instruction"
    instruction: Text
    applicability: Text
    priority: int


class Decision(_Asset):
    type_id: Literal["project.decision"] = "project.decision"
    topic: Text
    decision: Text
    rationale: str
    decision_status: Text


class Criterion(_Value):
    id: Text
    description: Text
    result: Result
    evidence: tuple[UUID, ...]

    @model_validator(mode="after")
    def check_result(self) -> Self:
        AcceptanceCriterion(self.id, self.description, self.result, self.evidence)
        return self


class Project(_Value):
    objective: Text
    status: ProjectStatus


class Task(_Value):
    objective: Text
    status: TaskStatus
    next_action: str
    blockers: tuple[str, ...]
    criteria: tuple[Criterion, ...]

    @model_validator(mode="after")
    def check_criteria(self) -> Self:
        if len({c.id for c in self.criteria}) != len(self.criteria):
            raise ValueError("duplicate criterion")
        return self


class State(_Value):
    project: Project | None
    task: Task | None


class Evidence(_Asset):
    type_id: Literal["semantic.fact", "episodic.experience", "reference.document"]
    text: Text
    untrusted: Literal[True] = True


class History(_Value):
    checkpoint_id: UUID
    task_id: UUID
    task_revision: Revision
    summary: Text
    untrusted: Literal[True] = True


class Budget(_Value):
    method: Literal["utf8_bytes_v1"] = "utf8_bytes_v1"
    limit: ByteLimit
    used: Annotated[int, Field(ge=0)]

    @model_validator(mode="after")
    def check_limit(self) -> Self:
        if self.used > self.limit:
            raise ValueError("budget exceeded")
        return self


class ContextPackage(_Value):
    schema_version: Literal["1.0"] = "1.0"
    generated_at: datetime
    scope: Scope
    project_revision: Revision | None
    task_revision: Revision | None
    mandatory_rules: tuple[Rule, ...]
    state: State
    decisions: tuple[Decision, ...]
    asset_revision_refs: tuple[Reference, ...]
    optional_evidence: tuple[History | Evidence, ...]
    omitted: tuple[Literal["BUDGET"], ...]
    warnings: tuple[Literal["SEARCH_UNAVAILABLE"], ...]
    budget: Budget

    @model_validator(mode="after")
    def check_package(self) -> Self:
        if self.generated_at.utcoffset() != timedelta(0):
            raise ValueError("UTC required")
        for key, revision, state in (
            (self.scope.project_id, self.project_revision, self.state.project),
            (self.scope.task_id, self.task_revision, self.state.task),
        ):
            if (key is None) != (revision is None) or (key is None) != (state is None):
                raise ValueError("incomplete scope")
        if self.decisions and self.scope.project_id is None:
            raise ValueError("project required")
        assets: list[_Asset] = [*self.mandatory_rules, *self.decisions]
        for item in self.optional_evidence:
            if isinstance(item, History):
                if (
                    item.task_id != self.scope.task_id
                    or self.task_revision is None
                    or item.task_revision > self.task_revision
                ):
                    raise ValueError("invalid history")
            else:
                assets.append(item)
        if any(not a.scope.contains(self.scope) for a in assets):
            raise ValueError("unrelated asset")
        if any(
            r.epistemic_state == EpistemicState.DISPUTED for r in self.mandatory_rules
        ):
            raise ValueError("disputed rule")
        refs = {(a.ref.asset_id, a.ref.revision) for a in assets}
        if (
            len(refs) != len(assets)
            or len(refs) != len(self.asset_revision_refs)
            or refs != {(r.asset_id, r.revision) for r in self.asset_revision_refs}
        ):
            raise ValueError("inconsistent references")
        return self


class ContextFailure(_Value):
    code: Literal[
        "INVALID_REQUEST",
        "UNAUTHENTICATED",
        "UNAVAILABLE",
        "TEMPORARY_FAILURE",
        "CONTEXT_BUDGET_EXCEEDED",
        "RESPONSE_TOO_LARGE",
    ]

    @property
    def retryable(self) -> bool:
        return self.code == "TEMPORARY_FAILURE"
