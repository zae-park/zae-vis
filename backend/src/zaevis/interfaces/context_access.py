"""Authenticated local context reads. No public operation until P4-06."""

from dataclasses import dataclass
from uuid import UUID

from zaevis.application.context import ContextFailure, ContextRequest
from zaevis.domain.core import Action, Scope, authorize
from zaevis.domain.evidence import SourceTarget
from zaevis.domain.work import ProjectState, TaskState
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.interfaces.agent_access import (
    AgentAccess,
    active_grants,
    require_access,
    verify_sources,
)
from zaevis.interfaces.agent_secrets import IdentityDenied, Secret
from zaevis.ports.command import CommandSession


@dataclass(frozen=True, slots=True)
class Snapshot:
    scope: Scope
    project: ProjectState | None
    task: TaskState | None


def ancestors(scope: Scope) -> tuple[Scope, ...]:
    chain = [Scope(scope.workspace_id)]
    if scope.project_id is not None:
        chain.append(Scope(scope.workspace_id, scope.project_id))
    if scope.task_id is not None:
        chain.append(scope)
    return tuple(chain)


def read_snapshot(session: CommandSession, request: ContextRequest) -> Snapshot:
    scope = request.scope
    project = None
    task = None
    if scope.project_id is not None:
        parent = Scope(scope.workspace_id, scope.project_id)
        project = session.work.get_project(parent)
        if project is None or project.scope != parent:
            raise PermissionError
    if scope.task_id is not None:
        task = session.work.get_task(scope)
        if task is None or task.scope != scope:
            raise PermissionError
        require_access(request.expected_task_revision in (None, task.revision))
        verify_sources(
            session,
            scope,
            tuple(
                SourceTarget(artifact_version_id=v)
                for criterion in task.details.criteria
                for v in criterion.evidence
            ),
        )
    return Snapshot(scope, project, task)


def read_context(
    api: AgentAccess, profile: UUID, key: Secret, request: ContextRequest
) -> Snapshot | ContextFailure:
    try:
        request = ContextRequest.model_validate(request)
        scope = request.scope
        proof = api.identities.authenticate(scope.workspace_id, profile, key)
        actor = proof.profile.actor
        with api.identities.access(proof) as grants:
            now = api.clock()
            initial = active_grants(grants, now)
            for target in ancestors(scope):
                authorize(actor, initial, Action.READ, target, now)
        reader = SQLiteCommandExecutor(
            api.path,
            api.registry,
            lambda _, principal: initial if actor == principal else (),
            clock=api.clock,
        )

        def load(session: CommandSession) -> Snapshot:
            return read_snapshot(session, request)

        first = reader.read(actor, scope, load)
        # Never hold the identity transaction while opening a domain snapshot.
        require_access(reader.read(actor, scope, load) == first)
        with api.identities.access(proof) as current:
            require_access(active_grants(current, api.clock()) == initial)
            return first
    except (ValueError, PermissionError, IdentityDenied):
        return ContextFailure(code="UNAVAILABLE")
