from datetime import UTC, datetime, timedelta

import pytest
from jsonschema import ValidationError

from zaevis.domain.concept import ConceptRef
from zaevis.domain.core import Action, Actor, ActorKind, Grant, Scope, authorize, new_id
from zaevis.domain.evolution import (
    ChangeKind,
    Choice,
    EvolutionProposal,
    ImpactPreview,
    ProposalStatus,
    decide,
)
from zaevis.domain.registry import BUILTIN_TYPES, Registry, TypeDefinition, View
from zaevis.infrastructure.schema import JsonSchemaValidator


def test_scope_and_grants() -> None:
    workspace, project = new_id(), new_id()
    scope = Scope(workspace, project)
    actor = Actor(new_id(), workspace, ActorKind.USER)
    now = datetime.now(UTC)
    grant = Grant(actor.id, scope, Action.READ)
    authorize(actor, (grant,), Action.READ, Scope(workspace, project, new_id()), now)
    for target in (Scope(workspace, new_id()), Scope(new_id()), Scope(workspace)):
        with pytest.raises(PermissionError):
            authorize(actor, (grant,), Action.READ, target, now)
    with pytest.raises(PermissionError):
        authorize(actor, (Grant(actor.id, scope, Action.READ, now - timedelta(seconds=1)),),
                  Action.READ, scope, now)
    with pytest.raises(PermissionError):
        authorize(actor, (Grant(actor.id, scope, Action.READ, revoked_at=now),),
                  Action.READ, scope, now)
    with pytest.raises(ValueError):
        Scope(workspace, task_id=new_id())


def test_registry_versions_and_validation() -> None:
    registry = Registry(JsonSchemaValidator(), BUILTIN_TYPES)
    assert len(View) == 6
    registry.validate("semantic.fact", 1, '{"subject":"a","predicate":"b","value":"c"}')
    for name, version in (("unknown.type", 1), ("semantic.fact", 2)):
        with pytest.raises(ValueError):
            registry.resolve(name, version)
    with pytest.raises(ValidationError):
        registry.validate("semantic.fact", 1, '{"subject":"a","predicate":"b","value":3}')
    with pytest.raises(ValueError):
        Registry(JsonSchemaValidator(), BUILTIN_TYPES + BUILTIN_TYPES)
    with pytest.raises(ValueError):
        Registry(JsonSchemaValidator(), (TypeDefinition(
            "test.reference", 1, "Reference", (View.SEMANTIC,),
            '{"$ref":"https://example.com/schema"}'
        ),))


def test_versioned_read_view_preserves_old_payload() -> None:
    v1 = TypeDefinition("research.observation", 1, "Observation", (View.EPISODIC,),
                        '{"type":"object","required":["metric"],"properties":{"metric":{"type":"string"}},"additionalProperties":false}')
    v2 = TypeDefinition("research.observation", 2, "Observation", (View.EPISODIC,),
                        '{"type":"object","required":["metric"],"properties":{"metric":{"type":"string"},"dataset_ref":{"type":["string","null"]}},"additionalProperties":false}')
    registry = Registry(JsonSchemaValidator(), (v1, v2))
    old = '{"metric":"accuracy"}'
    registry.validate(v1.type_id, 1, old)
    registry.validate(v2.type_id, 2, '{"metric":"accuracy","dataset_ref":null}')
    assert old == '{"metric":"accuracy"}'


def test_evolution_approval_and_stale_plan() -> None:
    scope = Scope(new_id())
    now = datetime.now(UTC)
    user = Actor(new_id(), scope.workspace_id, ActorKind.USER)
    agent = Actor(new_id(), scope.workspace_id, ActorKind.AGENT)
    old = ConceptRef(new_id(), 1)
    proposal = EvolutionProposal(
        new_id(), scope, ChangeKind.SPLIT, 1, "synthetic plan", ("event-1",),
        old_definitions=(old,),
        new_definitions=(ConceptRef(new_id(), 1), ConceptRef(new_id(), 1)),
        impact=ImpactPreview(3),
    )
    grants = (Grant(user.id, scope, Action.APPROVE_EVOLUTION),)
    with pytest.raises(PermissionError):
        decide(proposal, agent, (Grant(agent.id, scope, Action.APPROVE_EVOLUTION),),
               Choice.APPROVE, proposal.plan_hash, 1, now)
    with pytest.raises(PermissionError):
        decide(proposal, user, (), Choice.APPROVE, proposal.plan_hash, 1, now)
    stale, decision = decide(proposal, user, grants, Choice.APPROVE, proposal.plan_hash, 2, now)
    assert stale.status == ProposalStatus.STALE and decision is None
    stale, decision = decide(proposal, user, grants, Choice.APPROVE, "wrong", 1, now)
    assert stale.status == ProposalStatus.STALE and decision is None
    approved, decision = decide(proposal, user, grants, Choice.APPROVE, proposal.plan_hash, 1, now,
                                current_revisions={old.id: old.revision})
    assert approved.status == ProposalStatus.APPROVED and decision is not None
    assert proposal.status == ProposalStatus.PENDING
    with pytest.raises(ValueError):
        decide(approved, user, grants, Choice.APPROVE, proposal.plan_hash, 1, now)
