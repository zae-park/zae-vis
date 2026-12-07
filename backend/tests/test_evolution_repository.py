import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest
from test_extraction import Runtime

from zaevis.application.evolution import EvolutionCommands
from zaevis.domain.command import IdempotencyConflict, Outcome
from zaevis.domain.concept import (
    ConceptDefinition,
    ConceptRef,
    ConceptRelation,
    SchemaRef,
)
from zaevis.domain.core import (
    Action,
    Actor,
    ActorKind,
    Grant,
    ReferenceUnavailable,
    Scope,
    new_id,
)
from zaevis.domain.evidence import SourceDisposition, SourceInactive, SourceTarget
from zaevis.domain.evolution import (
    ChangeKind,
    Choice,
    EvolutionProposal,
    ImpactPreview,
    ProposalStatus,
)
from zaevis.domain.registry import TypeDefinition, View
from zaevis.infrastructure.backup import BackupService
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.evolution_reader import EvolutionReader
from zaevis.infrastructure.managed_files import DATABASE_FILE
from zaevis.infrastructure.sqlite import MIGRATIONS, transaction
from zaevis.ports.evolution import Snapshots

pytest_plugins = ("test_extraction",)


def _services(runtime: Runtime) -> tuple[Scope, EvolutionCommands, EvolutionReader]:
    scope = Scope(runtime.scope.workspace_id)
    runtime.grants.append(Grant(runtime.user.id, scope, Action.APPROVE_EVOLUTION))
    return scope, EvolutionCommands(runtime.executor), EvolutionReader(runtime.executor)


_FACT_SCHEMA = SchemaRef("semantic.fact", 1)

def _concept(scope: Scope, text: str, schema: SchemaRef = _FACT_SCHEMA) -> ConceptDefinition:
    return ConceptDefinition(ConceptRef(new_id(), 1), scope, text, (schema,))


def _draft(scope: Scope, new: ConceptDefinition, *old: ConceptRef) -> EvolutionProposal:
    return EvolutionProposal(
        new_id(), scope, ChangeKind.REDEFINE if old else ChangeKind.ADD,
        1, "Preserve old interpretation", ("sample evidence",), ProposalStatus.DRAFT,
        old, (new.ref,), impact=ImpactPreview(2, ("synthetic ambiguous target",)),
    )


def test_durable_replay_approval_run_and_restore(runtime: Runtime) -> None:
    scope, commands, reads = _services(runtime)
    old = _concept(scope, "Old definition")
    schema = TypeDefinition("experiment.sample", 1, "Sample", (View.SEMANTIC,),
                            '{"type":"object","properties":{"value":{"type":"number"}}}', scope=scope)
    new = _concept(scope, "Candidate definition", SchemaRef(schema.type_id, 1))
    assert commands.bootstrap(runtime.user, "bootstrap", scope, Snapshots(concepts=(old,)), (old.ref,)).result.outcome == (
        Outcome.APPLIED
    )
    baseline = reads.baseline(runtime.user, scope)
    assert baseline is not None and baseline.active == (old.ref,) and baseline.revision == 1
    old_schema = reads.schema(runtime.user, scope, SchemaRef("semantic.fact", 1))
    assert old_schema is not None
    batch = Snapshots((schema,), (new,))
    assert commands.stage(runtime.user, "stage", scope, batch).result.outcome == Outcome.APPLIED
    assert commands.stage(runtime.user, "same-schema", scope, batch).result.outcome == Outcome.REPLAYED
    draft = _draft(scope, new, old.ref)
    source = runtime.event(b"synthetic observation", scope=scope)
    pending = commands.submit(runtime.user, "submit", draft, (source,))
    assert commands.submit(runtime.user, "submit", draft, (source,)) == pending
    assert commands.submit(runtime.user, "same-proposal", draft, (source,)).result.outcome == Outcome.REPLAYED
    with pytest.raises(IdempotencyConflict):
        commands.submit(runtime.user, "submit", replace(draft, plan="different plan"), (source,))
    with pytest.raises(ValueError, match="different content"):
        commands.submit(runtime.user, "changed", replace(draft, plan="different plan"), (source,))
    record = reads.proposal(runtime.user, scope, draft.id)
    assert record is not None and record.hash_version == 2 and draft.plan_hash != record.plan_hash
    with pytest.raises(ValueError, match="durable plan hash"):
        commands.review(runtime.user, "v1-hash", scope, draft.id, Choice.APPROVE, draft.plan_hash)
    with pytest.raises(ReferenceUnavailable):
        commands.plan_run(runtime.user, "premature", scope, draft.id, new_id())

    executor = SQLiteCommandExecutor(runtime.executor.database_path, runtime.registry,
                                     lambda _, actor: tuple(runtime.grants) if actor == runtime.user else ())
    commands, reads = EvolutionCommands(executor), EvolutionReader(executor)
    assert reads.proposal(runtime.user, scope, draft.id) == record
    result = commands.review(runtime.user, "approve", scope, draft.id, Choice.APPROVE, record.plan_hash)
    assert result.result.outcome == Outcome.APPROVED
    assert commands.review(runtime.user, "approve", scope, draft.id, Choice.APPROVE, record.plan_hash) == result
    approved = reads.proposal(runtime.user, scope, draft.id)
    assert approved is not None and approved.decision is not None and approved.decision.plan_hash == record.plan_hash
    run_id = new_id()
    run_receipt = commands.plan_run(runtime.user, "plan", scope, draft.id, run_id)
    assert commands.plan_run(runtime.user, "plan", scope, draft.id, run_id) == run_receipt
    run = reads.run(runtime.user, scope, run_id)
    assert run is not None and run.stage == "planned" and run.registry_revision == 1
    assert reads.baseline(runtime.user, scope) == baseline
    assert reads.schema(runtime.user, scope, SchemaRef("semantic.fact", 1)) == old_schema
    runtime.registry.validate("semantic.fact", 1, '{"subject":"s","predicate":"p","value":"old"}')
    with pytest.raises(ValueError, match="unknown type"):
        runtime.registry.resolve(schema.type_id, 1)

    backup, restored = (runtime.root.with_name(runtime.root.name + suffix) for suffix in ("-backup", "-restore"))
    service = BackupService(runtime.root)
    manifest = service.backup(backup)
    assert manifest.schema_version == 10 and service.restore(backup, restored) == manifest
    tables = ("evolution_schema", "evolution_concept", "evolution_registry", "evolution_active_registry",
              "evolution_proposal", "evolution_decision", "evolution_run")
    with transaction(runtime.executor.database_path) as live, transaction(restored / DATABASE_FILE) as copy:
        for table in tables:
            assert live.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall() == copy.execute(
                f"SELECT * FROM {table} ORDER BY 1, 2",
            ).fetchall()
    with pytest.raises(PermissionError, match="isolated"):
        SQLiteCommandExecutor(restored / DATABASE_FILE, runtime.registry, lambda _connection, _actor: ())


def test_identity_and_scope_are_immutable(runtime: Runtime) -> None:
    scope, commands, reads = _services(runtime)
    commands.bootstrap(runtime.user, "bootstrap", scope)
    custom = TypeDefinition("sample.custom", 2, "Custom", (View.SEMANTIC,), '{"type":"object"}', scope=scope)
    concept = _concept(scope, "Test", SchemaRef("sample.custom", 2))
    commands.stage(runtime.user, "stage", scope, Snapshots((custom,), (concept,)))
    assert commands.stage(
        runtime.user, "whitespace", scope, Snapshots((replace(custom, schema_json='{ "type" : "object" }'),)),
    ).result.outcome == Outcome.REPLAYED
    for snapshots in (
        Snapshots((replace(custom, label="replacement"),)),
        Snapshots(concepts=(replace(concept, definition="replacement"),)),
    ):
        with pytest.raises(ValueError, match="different content"):
            commands.stage(runtime.user, "conflict", scope, snapshots)
    with pytest.raises(ValueError, match="reserved"):
        commands.stage(runtime.user, "builtin", scope, Snapshots((replace(custom, type_id="semantic.fact"),)))
    with pytest.raises(ReferenceUnavailable, match="schema"):
        commands.stage(runtime.user, "missing", scope, Snapshots(concepts=(
            _concept(scope, "Missing", SchemaRef("missing.example", 1)),
        )))
    related = replace(_concept(scope, "Link"), relations=(ConceptRelation("supersedes", ConceptRef(new_id(), 1)),))
    with pytest.raises(ReferenceUnavailable, match="concept"):
        commands.stage(runtime.user, "missing-link", scope, Snapshots(concepts=(related,)))
    assert reads.concept(runtime.user, scope, related.ref) is None
    with pytest.raises(PermissionError):
        reads.concept(runtime.user, Scope(new_id()), concept.ref)
    with pytest.raises(PermissionError):
        reads.concept(runtime.user, runtime.scope, concept.ref)
    foreign = replace(concept, scope=Scope(new_id()))
    with pytest.raises(ReferenceUnavailable):
        commands.stage(runtime.user, "foreign", scope, Snapshots(concepts=(foreign,)))
    with transaction(runtime.executor.database_path) as connection:
        for sql in (
            "UPDATE evolution_concept SET body='{}'",
            "DELETE FROM evolution_schema",
            "INSERT OR REPLACE INTO evolution_concept SELECT * FROM evolution_concept",
            "UPDATE evolution_active_registry SET revision=2",
        ):
            with pytest.raises(sqlite3.IntegrityError, match="immutable"):
                connection.execute(sql)
        assert connection.execute("SELECT checksum FROM schema_migration WHERE version=9").fetchone() == (
            MIGRATIONS[8].checksum,
        )


def test_current_grant_stale_revision_competition_and_rollback(runtime: Runtime) -> None:
    scope, commands, reads = _services(runtime)
    commands.bootstrap(runtime.user, "bootstrap", scope)
    concept = _concept(scope, "Candidate")
    commands.stage(runtime.user, "stage", scope, Snapshots(concepts=(concept,)))
    source = runtime.event(b"synthetic", scope=scope)
    draft = _draft(scope, concept)
    with pytest.raises(ValueError, match="stale"):
        commands.submit(runtime.user, "stale", replace(draft, expected_registry_revision=2), (source,))
    with pytest.raises(ReferenceUnavailable):
        commands.submit(runtime.user, "missing", replace(draft, new_definitions=(ConceptRef(new_id(), 1),)), (source,))
    with pytest.raises((PermissionError, ValueError)):
        commands.submit(runtime.user, "project-evidence", draft, (runtime.event(b"project"),))

    def submit(key: str) -> Outcome:
        return commands.submit(runtime.user, key, draft, (source,)).result.outcome

    with ThreadPoolExecutor(2) as pool:
        assert set(pool.map(submit, ("submit1", "submit2"))) == {Outcome.PENDING, Outcome.REPLAYED}
    pending = reads.proposal(runtime.user, scope, draft.id)
    assert pending is not None
    grant = runtime.grants.pop()
    assert grant.action == Action.APPROVE_EVOLUTION
    with pytest.raises(PermissionError):
        commands.review(runtime.user, "revoked", scope, draft.id, Choice.APPROVE, pending.plan_hash)
    runtime.grants.append(grant)
    agent = Actor(new_id(), scope.workspace_id, ActorKind.AGENT)
    executor = SQLiteCommandExecutor(runtime.executor.database_path, runtime.registry, lambda _connection, _actor: (
        Grant(agent.id, scope, Action.APPROVE_EVOLUTION), Grant(agent.id, scope, Action.READ),
    ))
    with pytest.raises(PermissionError):
        EvolutionCommands(executor).review(agent, "agent", scope, draft.id, Choice.APPROVE, pending.plan_hash)
    with transaction(runtime.executor.database_path) as connection:
        connection.execute("""
            CREATE TRIGGER inject_failure BEFORE INSERT ON outbox_event WHEN NEW.event_type='evolution.review'
            BEGIN SELECT RAISE(ABORT, 'fault'); END
        """)
        before = tuple(connection.iterdump())
    with pytest.raises(sqlite3.IntegrityError, match="fault"):
        commands.review(runtime.user, "fault", scope, draft.id, Choice.APPROVE, pending.plan_hash)
    with transaction(runtime.executor.database_path) as connection:
        assert tuple(connection.iterdump()) == before
        connection.execute("DROP TRIGGER inject_failure")
    barrier = Barrier(2)

    def review(key: str) -> Outcome | str:
        barrier.wait(timeout=10)
        try:
            return commands.review(runtime.user, key, scope, draft.id, Choice.DEFER, pending.plan_hash).result.outcome
        except ValueError:
            return "terminal"

    with ThreadPoolExecutor(2) as pool:
        assert set(pool.map(review, ("review1", "review2"))) == {Outcome.DEFERRED, "terminal"}


def test_retracted_provenance_preserves_history_and_blocks_approval(runtime: Runtime) -> None:
    scope, commands, reads = _services(runtime)
    commands.bootstrap(runtime.user, "bootstrap", scope)
    concept = _concept(scope, "Proposed")
    commands.stage(runtime.user, "stage", scope, Snapshots(concepts=(concept,)))
    draft = _draft(scope, concept)
    source = runtime.event(b"synthetic", scope=scope)
    commands.submit(runtime.user, "submit", draft, (source,))
    pending = reads.proposal(runtime.user, scope, draft.id)
    assert pending is not None
    runtime.commands.change_source(runtime.user, "retract", scope, SourceDisposition(SourceTarget.from_ref(source)))
    assert reads.proposal(runtime.user, scope, draft.id) == pending
    with pytest.raises(SourceInactive):
        commands.review(runtime.user, "reject-inactive", scope, draft.id, Choice.APPROVE, pending.plan_hash)
    assert reads.proposal(runtime.user, scope, draft.id) == pending
    assert commands.review(runtime.user, "keep", scope, draft.id, Choice.KEEP, pending.plan_hash).result.outcome == (
        Outcome.REJECTED
    )


def test_review_recomputes_bound_snapshot_contents(runtime: Runtime) -> None:
    scope, commands, reads = _services(runtime)
    commands.bootstrap(runtime.user, "bootstrap", scope)
    concept = _concept(scope, "Original candidate")
    commands.stage(runtime.user, "stage", scope, Snapshots(concepts=(concept,)))
    draft = _draft(scope, concept)
    source = runtime.event(b"synthetic evidence", scope=scope)
    commands.submit(runtime.user, "submit", draft, (source,))
    pending = reads.proposal(runtime.user, scope, draft.id)
    assert pending is not None
    with transaction(runtime.executor.database_path) as connection:
        # Simulate storage corruption outside the supported writer.
        connection.execute("DROP TRIGGER evolution_concept_update")
        connection.execute("UPDATE evolution_concept SET body=replace(body, ?, ?)",
                           ("Original candidate", "Changed snapshot"))
    with pytest.raises(ValueError, match="durable plan hash"):
        commands.review(runtime.user, "tampered", scope, draft.id, Choice.APPROVE, pending.plan_hash)
    unchanged = reads.proposal(runtime.user, scope, draft.id)
    assert unchanged is not None and unchanged.decision is None
