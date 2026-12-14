import json
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO

import pytest
from jsonschema import ValidationError
from test_extraction import Runtime

from zaevis.application.commands import CommandService
from zaevis.application.evolution import EvolutionCommands
from zaevis.domain.concept import ConceptDefinition, ConceptRef, SchemaRef
from zaevis.domain.core import Action, Actor, ActorKind, Grant, Scope, new_id
from zaevis.domain.evidence import (
    Artifact,
    ArtifactVersion,
    Event,
    SourceDisposition,
    SourceInactive,
    SourceRef,
    SourceTarget,
)
from zaevis.domain.evolution import (
    ChangeKind,
    Choice,
    EvolutionProposal,
    ProposalStatus,
)
from zaevis.domain.knowledge import (
    Candidate,
    Proposal,
    ProposalOperation,
    ReviewChoice,
    TypedContent,
)
from zaevis.domain.registry import TypeDefinition, View
from zaevis.infrastructure.backup import BackupService
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.evolution import SQLiteEvolutionStore
from zaevis.infrastructure.evolution_reader import EvolutionReader
from zaevis.infrastructure.managed_files import (
    DATABASE_FILE,
    ManagedFiles,
    managed_path,
)
from zaevis.infrastructure.settings import upgrade_runtime
from zaevis.infrastructure.sqlite import MIGRATIONS, migrate, transaction
from zaevis.ports.activation import WorkflowState
from zaevis.ports.evolution import SchemaOrigin, Snapshots
from zaevis.ports.extraction import ExtractionSourceError, IssueCode
from zaevis.ports.workspace import Workspace

pytest_plugins = ("test_extraction",)
_REF = SchemaRef("sample.corrected", 1)


def _definitions(scope: Scope) -> tuple[TypeDefinition, ConceptDefinition]:
    schema = TypeDefinition(_REF.type_id, _REF.version, "Test", (View.SEMANTIC,),
                            '{"type":"object","required":["value"]}', scope=scope)
    concept = ConceptDefinition(ConceptRef(new_id(), 1), scope, "Synthetic", (_REF,))
    return schema, concept


@pytest.mark.parametrize("legacy", [False, True])
def test_bootstrap_membership_survives_upgrade_and_restart(runtime: Runtime, legacy: bool) -> None:
    scope = Scope(runtime.scope.workspace_id)
    user = runtime.user
    runtime.grants.append(Grant(user.id, scope, Action.APPROVE_EVOLUTION))
    schema, concept = _definitions(scope)
    staged = replace(schema, schema_version=2)
    snapshots = Snapshots((schema, staged), (concept,))
    path = runtime.executor.database_path
    if legacy:
        root = runtime.root / "old"
        root.mkdir()
        path = root / DATABASE_FILE
        migrate(path, MIGRATIONS[:10])
        with transaction(path) as db:
            db.execute("INSERT INTO workspace VALUES (?, 'Legacy', 1)", (str(scope.workspace_id),))
            db.execute("PRAGMA application_id=27")
            SQLiteEvolutionStore(db, runtime.registry).bootstrap(scope, snapshots, (concept.ref,))
        (root / "runtime.json").write_text(json.dumps({"database": path.name, "registration": 27}), encoding="utf-8")
        assert upgrade_runtime(path) == 11
    else:
        EvolutionCommands(runtime.executor).bootstrap(user, "bootstrap", scope, snapshots, (concept.ref,))
    executor = SQLiteCommandExecutor(path, runtime.registry, lambda _db, _actor: tuple(runtime.grants))
    reader = EvolutionReader(executor)
    assert reader.active_schema(user, scope, _REF) == reader.schema(user, scope, _REF)
    assert reader.active_schema_origin(user, scope, _REF) == SchemaOrigin.BOOTSTRAP
    assert reader.active_schema(user, scope, SchemaRef(_REF.type_id, 2)) is None
    commands = CommandService(executor)
    now = datetime.now(UTC)
    digest = sha256(b"source").hexdigest()
    event = Event(new_id(), scope, "synthetic", "bootstrap-test", "note", now, now, "opaque:synthetic", digest)
    stored = commands.ingest_event(user, "event", event).result.target_id
    source = SourceRef("whole", digest, event_id=stored)
    invalid = Proposal(new_id(), scope, ProposalOperation.CREATE,
                       Candidate(TypedContent(_REF.type_id, 1, "{}"), (source,)))
    with pytest.raises(ValidationError):
        commands.submit_knowledge(user, "invalid", invalid)
    valid = replace(invalid, id=new_id(), candidate=Candidate(TypedContent(_REF.type_id, 1, '{"value":1}'), (source,)))
    commands.submit_knowledge(user, "submit", valid)
    assert commands.review_knowledge(user, "approve", scope, valid.id, ReviewChoice.APPROVE).result.after_revision == 1
    destination = runtime.root.with_name(runtime.root.name + "-bootstrap-backup")
    assert BackupService(path.parent).backup(destination).schema_version == 11


def _artifact(runtime: Runtime, scope: Scope, source: SourceRef) -> SourceRef:
    data = str(new_id()).encode()
    digest = sha256(data).hexdigest()
    ref = ManagedFiles(runtime.root).publish(BytesIO(data), digest)
    artifact = Artifact(new_id(), scope)
    runtime.commands.create_artifact(runtime.user, str(artifact.id), artifact)
    version = ArtifactVersion(new_id(), artifact.id, digest, "text/plain", ref, (source,))
    runtime.commands.append_artifact(runtime.user, str(version.id), scope, version)
    return SourceRef("whole", digest, artifact_version_id=version.id)


def setup_activation(runtime: Runtime) -> tuple[Scope, EvolutionCommands, EvolutionReader, EvolutionProposal]:
    scope = Scope(runtime.scope.workspace_id)
    runtime.grants.append(Grant(runtime.user.id, scope, Action.APPROVE_EVOLUTION))
    write, read = EvolutionCommands(runtime.executor), EvolutionReader(runtime.executor)
    write.bootstrap(runtime.user, "bootstrap", scope)
    schema, concept = _definitions(scope)
    write.stage(runtime.user, "stage", scope, Snapshots((schema,), (concept,)))
    draft = EvolutionProposal(new_id(), scope, ChangeKind.ADD, 1, "plan", ("sample",),
                              ProposalStatus.DRAFT, new_definitions=(concept.ref,))
    return scope, write, read, draft


@pytest.mark.parametrize("kind,code", [
    ("external", IssueCode.UNMANAGED_SOURCE), ("opaque", IssueCode.UNMANAGED_SOURCE), ("locator", IssueCode.INVALID_LOCATOR),
    ("hash", IssueCode.INTEGRITY_MISMATCH), ("protected", IssueCode.PROTECTED_SOURCE),
    ("large", IssueCode.LIMIT_EXCEEDED),
])
def test_activation_rejects_unverified_ancestor(runtime: Runtime, kind: str, code: IssueCode) -> None:
    scope, write, read, draft = setup_activation(runtime)
    root = runtime.event(b"s" * (256 * 1024 + 1) if kind == "large" else b"evidence",
                         scope=scope, protected=kind == "protected", managed=kind != "external")
    if kind == "opaque":
        now = datetime.now(UTC)
        event = Event(new_id(), scope, "synthetic", "opaque", "note", now, now, "opaque:sample", root.observed_hash)
        opaque = runtime.commands.ingest_event(runtime.user, "opaque", event).result.target_id
        root = replace(root, event_id=opaque)
    if kind == "locator":
        root = replace(root, locator="unknown")
    if kind == "hash":
        root = replace(root, locator="bytes:0:2", observed_hash="a" * 64)
    derived = _artifact(runtime, scope, root)
    with pytest.raises(ExtractionSourceError) as error:
        write.submit(runtime.user, "submit", draft, (derived,))
        read.preview_activation(runtime.user, scope, draft.id, new_id())
    assert error.value.code == code


def test_pending_proposal_and_derived_approval_lifecycle(runtime: Runtime) -> None:
    scope, write, read, draft = setup_activation(runtime)
    user = runtime.user
    root = runtime.event(b"evidence", scope=scope)
    reference = replace(root, locator="bytes:0:2", observed_hash=sha256(b"ev").hexdigest())
    derived = _artifact(runtime, scope, _artifact(runtime, scope, reference))
    write.submit(user, "submit", draft, (derived,))
    id_ = new_id()
    write.prepare_activation(user, "prepare", scope, draft.id, id_)
    state = read.activation_workflow(user, scope, id_)
    assert state is not None and state.state == WorkflowState.AWAITING_EXECUTION_APPROVAL
    digest = state.plan.hash
    write.approve_activation(user, "approve", scope, id_, digest)
    state = read.activation_workflow(user, scope, id_)
    assert state is not None and state.state == WorkflowState.READY_TO_APPLY
    assert state.approval is not None and state.approval.actor_id == user.id
    grants = runtime.grants[:]
    runtime.grants[:] = [grant for grant in grants if grant.action != Action.READ]
    with pytest.raises(PermissionError):
        read.activation_workflow(user, scope, id_)
    with pytest.raises(PermissionError):
        write.apply_activation(user, "revoked", scope, id_, digest)
    runtime.grants[:] = grants
    path = runtime.root / managed_path(root.observed_hash)
    path.write_bytes(b"corrupted ancestor")
    with pytest.raises(ExtractionSourceError) as corrupt:
        write.apply_activation(user, "corrupt", scope, id_, digest)
    assert corrupt.value.code == IssueCode.INTEGRITY_MISMATCH
    path.write_bytes(b"evidence")
    write.apply_activation(user, "apply", scope, id_, digest)
    state = read.activation_workflow(user, scope, id_)
    assert state is not None and state.state == WorkflowState.APPLIED
    assert state.proposal_status == ProposalStatus.PENDING
    assert read.active_schema_origin(user, scope, _REF) == SchemaOrigin.EXECUTION_APPROVAL


@pytest.mark.parametrize(("choice", "expected"), [
    (Choice.KEEP, WorkflowState.REJECTED), (Choice.DEFER, WorkflowState.DEFERRED), (None, WorkflowState.STALE),
])
def test_execution_approval_preserves_history_without_overriding_legacy_review(
    runtime: Runtime, choice: Choice | None, expected: WorkflowState,
) -> None:
    scope, write, read, draft = setup_activation(runtime)
    user = runtime.user
    root = runtime.event(b"evidence", scope=scope)
    write.submit(user, "submit", draft, (_artifact(runtime, scope, root),))
    id_ = new_id()
    write.prepare_activation(user, "prepare", scope, draft.id, id_)
    plan = read.activation(user, scope, id_)
    assert plan is not None
    write.approve_activation(user, "approve", scope, id_, plan.hash)
    if choice is None:
        runtime.commands.change_source(user, "retract", scope, SourceDisposition(SourceTarget.from_ref(root)))
    else:
        record = read.proposal(user, scope, draft.id)
        assert record is not None
        write.review(user, "legacy", scope, draft.id, choice, record.plan_hash)
    state = read.activation_workflow(user, scope, id_)
    assert state is not None and state.state == expected and state.approval is not None
    with pytest.raises((ValueError, SourceInactive)):
        write.apply_activation(user, "apply", scope, id_, plan.hash)


def test_same_type_id_is_resolved_in_independently_authorized_workspaces(runtime: Runtime) -> None:
    first = Scope(runtime.scope.workspace_id)
    second = Scope(new_id())
    other = Actor(new_id(), second.workspace_id, ActorKind.USER)
    runtime.grants.append(Grant(runtime.user.id, first, Action.APPROVE_EVOLUTION))
    grants = tuple(Grant(other.id, second, action) for action in (Action.READ, Action.WRITE, Action.APPROVE_EVOLUTION))
    executor = SQLiteCommandExecutor(runtime.executor.database_path, runtime.registry,
                                     lambda _db, actor: grants if actor == other else tuple(runtime.grants))
    CommandService(executor).create_workspace(other, "workspace", Workspace(second.workspace_id, "Other"))
    write, read = EvolutionCommands(executor), EvolutionReader(executor)
    first_schema, first_concept = _definitions(first)
    second_schema, second_concept = _definitions(second)
    second_schema = replace(second_schema, schema_json='{"type":"object","required":["other"]}')
    write.bootstrap(runtime.user, "bootstrap", first, Snapshots((first_schema,), (first_concept,)), (first_concept.ref,))
    write.bootstrap(other, "bootstrap", second, Snapshots((second_schema,), (second_concept,)), (second_concept.ref,))
    left = read.active_schema(runtime.user, first, _REF)
    right = read.active_schema(other, second, _REF)
    assert left is not None and right is not None and left.schema_json != right.schema_json
    with pytest.raises(PermissionError):
        read.active_schema(other, first, _REF)


def test_distinct_managed_bytes_have_an_aggregate_limit(runtime: Runtime) -> None:
    scope, write, read, draft = setup_activation(runtime)
    references = tuple(runtime.event(bytes([index]) * (256 * 1024), scope=scope) for index in range(5))
    write.submit(runtime.user, "submit", draft, references)
    with pytest.raises(ExtractionSourceError) as error:
        read.preview_activation(runtime.user, scope, draft.id, new_id())
    assert error.value.code == IssueCode.LIMIT_EXCEEDED
