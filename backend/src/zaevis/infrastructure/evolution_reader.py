"""Local authenticated reads for staged Concept Evolution records."""

from uuid import UUID

from zaevis.application.evolution import workspace_only
from zaevis.domain.concept import ConceptDefinition, ConceptRef, SchemaRef
from zaevis.domain.core import Actor, Scope
from zaevis.domain.registry import TypeDefinition
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.ports.activation import ActivationPlan, ActivationWorkflow, RunEvent
from zaevis.ports.evolution import (
    EvolutionRecord,
    MigrationRun,
    RegistryBaseline,
    SchemaOrigin,
)


class EvolutionReader:
    def __init__(self, executor: SQLiteCommandExecutor) -> None:
        self._executor = executor

    def baseline(self, actor: Actor, scope: Scope) -> RegistryBaseline | None:
        workspace_only(scope)
        return self._executor.read(actor, scope, lambda s: s.evolution.baseline(scope))

    def schema(self, actor: Actor, scope: Scope, ref: SchemaRef) -> TypeDefinition | None:
        workspace_only(scope)
        return self._executor.read(actor, scope, lambda s: s.evolution.schema(scope, ref))

    def concept(self, actor: Actor, scope: Scope, ref: ConceptRef) -> ConceptDefinition | None:
        workspace_only(scope)
        return self._executor.read(actor, scope, lambda s: s.evolution.concept(scope, ref))

    def proposal(self, actor: Actor, scope: Scope, id_: UUID) -> EvolutionRecord | None:
        workspace_only(scope)
        return self._executor.read(actor, scope, lambda s: s.evolution.proposal(s, scope, id_))

    def run(self, actor: Actor, scope: Scope, id_: UUID) -> MigrationRun | None:
        workspace_only(scope)
        return self._executor.read(actor, scope, lambda s: s.evolution.run(s, scope, id_))

    def preview_activation(self, actor: Actor, scope: Scope, proposal: UUID, plan: UUID) -> ActivationPlan:
        workspace_only(scope)
        return self._executor.read(actor, scope, lambda s: s.activation.draft(s, scope, proposal, plan))

    def activation(self, actor: Actor, scope: Scope, plan: UUID) -> ActivationPlan | None:
        workspace_only(scope)
        return self._executor.read(actor, scope, lambda s: s.activation.get(s, scope, plan))

    def activation_events(self, actor: Actor, scope: Scope, plan: UUID) -> tuple[RunEvent, ...]:
        workspace_only(scope)
        return self._executor.read(actor, scope, lambda s: s.activation.events(s, scope, plan))

    def active_schema(self, actor: Actor, scope: Scope, ref: SchemaRef) -> TypeDefinition | None:
        return self._executor.read(actor, scope, lambda s: s.evolution.active_schema(scope, ref))


    def activation_workflow(self, actor: Actor, scope: Scope, plan: UUID) -> ActivationWorkflow | None:
        workspace_only(scope)
        return self._executor.read(actor, scope, lambda s: s.activation.workflow(s, scope, plan))

    def active_schema_origin(self, actor: Actor, scope: Scope, ref: SchemaRef) -> SchemaOrigin | None:
        return self._executor.read(actor, scope, lambda s: s.evolution.active_schema_origin(scope, ref))
