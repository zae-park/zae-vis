"""Route durable evolution records through the existing command boundary."""

from uuid import UUID

from zaevis.domain.command import (
    CommandEnvelope,
    CommandResult,
    Operation,
    Outcome,
    Receipt,
    canonical_hash,
)
from zaevis.domain.concept import ConceptRef
from zaevis.domain.core import Actor, Scope
from zaevis.domain.evidence import SourceRef
from zaevis.domain.evolution import Choice, EvolutionProposal
from zaevis.ports.command import CommandExecutor, CommandSession, Mutation
from zaevis.ports.evolution import Snapshots


def workspace_only(scope: Scope) -> None:
    if scope.project_id is not None:
        raise PermissionError("workspace scope required")


_EMPTY = Snapshots()


class EvolutionCommands:
    def __init__(self, executor: CommandExecutor) -> None:
        self._executor = executor

    def _run(
        self, actor: Actor, key: str, scope: Scope, operation: Operation, payload: object, change: Mutation,
    ) -> Receipt:
        workspace_only(scope)
        return self._executor.execute(actor, CommandEnvelope(key, scope, operation, canonical_hash(payload)), change)

    def bootstrap(
        self, actor: Actor, key: str, scope: Scope, snapshots: Snapshots = _EMPTY,
        active: tuple[ConceptRef, ...] = (),
    ) -> Receipt:
        def change(session: CommandSession) -> CommandResult:
            session.evolution.bootstrap(scope, snapshots, active)
            return CommandResult(scope.workspace_id)

        return self._run(actor, key, scope, Operation.EVOLUTION_BOOTSTRAP, (snapshots, active), change)

    def stage(self, actor: Actor, key: str, scope: Scope, snapshots: Snapshots) -> Receipt:
        def change(session: CommandSession) -> CommandResult:
            inserted = session.evolution.stage(scope, snapshots)
            return CommandResult(scope.workspace_id, Outcome.APPLIED if inserted else Outcome.REPLAYED)

        return self._run(actor, key, scope, Operation.EVOLUTION_STAGE, snapshots, change)

    def submit(
        self, actor: Actor, key: str, proposal: EvolutionProposal, provenance: tuple[SourceRef, ...],
    ) -> Receipt:
        def change(session: CommandSession) -> CommandResult:
            inserted = session.evolution.submit(session, proposal, provenance)
            return CommandResult(proposal.id, Outcome.PENDING if inserted else Outcome.REPLAYED)

        return self._run(actor, key, proposal.scope, Operation.EVOLUTION_SUBMIT, (proposal, provenance), change)

    def review(
        self, actor: Actor, key: str, scope: Scope, proposal_id: UUID, choice: Choice, plan_hash: str, *,
        explanation: str | None = None,
    ) -> Receipt:
        def change(session: CommandSession) -> CommandResult:
            record = session.evolution.review(session, scope, proposal_id, choice, plan_hash, explanation)
            return CommandResult(proposal_id, Outcome(record.proposal.status))

        return self._run(actor, key, scope, Operation.EVOLUTION_REVIEW,
                         (proposal_id, choice, plan_hash, explanation), change)

    def plan_run(self, actor: Actor, key: str, scope: Scope, proposal_id: UUID, run_id: UUID) -> Receipt:
        def change(session: CommandSession) -> CommandResult:
            inserted = session.evolution.plan_run(session, scope, proposal_id, run_id)
            return CommandResult(run_id, Outcome.APPLIED if inserted else Outcome.REPLAYED, result_ref=proposal_id)

        return self._run(actor, key, scope, Operation.EVOLUTION_RUN, (proposal_id, run_id), change)
