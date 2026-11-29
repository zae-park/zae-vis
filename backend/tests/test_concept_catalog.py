from dataclasses import replace
from datetime import UTC, datetime

import pytest
from jsonschema import SchemaError

from zaevis.domain.catalog import LifecyclePolicy, ReferenceKind, ViewSource
from zaevis.domain.concept import (
    ConceptDefinition,
    ConceptRef,
    ConceptRelation,
    SchemaRef,
)
from zaevis.domain.core import Action, Actor, ActorKind, Grant, Scope, new_id
from zaevis.domain.evolution import (
    ChangeKind,
    Choice,
    EvolutionProposal,
    ProposalStatus,
    decide,
    submit,
)
from zaevis.domain.registry import BUILTIN_TYPES, Registry, TypeDefinition, View
from zaevis.infrastructure.schema import JsonSchemaValidator


def test_catalog_contract() -> None:
    registry = Registry(JsonSchemaValidator(), BUILTIN_TYPES, revision=2)
    assert registry.revision == 2
    assert all(registry.resolve_view(view).sources for view in View)
    assert registry.resolve_view(View.WORKING).sources == (ViewSource.TASK_STATE,)
    assert registry.resolve_policy("review_required").review_required
    with pytest.raises(ValueError, match="require review"):
        LifecyclePolicy("unsafe", review_required=False)
    for key, resolver in (
        ("view", registry.resolve_view),
        ("lifecycle policy", registry.resolve_policy),
        ("relationship", registry.resolve_relationship),
    ):
        with pytest.raises(ValueError, match=f"unknown {key}"):
            resolver("unknown")


def test_bad_schema_and_registry_references() -> None:
    definition = TypeDefinition("demo.fact", 1, "Fact", (View.SEMANTIC,), '{"type":"invalid"}')
    with pytest.raises(SchemaError):
        Registry(JsonSchemaValidator(), (definition,))
    definition = replace(definition, schema_json='{"type":"object"}')
    with pytest.raises(ValueError, match="unknown lifecycle policy"):
        Registry(JsonSchemaValidator(), (replace(definition, lifecycle_policy="missing"),))
    with pytest.raises(ValueError, match="unknown view"):
        Registry(JsonSchemaValidator(), (replace(definition, facets=("missing",)),))
    with pytest.raises(ValueError, match="custom activation"):
        Registry(JsonSchemaValidator(), (replace(definition, scope=Scope(new_id())),))


def test_concept_relations_validate_schema_scope_and_target() -> None:
    registry = Registry(JsonSchemaValidator(), BUILTIN_TYPES)
    scope = Scope(new_id())
    old = ConceptDefinition(ConceptRef(new_id(), 1), scope, "Old", (SchemaRef("semantic.fact", 1),))
    new = replace(
        old, ref=ConceptRef(new_id(), 1), definition="New", aliases=("Example",),
        relations=(ConceptRelation("supersedes", old.ref),),
    )
    new.validate(registry, (old,))
    with pytest.raises(ValueError, match="missing"):
        new.validate(registry, ())
    with pytest.raises(PermissionError):
        new.validate(registry, (replace(old, scope=Scope(new_id())),))
    with pytest.raises(ValueError, match="unknown type or schema version"):
        replace(new, schemas=(SchemaRef("semantic.fact", 2),)).validate(registry, (old,))
    with pytest.raises(ValueError, match="endpoint type"):
        registry.validate_relationship(
            "derived_from", ReferenceKind.CONCEPT, scope, ReferenceKind.CONCEPT, scope,
        )


def test_evolution_draft_revision_and_decision() -> None:
    registry = Registry(JsonSchemaValidator(), BUILTIN_TYPES)
    scope = Scope(new_id())
    now = datetime.now(UTC)
    agent = Actor(new_id(), scope.workspace_id, ActorKind.AGENT)
    user = Actor(new_id(), scope.workspace_id, ActorKind.USER)
    approval = (Grant(user.id, scope, Action.APPROVE_EVOLUTION),)
    old = ConceptRef(new_id(), 2)
    new = ConceptRef(new_id(), 1)
    draft = EvolutionProposal(
        new_id(), scope, ChangeKind.REDEFINE, registry.revision, "plan", ("evidence",),
        status=ProposalStatus.DRAFT, old_definitions=(old,), new_definitions=(new,),
    )
    propose = (Grant(agent.id, scope, Action.PROPOSE),)
    with pytest.raises(PermissionError):
        submit(draft, agent, (), now)
    with pytest.raises(ValueError, match="new concept IDs"):
        submit(replace(draft, new_definitions=(replace(old, revision=3),)), agent, propose, now)
    with pytest.raises(ValueError, match="not pending"):
        decide(draft, user, approval, Choice.APPROVE, draft.plan_hash, registry.revision, now)
    pending = submit(draft, agent, propose, now)
    assert draft.status is ProposalStatus.DRAFT
    assert pending.status is ProposalStatus.PENDING
    assert replace(pending, new_definitions=(replace(new, revision=2),)).plan_hash != pending.plan_hash
    stale, decision = decide(
        pending, user, approval, Choice.APPROVE, pending.plan_hash, registry.revision, now,
        current_revisions={old.id: 3},
    )
    assert stale.status is ProposalStatus.STALE and decision is None
    for choice, status in (
        (Choice.APPROVE, ProposalStatus.APPROVED),
        (Choice.KEEP, ProposalStatus.REJECTED),
        (Choice.DEFER, ProposalStatus.DEFERRED),
    ):
        reviewed, decision = decide(
            pending, user, approval, choice, pending.plan_hash, registry.revision, now,
            current_revisions={old.id: old.revision}, explanation="Synthetic review",
        )
        assert reviewed.status is status
        assert decision is not None and decision.explanation == "Synthetic review"
        assert decision.actor_id == user.id and decision.plan_hash == pending.plan_hash
    assert registry.revision == pending.expected_registry_revision
