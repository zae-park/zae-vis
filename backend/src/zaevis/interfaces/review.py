"""Same-origin manual review adapters. All mutations go through existing commands."""

from collections.abc import Callable
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from pydantic import Field

from zaevis.adapters.manual_extraction import FACT_SCHEMA
from zaevis.application.evolution import EvolutionCommands, workspace_only
from zaevis.application.lifecycle import Submission
from zaevis.domain.command import canonical_hash
from zaevis.domain.concept import ConceptRef
from zaevis.domain.core import Action, Actor, ActorKind, Scope
from zaevis.domain.evidence import SourceRef
from zaevis.domain.evolution import (
    ChangeKind,
    Choice,
    EvolutionProposal,
    ProposalStatus,
)
from zaevis.domain.registry import Registry
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.evolution_reader import EvolutionReader
from zaevis.infrastructure.lifecycle_reader import local_lifecycle
from zaevis.infrastructure.llm_preview import (
    ModelPreview,
    OfflineFixture,
    preview_model,
)
from zaevis.infrastructure.review_index import (
    Row,
    allowed,
    evidence,
    evolution_detail,
    index,
)
from zaevis.interfaces.http_errors import ApiFailure, unavailable
from zaevis.interfaces.http_models import Body, ReceiptResponse
from zaevis.ports.extraction import ExtractionRequest, ExtractionSourceError
from zaevis.ports.validation import Relation

Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]
Limit = Annotated[int, Query(ge=1, le=50)]


class Preview(Body):
    id: UUID
    source: SourceRef


class Submit(Preview):
    digest: str
    selection: Submission


class Archive(Body):
    proposal_id: UUID
    asset_id: UUID
    revision: int
    reason: str


class Add(Body):
    id: UUID
    revision: int
    definition: ConceptRef
    reason: str = Field(min_length=1, max_length=2000)
    source: SourceRef


class Decision(Body):
    choice: Literal["keep", "defer"]
    digest: str
    explanation: str | None = None


class Plan(Body):
    id: UUID


class Digest(Body):
    digest: str


def manual(actor: Actor) -> Actor:
    if actor.kind != ActorKind.USER:
        raise PermissionError
    return actor


def register(
    router: APIRouter,
    executor: SQLiteCommandExecutor,
    registry: Registry,
    principal: Callable[..., Actor],
    offline_fixture: OfflineFixture | None,
) -> None:
    life = local_lifecycle(executor, registry)
    write = EvolutionCommands(executor)
    read = EvolutionReader(executor)
    root = executor.database_path.parent

    def workspace(workspace_id: UUID, project_id: UUID | None = None) -> Scope:
        scope = Scope(workspace_id, project_id)
        workspace_only(scope)
        return scope

    def page(actor: Actor, scope: Scope, kind: str, after: str, limit: int) -> Row:
        prefix = canonical_hash((actor.id, scope, kind)) + ":"
        if after and not after.startswith(prefix):
            raise ValueError("invalid cursor")
        cursor = after.removeprefix(prefix)
        if kind == "pending":
            can = executor.read(actor, scope, lambda s: allowed(s, scope, Action.PROPOSE))
            pending = life.reader.pending(actor, scope, after=UUID(cursor) if cursor else None, limit=limit)
            result: Row = {"items": pending.items, "next": pending.next, "can_submit": can}
        else:
            result = executor.read_index(
                actor, scope, lambda s, db: index(s, db, scope, kind, cursor, limit, root)
            )
        if result["next"]:
            result["next"] = prefix + str(result["next"])
        return result

    @router.get("/review/sources")
    def sources(
        workspace_id: UUID,
        actor: Annotated[Actor, Depends(principal)],
        project_id: UUID | None = None,
        after: str = "",
        limit: Limit = 20,
    ) -> Row:
        return page(actor, Scope(workspace_id, project_id), "sources", after, limit)

    @router.get("/review/proposals")
    def pending(
        workspace_id: UUID,
        actor: Annotated[Actor, Depends(principal)],
        project_id: UUID | None = None,
        after: str = "",
        limit: Limit = 20,
    ) -> Row:
        return page(actor, Scope(workspace_id, project_id), "pending", after, limit)

    @router.get("/review/proposals/{id_}")
    def detail(
        workspace_id: UUID, id_: UUID, actor: Annotated[Actor, Depends(principal)], project_id: UUID | None = None
    ) -> Row:
        scope = Scope(workspace_id, project_id)
        view = life.reader.proposal(actor, scope, id_)
        if view is None:
            raise unavailable()
        proposal = view.record.proposal
        prior = (
            life.reader.revision(actor, scope, proposal.target_id, proposal.expected_revision)
            if proposal.target_id and proposal.expected_revision
            else None
        )
        refs = proposal.candidate.sources if proposal.candidate else ()
        return {
            "view": view,
            "prior": prior,
            "actions": view.actions if actor.kind == ActorKind.USER else (),
            "evidence": executor.read(
                actor, scope, lambda s: [evidence(s, scope, ref, root) for ref in refs[:16]]
            ),
        }

    @router.post("/review/preview")
    def preview(
        workspace_id: UUID,
        body: Preview,
        actor: Annotated[Actor, Depends(principal)],
        project_id: UUID | None = None,
    ) -> Row:
        scope = Scope(workspace_id, project_id)
        draft = life.preview(actor, ExtractionRequest(body.id, scope, body.source, (FACT_SCHEMA,)))
        return {
            "draft": draft,
            "digest": canonical_hash(draft),
            "offline_preview": bool(
                offline_fixture
                and offline_fixture.scope == scope
                and offline_fixture.source == body.source
                and actor.kind == ActorKind.USER
            ),
        }

    @router.post("/review/llm-preview")
    def llm_preview(
        workspace_id: UUID,
        body: Preview,
        actor: Annotated[Actor, Depends(principal)],
        project_id: UUID | None = None,
    ) -> ModelPreview:
        if (
            not offline_fixture
            or offline_fixture.scope != Scope(workspace_id, project_id)
            or offline_fixture.source != body.source
        ):
            raise unavailable()
        return preview_model(executor, registry, manual(actor), body.id, offline_fixture)

    @router.post("/review/submit")
    def submit(
        workspace_id: UUID,
        body: Submit,
        actor: Annotated[Actor, Depends(principal)],
        key: Key,
        project_id: UUID | None = None,
    ) -> ReceiptResponse:
        scope = Scope(workspace_id, project_id)
        draft = life.preview(manual(actor), ExtractionRequest(body.id, scope, body.source, (FACT_SCHEMA,)))
        if canonical_hash(draft) != body.digest or any(
            match.relation in (Relation.CONFLICTING_VALUE, Relation.UNCERTAIN)
            for item in draft.report.candidates
            for match in item.batch
        ):
            raise ApiFailure(409, "REVIEW_REQUIRED")
        return ReceiptResponse.from_domain(life.submit(actor, key, draft, body.selection))

    @router.post("/review/archive")
    def archive(
        workspace_id: UUID,
        body: Archive,
        actor: Annotated[Actor, Depends(principal)],
        key: Key,
        project_id: UUID | None = None,
    ) -> ReceiptResponse:
        scope = Scope(workspace_id, project_id)
        if not life.reader.revision(manual(actor), scope, body.asset_id, body.revision):
            raise unavailable()
        return ReceiptResponse.from_domain(
            life.archive(actor, key, scope, body.proposal_id, body.asset_id, body.revision, body.reason)
        )

    @router.get("/evolution/definitions")
    def definitions(
        scope: Annotated[Scope, Depends(workspace)],
        actor: Annotated[Actor, Depends(principal)],
        after: str = "",
        limit: Limit = 20,
    ) -> Row:
        return page(actor, scope, "definitions", after, limit)

    @router.get("/evolution/proposals")
    def proposals(
        scope: Annotated[Scope, Depends(workspace)],
        actor: Annotated[Actor, Depends(principal)],
        after: str = "",
        limit: Limit = 20,
    ) -> Row:
        return page(actor, scope, "evolution", after, limit)

    @router.get("/evolution/proposals/{id_}")
    def proposal(
        scope: Annotated[Scope, Depends(workspace)], id_: UUID, actor: Annotated[Actor, Depends(principal)]
    ) -> Row:
        try:
            result = executor.read_index(actor, scope, lambda s, db: evolution_detail(s, db, scope, id_, root))
        except (PermissionError, ExtractionSourceError):
            raise unavailable() from None
        if result is None:
            raise unavailable()
        return result

    @router.post("/evolution/proposals")
    def add(
        scope: Annotated[Scope, Depends(workspace)],
        body: Add,
        actor: Annotated[Actor, Depends(principal)],
        key: Key,
    ) -> ReceiptResponse:
        draft = EvolutionProposal(
            body.id,
            scope,
            ChangeKind.ADD,
            body.revision,
            body.reason,
            (body.source.locator,),
            ProposalStatus.DRAFT,
            new_definitions=(body.definition,),
        )
        return ReceiptResponse.from_domain(write.submit(manual(actor), key, draft, (body.source,)))

    @router.post("/evolution/proposals/{id_}/review")
    def decide(
        scope: Annotated[Scope, Depends(workspace)],
        id_: UUID,
        body: Decision,
        actor: Annotated[Actor, Depends(principal)],
        key: Key,
    ) -> ReceiptResponse:
        return ReceiptResponse.from_domain(
            write.review(
                manual(actor), key, scope, id_, Choice(body.choice), body.digest, explanation=body.explanation
            )
        )

    @router.post("/evolution/proposals/{id_}/preview")
    def impact(
        scope: Annotated[Scope, Depends(workspace)],
        id_: UUID,
        body: Plan,
        actor: Annotated[Actor, Depends(principal)],
    ) -> Row:
        return {"plan": read.preview_activation(actor, scope, id_, body.id)}

    @router.post("/evolution/proposals/{id_}/prepare")
    def prepare(
        scope: Annotated[Scope, Depends(workspace)],
        id_: UUID,
        body: Plan,
        actor: Annotated[Actor, Depends(principal)],
        key: Key,
    ) -> ReceiptResponse:
        return ReceiptResponse.from_domain(write.prepare_activation(manual(actor), key, scope, id_, body.id))

    @router.get("/evolution/plans/{id_}")
    def workflow(
        scope: Annotated[Scope, Depends(workspace)], id_: UUID, actor: Annotated[Actor, Depends(principal)]
    ) -> Row:
        try:
            item = read.activation_workflow(actor, scope, id_)
        except (PermissionError, ExtractionSourceError):
            raise unavailable() from None
        if not item:
            raise unavailable()
        return {"workflow": item}

    @router.post("/evolution/plans/{id_}/approve")
    def approve(
        scope: Annotated[Scope, Depends(workspace)],
        id_: UUID,
        body: Digest,
        actor: Annotated[Actor, Depends(principal)],
        key: Key,
    ) -> ReceiptResponse:
        return ReceiptResponse.from_domain(write.approve_activation(manual(actor), key, scope, id_, body.digest))

    @router.post("/evolution/plans/{id_}/apply")
    def apply(
        scope: Annotated[Scope, Depends(workspace)],
        id_: UUID,
        body: Digest,
        actor: Annotated[Actor, Depends(principal)],
        key: Key,
    ) -> ReceiptResponse:
        return ReceiptResponse.from_domain(write.apply_activation(manual(actor), key, scope, id_, body.digest))
