import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from test_extraction import Runtime

from zaevis.application.evolution import EvolutionCommands
from zaevis.domain.concept import ConceptDefinition, ConceptRef, SchemaRef
from zaevis.domain.core import Action, Actor, ActorKind, Grant, Scope, new_id
from zaevis.domain.evidence import SourceDisposition, SourceInactive, SourceTarget
from zaevis.domain.evolution import (
    ChangeKind,
    Choice,
    EvolutionProposal,
    ImpactPreview,
    ProposalStatus,
)
from zaevis.domain.knowledge import (
    Candidate,
    Proposal,
    ProposalOperation,
    ReviewChoice,
    TypedContent,
)
from zaevis.domain.registry import Registry, TypeDefinition, View
from zaevis.infrastructure.backup import BackupService
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.evolution_reader import EvolutionReader
from zaevis.infrastructure.knowledge import SQLiteKnowledgeRepository
from zaevis.infrastructure.managed_files import DATABASE_FILE, managed_path
from zaevis.infrastructure.schema import JsonSchemaValidator
from zaevis.infrastructure.sqlite import transaction
from zaevis.ports.activation import Stage
from zaevis.ports.evolution import Snapshots
from zaevis.ports.extraction import ExtractionSourceError, IssueCode

pytest_plugins = ("test_extraction",)


def test_additive_activation_requires_fresh_approval_and_atomic_cas(runtime: Runtime) -> None:
    scope = Scope(runtime.scope.workspace_id)
    actor = runtime.user
    approval = Grant(actor.id, scope, Action.APPROVE_EVOLUTION)
    runtime.grants.append(approval)
    write, read = EvolutionCommands(runtime.executor), EvolutionReader(runtime.executor)
    write.bootstrap(actor, "bootstrap", scope)
    schema = TypeDefinition("sample.activation", 1, "Sample", (View.SEMANTIC,),
                            '{"type":"object","required":["value"],"properties":{"value":{"type":"integer"}}}', scope=scope)
    ref = SchemaRef(schema.type_id, 1)
    concept = ConceptDefinition(ConceptRef(new_id(), 1), scope, "Experimental data", (ref,))
    write.stage(actor, "stage", scope, Snapshots((schema,), (concept,)))
    source = runtime.event(b"synthetic evidence", scope=scope)
    draft = EvolutionProposal(new_id(), scope, ChangeKind.ADD, 1, "claimed work", ("sample",),
                              ProposalStatus.DRAFT, new_definitions=(concept.ref,), impact=ImpactPreview(999))
    write.submit(actor, "proposal", draft, (source,))
    legacy = read.proposal(actor, scope, draft.id)
    assert legacy is not None
    write.review(actor, "legacy", scope, draft.id, Choice.APPROVE, legacy.plan_hash)
    plan_id = new_id()
    plan = read.preview_activation(actor, scope, draft.id, plan_id)
    assert plan.targets == () and plan.ambiguous == () and plan.hash != legacy.plan_hash
    write.prepare_activation(actor, "prepare", scope, draft.id, plan_id)
    assert read.active_schema(actor, runtime.scope, ref) is None
    assert read.schema(actor, scope, ref) is not None
    with pytest.raises(ValueError, match="fresh executable approval"):
        write.apply_activation(actor, "legacy-apply", scope, plan_id, plan.hash)
    with pytest.raises(ValueError, match="incorrect"):
        write.approve_activation(actor, "forged", scope, plan_id, legacy.plan_hash)
    def approve(key: str) -> bool:
        try:
            write.approve_activation(actor, key, scope, plan_id, plan.hash)
        except sqlite3.IntegrityError:
            return False
        return True

    with ThreadPoolExecutor(2) as workers:
        assert set(workers.map(approve, ("approve", "approve-race"))) == {True, False}
    assert read.active_schema(actor, scope, ref) is None
    runtime.grants.remove(approval)
    with pytest.raises(PermissionError):
        write.apply_activation(actor, "revoked", scope, plan_id, plan.hash)
    runtime.grants.append(approval)
    original = runtime.root / managed_path(source.observed_hash)
    contents = original.read_bytes()
    original.write_bytes(b"corrupt after approval")
    with pytest.raises(ExtractionSourceError) as corrupted:
        write.apply_activation(actor, "changed-source", scope, plan_id, plan.hash)
    assert corrupted.value.code == IssueCode.INTEGRITY_MISMATCH
    original.write_bytes(contents)
    with transaction(runtime.executor.database_path) as db:
        db.execute("""
            CREATE TRIGGER fail_apply BEFORE INSERT ON outbox_event WHEN NEW.event_type='activation.apply'
            BEGIN SELECT RAISE(ABORT, 'fault'); END
        """)
        state = tuple(db.iterdump())
    with pytest.raises(sqlite3.IntegrityError, match="fault"):
        write.apply_activation(actor, "apply", scope, plan_id, plan.hash)
    with transaction(runtime.executor.database_path) as db:
        assert state == tuple(db.iterdump())
        db.execute("DROP TRIGGER fail_apply")
    assert tuple(event.stage for event in read.activation_events(actor, scope, plan_id)) == (Stage.PLANNED,)

    def apply(key: str) -> str | None:
        try:
            return write.apply_activation(actor, key, scope, plan_id, plan.hash).envelope.request_key
        except ValueError:
            return None

    with ThreadPoolExecutor(2) as workers:
        results = tuple(workers.map(apply, ("apply", "race")))
    keys = tuple(key for key in results if key is not None)
    assert len(keys) == 1
    assert write.apply_activation(actor, keys[0], scope, plan_id, plan.hash).result.after_revision == 2
    assert tuple(event.stage for event in read.activation_events(actor, scope, plan_id)) == tuple(Stage)
    active = read.active_schema(actor, runtime.scope, ref)
    assert active is not None and active.type_id == schema.type_id
    assert read.baseline(actor, scope) == plan.after
    with pytest.raises(PermissionError):
        read.active_schema(actor, Scope(new_id()), ref)

    bad = Proposal(new_id(), runtime.scope, ProposalOperation.CREATE,
                   Candidate(TypedContent(schema.type_id, 1, "{}"), (source,)))
    from jsonschema import ValidationError
    with pytest.raises(ValidationError):
        runtime.commands.submit_knowledge(actor, "invalid", bad)
    valid = replace(bad, id=new_id(), candidate=Candidate(TypedContent(schema.type_id, 1, '{"value":7}'), (source,)))
    runtime.commands.submit_knowledge(actor, "valid", valid)
    assert runtime.commands.review_knowledge(actor, "review", runtime.scope, valid.id, ReviewChoice.APPROVE).result.after_revision == 1
    restarted = SQLiteCommandExecutor(runtime.executor.database_path, runtime.registry,
                                     lambda _db, _actor: tuple(runtime.grants))
    assert EvolutionReader(restarted).active_schema(actor, scope, ref) == active
    backup, isolated = (runtime.root.with_name(runtime.root.name + suffix) for suffix in ("-backup", "-isolated"))
    service = BackupService(runtime.root)
    manifest = service.backup(backup)
    assert manifest.schema_version == 11 and service.restore(backup, isolated) == manifest
    with transaction(isolated / DATABASE_FILE) as copy:
        assert copy.execute("SELECT revision FROM evolution_active_registry").fetchone() == (2,)
        assert copy.execute("SELECT count(*) FROM evolution_execution_event").fetchone() == (4,)
    with pytest.raises(PermissionError):
        SQLiteCommandExecutor(isolated / DATABASE_FILE, runtime.registry, lambda _db, _actor: ())
    runtime.registry.validate("semantic.fact", 1, '{"subject":"a","predicate":"b","value":"old"}')


def test_impact_integrity_ambiguity_and_agent_review(runtime: Runtime) -> None:
    scope = Scope(runtime.scope.workspace_id)
    actor = runtime.user
    runtime.grants.append(Grant(actor.id, scope, Action.APPROVE_EVOLUTION))
    write, read = EvolutionCommands(runtime.executor), EvolutionReader(runtime.executor)
    write.bootstrap(actor, "bootstrap", scope)
    definition = TypeDefinition("sample.impact", 1, "Impact", (View.SEMANTIC,), '{"type":"object"}', scope=scope)
    concept = ConceptDefinition(ConceptRef(new_id(), 1), scope, "Test impact", (SchemaRef(definition.type_id, 1),))
    write.stage(actor, "stage", scope, Snapshots((definition,), (concept,)))
    source = runtime.event(b"managed observation", scope=scope)
    draft = EvolutionProposal(new_id(), scope, ChangeKind.ADD, 1, "plan", ("sample",), ProposalStatus.DRAFT,
                              new_definitions=(concept.ref,), impact=ImpactPreview(1, ("uncertain mapping",)))
    write.submit(actor, "proposal", draft, (source,))
    id_ = new_id()
    blocked = read.preview_activation(actor, scope, draft.id, id_)
    assert blocked.ambiguous == ("unresolved_proposal_ambiguity",)
    write.prepare_activation(actor, "prepare", scope, draft.id, id_)
    with pytest.raises(ValueError, match="unambiguous"):
        write.approve_activation(actor, "blocked", scope, id_, blocked.hash)

    forged = replace(draft, id=new_id(), impact=None)
    for key, reference, code in (
        ("locator", replace(source, locator="bytes:0:999"), IssueCode.INVALID_LOCATOR),
        ("hash", replace(source, observed_hash="a" * 64), IssueCode.INTEGRITY_MISMATCH),
    ):
        proposal = replace(forged, id=new_id())
        write.submit(actor, key, proposal, (reference,))
        with pytest.raises(ExtractionSourceError) as error:
            read.preview_activation(actor, scope, proposal.id, new_id())
        assert error.value.code == code

    write.submit(actor, "normal", forged, (source,))
    normal_id = new_id()
    plan = read.preview_activation(actor, scope, forged.id, normal_id)
    write.prepare_activation(actor, "normal-prepare", scope, forged.id, normal_id)
    agent = Actor(new_id(), scope.workspace_id, ActorKind.AGENT)
    executor = SQLiteCommandExecutor(runtime.executor.database_path, runtime.registry, lambda _db, _actor: (
        Grant(agent.id, scope, Action.READ), Grant(agent.id, scope, Action.APPROVE_EVOLUTION),
    ))
    with pytest.raises(PermissionError):
        EvolutionCommands(executor).approve_activation(agent, "agent", scope, normal_id, plan.hash)

    # Seed a synthetic pre-existing asset as if imported by an older code-managed registry.
    previous_registry = Registry(JsonSchemaValidator(), (*runtime.registry.definitions, replace(definition, scope=None)))
    repo = SQLiteKnowledgeRepository(runtime.executor.database_path, previous_registry)
    asset = Proposal(new_id(), runtime.scope, ProposalOperation.CREATE,
                     Candidate(TypedContent(definition.type_id, 1, "{}"), (source,)))
    now = datetime.now(UTC)
    repo.submit(asset, actor, tuple(runtime.grants), now)
    approved = repo.decide(asset.id, ReviewChoice.APPROVE, actor, tuple(runtime.grants), now)
    measured = read.preview_activation(actor, scope, forged.id, normal_id)
    assert measured.targets == ((approved.approved_asset_id, 1),)
    with pytest.raises(ValueError, match="plan changed"):
        write.approve_activation(actor, "stale", scope, normal_id, plan.hash)
    path = runtime.root / managed_path(source.observed_hash)
    original = path.read_bytes()
    path.write_bytes(b"corrupt")
    with pytest.raises(ExtractionSourceError) as error:
        read.preview_activation(actor, scope, forged.id, normal_id)
    assert error.value.code == IssueCode.INTEGRITY_MISMATCH
    path.write_bytes(original)
    runtime.commands.change_source(actor, "retract", scope, SourceDisposition(SourceTarget.from_ref(source)))
    with pytest.raises(SourceInactive):
        read.preview_activation(actor, scope, forged.id, normal_id)
