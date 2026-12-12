"""Immutable SQLite Concept Evolution; only bootstrap can set the active pointer."""

import json
import sqlite3
from dataclasses import replace
from typing import cast
from uuid import UUID

from pydantic import TypeAdapter

from zaevis.domain.catalog import ReferenceKind
from zaevis.domain.command import canonical_hash
from zaevis.domain.concept import (
    ConceptDefinition,
    ConceptRef,
    ConceptStatus,
    SchemaRef,
)
from zaevis.domain.core import ReferenceUnavailable, Scope
from zaevis.domain.evidence import SourceInactive, SourceRef, SourceStatus
from zaevis.domain.evolution import (
    Choice,
    EvolutionDecision,
    EvolutionProposal,
    ProposalStatus,
    decide,
)
from zaevis.domain.registry import Registry, TypeDefinition
from zaevis.infrastructure.extraction import inspect_source
from zaevis.ports.command import CommandSession
from zaevis.ports.evolution import (
    PLAN_HASH_VERSION,
    EvolutionRecord,
    MigrationRun,
    RegistryBaseline,
    SchemaOrigin,
    Snapshots,
)

_SCHEMA = TypeAdapter(TypeDefinition)
_CONCEPT = TypeAdapter(ConceptDefinition)
_BASELINE = TypeAdapter(RegistryBaseline)
_PROPOSAL = TypeAdapter(EvolutionRecord)
_DECISION = TypeAdapter(EvolutionDecision)
_RUN = TypeAdapter(MigrationRun)

_STATUS = {Choice.APPROVE: ProposalStatus.APPROVED, Choice.KEEP: ProposalStatus.REJECTED,
           Choice.DEFER: ProposalStatus.DEFERRED}


def _unique_object(properties: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(properties)
    if len(result) != len(properties):
        raise ValueError("duplicate schema property")
    return result


class SQLiteEvolutionStore:
    def __init__(self, connection: sqlite3.Connection, registry: Registry) -> None:
        self._db = connection
        self._registry = registry

    def _body(self, query: str, args: tuple[object, ...]) -> str | None:
        row = cast(tuple[str] | None, self._db.execute(query, args).fetchone())
        return row[0] if row is not None else None

    def _insert(self, query: str, args: tuple[object, ...], current: str | None) -> bool:
        if current is not None:
            if current != args[-1]:
                raise ValueError("immutable evolution identity already has different content")
            return False
        self._db.execute(query, args)
        return True

    def baseline(self, scope: Scope) -> RegistryBaseline | None:
        body = self._body("""
            SELECT r.body FROM evolution_active_registry a JOIN evolution_registry r
            USING(workspace_id, revision) WHERE a.workspace_id = ?
        """, (str(scope.workspace_id),))
        return _BASELINE.validate_json(body) if body is not None else None

    def schema(self, scope: Scope, ref: SchemaRef) -> TypeDefinition | None:
        body = self._body("SELECT body FROM evolution_schema WHERE workspace_id=? AND type_id=? AND version=?",
                          (str(scope.workspace_id), ref.type_id, ref.version))
        if body is None:
            return None
        schema = _SCHEMA.validate_json(body)
        if (schema.type_id, schema.schema_version) != (ref.type_id, ref.version) or schema.scope not in (None, scope):
            raise ReferenceUnavailable("schema snapshot unavailable")
        return schema

    def concept(self, scope: Scope, ref: ConceptRef) -> ConceptDefinition | None:
        body = self._body("SELECT body FROM evolution_concept WHERE workspace_id=? AND id=? AND revision=?",
                          (str(scope.workspace_id), str(ref.id), ref.revision))
        if body is None:
            return None
        concept = _CONCEPT.validate_json(body)
        if concept.ref != ref or concept.scope != scope:
            raise ReferenceUnavailable("concept snapshot unavailable")
        return concept

    def _required_concept(self, scope: Scope, ref: ConceptRef) -> ConceptDefinition:
        found = self.concept(scope, ref)
        if found is None:
            raise ReferenceUnavailable("concept snapshot unavailable")
        return found

    def _put_schema(self, scope: Scope, schema: TypeDefinition) -> bool:
        value = json.loads(schema.schema_json, object_pairs_hook=_unique_object)
        schema = replace(schema, schema_json=json.dumps(value, sort_keys=True, allow_nan=False))
        self._registry.check_definition(schema)
        ref = SchemaRef(schema.type_id, schema.schema_version)
        current = self.schema(scope, ref)
        if schema.scope is None:
            published = self._body(
                "SELECT body FROM evolution_schema WHERE type_id=? AND version=? ORDER BY workspace_id LIMIT 1",
                (ref.type_id, ref.version),
            )
            if published is not None and _SCHEMA.validate_json(published) != schema:
                raise ValueError("built-in schema version differs from published snapshot")
        return self._insert("INSERT INTO evolution_schema VALUES (?,?,?,?)",
                            (str(scope.workspace_id), ref.type_id, ref.version, _SCHEMA.dump_json(schema).decode()),
                            _SCHEMA.dump_json(current).decode() if current is not None else None)

    def _stage(self, scope: Scope, snapshots: Snapshots) -> bool:
        changed = False
        builtins = {schema.type_id for schema in self._registry.definitions}
        for schema in snapshots.schemas:
            if schema.scope != scope or schema.type_id in builtins:
                raise ValueError("custom schema scope or reserved type ID")
            changed |= self._put_schema(scope, schema)
        for concept in sorted(snapshots.concepts, key=lambda item: (item.ref.id, item.ref.revision)):
            if concept.scope != scope:
                raise ReferenceUnavailable("concept snapshot unavailable")
            if concept.ref.revision > 1:
                self._required_concept(scope, ConceptRef(concept.ref.id, concept.ref.revision - 1))
            current = self.concept(scope, concept.ref)
            changed |= self._insert("INSERT INTO evolution_concept VALUES (?,?,?,?)",
                                    (str(scope.workspace_id), str(concept.ref.id), concept.ref.revision,
                                     _CONCEPT.dump_json(concept).decode()),
                                    _CONCEPT.dump_json(current).decode() if current is not None else None)
        for concept in snapshots.concepts:
            for ref in concept.schemas:
                if self.schema(scope, ref) is None:
                    raise ReferenceUnavailable("schema snapshot unavailable")
            for link in concept.relations:
                target = self._required_concept(scope, link.target)
                if target.ref.id == concept.ref.id:
                    raise ValueError("self-referential concept relationship")
                self._registry.validate_relationship(link.relationship_id, ReferenceKind.CONCEPT, scope,
                                                     ReferenceKind.CONCEPT, target.scope)
        return changed

    def bootstrap(self, scope: Scope, snapshots: Snapshots, active: tuple[ConceptRef, ...]) -> bool:
        if self.baseline(scope) is not None:
            raise ValueError("registry already bootstrapped")
        for schema in self._registry.definitions:
            self._put_schema(scope, schema)
        self._stage(scope, snapshots)
        if len({ref.id for ref in active}) != len(active):
            raise ValueError("duplicate active concept ID")
        schemas = {SchemaRef(schema.type_id, schema.schema_version) for schema in self._registry.definitions}
        for ref in active:
            concept = self._required_concept(scope, ref)
            if concept.status != ConceptStatus.ACTIVE:
                raise ValueError("retired concepts cannot be bootstrapped as active")
            schemas.update(concept.schemas)
        baseline = RegistryBaseline(
            self._registry.revision, tuple(sorted(active, key=lambda ref: ref.id)),
            tuple(sorted(schemas, key=lambda ref: (ref.type_id, ref.version))),
        )
        self._db.execute("INSERT INTO evolution_registry VALUES (?,?,?)",
                         (str(scope.workspace_id), baseline.revision, _BASELINE.dump_json(baseline).decode()))
        self._db.execute("INSERT INTO evolution_active_registry VALUES (?,?)", (str(scope.workspace_id), baseline.revision))
        return True

    def stage(self, scope: Scope, snapshots: Snapshots) -> bool:
        if self.baseline(scope) is None:
            raise ValueError("registry baseline is required")
        return self._stage(scope, snapshots)

    def _provenance(self, session: CommandSession, record: EvolutionRecord, *, active: bool = False) -> None:
        for source in record.provenance:
            _, _, status = inspect_source(session, record.proposal.scope, source)
            if active and status != SourceStatus.ACTIVE:
                raise SourceInactive("evolution provenance is inactive")

    def _hash(self, proposal: EvolutionProposal, provenance: tuple[SourceRef, ...]) -> str:
        scope = proposal.scope
        graph: dict[tuple[UUID, int], tuple[ConceptDefinition, tuple[TypeDefinition, ...]]] = {}
        pending = [*proposal.old_definitions, *proposal.new_definitions]
        while pending:
            ref = pending.pop()
            key = (ref.id, ref.revision)
            if key in graph:
                continue
            if len(graph) >= 256:
                raise ValueError("evolution snapshot graph exceeds limit")
            concept = self._required_concept(scope, ref)
            schemas: list[TypeDefinition] = []
            for schema_ref in concept.schemas:
                schema = self.schema(scope, schema_ref)
                if schema is None:
                    raise ReferenceUnavailable("schema snapshot unavailable")
                schemas.append(schema)
            graph[key] = (concept, tuple(schemas))
            pending.extend(link.target for link in concept.relations)
        digests = tuple(canonical_hash(graph[key]) for key in sorted(graph))
        return canonical_hash((
            PLAN_HASH_VERSION, replace(proposal, status=ProposalStatus.PENDING),
            self.baseline(scope), provenance, digests,
        ))

    def _fresh(self, proposal: EvolutionProposal) -> RegistryBaseline:
        baseline = self.baseline(proposal.scope)
        if (baseline is None or baseline.revision != proposal.expected_registry_revision
                or not set(proposal.old_definitions).issubset(baseline.active)):
            raise ValueError("stale evolution registry or active definitions")
        old_ids = {ref.id for ref in proposal.old_definitions}
        if {ref.id for ref in proposal.new_definitions} & ({ref.id for ref in baseline.active} - old_ids):
            raise ValueError("new concept already active")
        return baseline

    def verify_snapshot(self, record: EvolutionRecord) -> RegistryBaseline:
        baseline = self._fresh(record.proposal)
        if record.hash_version != PLAN_HASH_VERSION or self._hash(record.proposal, record.provenance) != record.plan_hash:
            raise ValueError("evolution snapshot changed")
        return baseline

    def append_registry(self, scope: Scope, baseline: RegistryBaseline) -> None:
        self._db.execute("INSERT INTO evolution_registry VALUES (?,?,?)",
                         (str(scope.workspace_id), baseline.revision, _BASELINE.dump_json(baseline).decode()))

    def active_schema_origin(self, scope: Scope, ref: SchemaRef) -> SchemaOrigin | None:
        baseline = self.baseline(scope)
        if baseline is None or ref not in baseline.schemas:
            return None
        args = (str(scope.workspace_id),)
        initial = self._body("""
            SELECT body FROM evolution_registry WHERE workspace_id=? ORDER BY revision LIMIT 1
        """, args)
        if initial is not None and ref in _BASELINE.validate_json(initial).schemas:
            return SchemaOrigin.BOOTSTRAP
        enabled = self._db.execute("""
            SELECT 1 FROM evolution_enabled_schema e JOIN evolution_active_registry a USING(workspace_id)
            WHERE e.workspace_id=? AND e.type_id=? AND e.version=? AND e.registry_revision<=a.revision
        """, (*args, ref.type_id, ref.version)).fetchone()
        return SchemaOrigin.EXECUTION_APPROVAL if enabled is not None else None

    def active_schema(self, scope: Scope, ref: SchemaRef) -> TypeDefinition | None:
        if self.active_schema_origin(scope, ref) is None:
            return None
        return self.schema(Scope(scope.workspace_id), ref)

    def proposal(self, session: CommandSession, scope: Scope, id_: UUID) -> EvolutionRecord | None:
        args = (str(scope.workspace_id), str(id_))
        body = self._body("SELECT body FROM evolution_proposal WHERE workspace_id=? AND id=?", args)
        if body is None:
            return None
        record = _PROPOSAL.validate_json(body)
        if record.proposal.scope != scope or record.proposal.id != id_:
            raise ReferenceUnavailable("proposal unavailable")
        self._provenance(session, record)
        decision = self._body("SELECT body FROM evolution_decision WHERE workspace_id=? AND id=?", args)
        if decision is None:
            return record
        reviewed = _DECISION.validate_json(decision)
        if reviewed.proposal_id != id_ or reviewed.plan_hash != record.plan_hash:
            raise ReferenceUnavailable("decision unavailable")
        return replace(record, decision=reviewed, proposal=replace(record.proposal, status=_STATUS[reviewed.choice]))

    def submit(self, session: CommandSession, proposal: EvolutionProposal, evidence: tuple[SourceRef, ...]) -> bool:
        if proposal.status != ProposalStatus.DRAFT or not 1 <= len(evidence) <= 64:
            raise ValueError("draft and bounded typed provenance required")
        proposal = replace(proposal, status=ProposalStatus.PENDING)
        proposal.check_reviewable()
        self._fresh(proposal)
        if any(self._required_concept(proposal.scope, ref).status != ConceptStatus.ACTIVE
               for ref in proposal.new_definitions):
            raise ValueError("proposed active definitions cannot be retired")
        record = EvolutionRecord(proposal, evidence, self._hash(proposal, evidence),
                                 session.access.principal.id, session.access.now)
        self._provenance(session, record, active=True)
        args = (str(proposal.scope.workspace_id), str(proposal.id))
        current = self._body("SELECT body FROM evolution_proposal WHERE workspace_id=? AND id=?", args)
        if current is not None:
            record = replace(record, submitted_at=_PROPOSAL.validate_json(current).submitted_at)
        return self._insert("INSERT INTO evolution_proposal VALUES (?,?,?)",
                            (*args, _PROPOSAL.dump_json(record).decode()), current)

    def review(
        self, session: CommandSession, scope: Scope, id_: UUID, choice: Choice, hash_: str, explanation: str | None,
    ) -> EvolutionRecord:
        record = self.proposal(session, scope, id_)
        if record is None:
            raise ReferenceUnavailable("proposal unavailable")
        baseline = self._fresh(record.proposal)
        if record.hash_version != PLAN_HASH_VERSION or hash_ != record.plan_hash or hash_ != self._hash(
            record.proposal, record.provenance,
        ):
            raise ValueError("stale or invalid durable plan hash")
        self._provenance(session, record, active=choice == Choice.APPROVE)
        access = session.access
        reviewed, decision = decide(record.proposal, access.principal, access.grants, choice, record.proposal.plan_hash,
                                   baseline.revision, access.now, current_revisions={
                                       ref.id: ref.revision for ref in baseline.active
                                   }, explanation=explanation)
        if decision is None:
            raise ValueError("stale evolution plan")
        decision = replace(decision, plan_hash=record.plan_hash)
        self._db.execute("INSERT INTO evolution_decision VALUES (?,?,?)",
                         (str(scope.workspace_id), str(id_), _DECISION.dump_json(decision).decode()))
        return replace(record, proposal=reviewed, decision=decision)

    def run(self, session: CommandSession, scope: Scope, id_: UUID) -> MigrationRun | None:
        body = self._body("SELECT body FROM evolution_run WHERE workspace_id=? AND id=?",
                          (str(scope.workspace_id), str(id_)))
        if body is None:
            return None
        result = _RUN.validate_json(body)
        return result if self.proposal(session, scope, result.proposal_id) is not None else None

    def plan_run(self, session: CommandSession, scope: Scope, proposal: UUID, run: UUID) -> bool:
        record = self.proposal(session, scope, proposal)
        if record is None or record.proposal.status != ProposalStatus.APPROVED:
            raise ReferenceUnavailable("approved proposal unavailable")
        baseline = self._fresh(record.proposal)
        self._provenance(session, record, active=True)
        if record.decision is None or record.decision.plan_hash != self._hash(record.proposal, record.provenance):
            raise ValueError("approved plan invalid")
        existing = self.run(session, scope, run)
        if existing is not None:
            if existing.proposal_id != proposal:
                raise ValueError("migration run identity conflict")
            return False
        result = MigrationRun(run, proposal, record.plan_hash, baseline.revision, session.access.now)
        self._db.execute("INSERT INTO evolution_run VALUES (?,?,?,?)",
                         (str(scope.workspace_id), str(run), str(proposal), _RUN.dump_json(result).decode()))
        return True
