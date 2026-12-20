"""Authenticated local context reads. No public operation until P4-06."""

import json
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from zaevis.application.context import (
    ContextFailure,
    ContextPackage,
    ContextRequest,
    Criterion,
    Decision,
    Evidence,
    History,
    Project,
    Reference,
    Rule,
    State,
    Task,
)
from zaevis.application.context_budget import assemble
from zaevis.domain.core import Action, Scope, authorize
from zaevis.domain.evidence import SourceTarget
from zaevis.domain.knowledge import EpistemicState, LifecycleState
from zaevis.domain.work import ProjectState, TaskState
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.interfaces.agent_access import (
    AgentAccess,
    active_grants,
    require_access,
    verify_sources,
)
from zaevis.interfaces.agent_secrets import IdentityDenied, Secret
from zaevis.interfaces.context_optional import Search, optional, search_local
from zaevis.ports.command import CommandSession


@dataclass(frozen=True, slots=True)
class Snapshot:
    scope: Scope
    project: ProjectState | None
    task: TaskState | None
    rules: tuple[Rule, ...] = ()
    decisions: tuple[Decision, ...] = ()

    ranked: tuple[History | Evidence, ...] = ()
    search_failed: bool = False

    def package(self, when: datetime, limit: int) -> ContextPackage | ContextFailure:
        return assemble(
            scope=self.scope,
            generated_at=when,
            project_revision=self.project.revision if self.project else None,
            task_revision=self.task.revision if self.task else None,
            state=self.public_state(),
            rules=self.rules,
            decisions=self.decisions,
            ranked=self.ranked,
            search_failed=self.search_failed,
            limit=limit,
        )

    def public_state(self) -> State:
        p, t = self.project, self.task
        return State(
            project=Project(status=p.status, objective=p.objective) if p else None,
            task=Task(
                status=t.status,
                objective=t.details.objective,
                next_action=t.details.next_action,
                blockers=t.details.blockers,
                criteria=tuple(
                    Criterion(
                        id=c.id,
                        description=c.description,
                        result=c.result,
                        evidence=c.evidence,
                    )
                    for c in t.details.criteria
                ),
            )
            if t
            else None,
        )


def ancestors(scope: Scope) -> tuple[Scope, ...]:
    chain = [Scope(scope.workspace_id)]
    if scope.project_id is not None:
        chain.append(Scope(scope.workspace_id, scope.project_id))
    if scope.task_id is not None:
        chain.append(scope)
    return tuple(chain)


PAGE_SIZE = 100


def _rules(session: CommandSession, scope: Scope) -> tuple[Rule, ...]:
    rules: list[Rule] = []
    for owner in ancestors(scope):
        # Knowledge is stored at workspace and project granularity.
        if owner.task_id is not None:
            continue
        after = None
        while True:
            page = session.knowledge.list_assets(owner, after, PAGE_SIZE)
            for asset in page:
                if (
                    asset.type_id != "procedural.instruction"
                    or asset.lifecycle != LifecycleState.ACTIVE
                ):
                    continue
                item = session.knowledge.get_current(
                    asset.id, owner, session.access.now
                )
                if item is None:
                    continue
                require_access(item.epistemic_state != EpistemicState.DISPUTED)
                verify_sources(session, owner, item.candidate.sources)
                payload = json.loads(item.candidate.content.payload_json)
                # JSON Schema integer accepts integral numbers such as 1.0.
                priority = payload.get("priority")
                if isinstance(priority, float) and priority.is_integer():
                    payload["priority"] = int(priority)
                rules.append(
                    Rule(
                        ref=Reference(asset_id=asset.id, revision=item.revision),
                        scope=owner,
                        sources=item.candidate.sources,
                        epistemic_state=item.epistemic_state,
                        **payload,
                    )
                )
            if len(page) < PAGE_SIZE:
                break
            after = page[-1].id
    return tuple(
        sorted(
            rules,
            key=lambda r: (-r.priority, r.scope.project_id is not None, r.ref.asset_id),
        )
    )


def _decisions(
    session: CommandSession, project: ProjectState | None
) -> tuple[Decision, ...]:
    if project is None:
        return ()
    values: list[Decision] = []
    for ref in project.decisions:
        asset = session.knowledge.get_asset(ref.asset_id, project.scope)
        item = session.knowledge.get_current(
            ref.asset_id, project.scope, session.access.now
        )
        if (
            asset is None
            or asset.type_id != "project.decision"
            or item is None
            or item.revision != ref.revision
        ):
            raise PermissionError
        verify_sources(session, asset.scope, item.candidate.sources)
        values.append(
            Decision(
                ref=Reference(asset_id=ref.asset_id, revision=ref.revision),
                scope=asset.scope,
                sources=item.candidate.sources,
                epistemic_state=item.epistemic_state,
                **json.loads(item.candidate.content.payload_json),
            )
        )
    return tuple(values)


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
    return Snapshot(
        scope, project, task, _rules(session, scope), _decisions(session, project)
    )


def read_context(
    api: AgentAccess,
    profile: UUID,
    key: Secret,
    request: ContextRequest,
    *,
    search: Search = search_local,
    package: bool = False,
) -> Snapshot | ContextFailure | ContextPackage:
    try:
        request = ContextRequest.model_validate(request)
        scope = request.scope
        try:
            proof = api.identities.authenticate(scope.workspace_id, profile, key)
        except IdentityDenied:
            if package:
                return ContextFailure(code="UNAUTHENTICATED")
            raise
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
            snapshot = read_snapshot(session, request)
            owners = tuple(s for s in ancestors(scope) if s.task_id is None)
            ranked, failed = optional(session, request, owners, search)
            return replace(snapshot, ranked=ranked, search_failed=failed)

        first = reader.read(actor, scope, load)
        result = first.package(now, request.budget_bytes) if package else first
        if isinstance(result, ContextPackage):
            result.model_dump_json()

        # Never hold the identity transaction while opening a domain snapshot.
        def recheck(session: CommandSession) -> Snapshot:
            snapshot = read_snapshot(session, request)
            refs = tuple(v.ref for v in first.ranked if isinstance(v, Evidence))
            owners = tuple(s for s in ancestors(scope) if s.task_id is None)
            ranked, _ = optional(session, request, owners, lambda _s, _o, _q: refs)
            return replace(snapshot, ranked=ranked, search_failed=first.search_failed)

        require_access(reader.read(actor, scope, recheck) == first)
        with api.identities.access(proof) as current:
            require_access(active_grants(current, api.clock()) == initial)
            return result
    except (ValueError, PermissionError, IdentityDenied):
        return ContextFailure(code="UNAVAILABLE")
