"""Only the closed v1 operation set crosses this service boundary."""

import sqlite3
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from zaevis.application.commands import CommandService
from zaevis.domain.command import CommandEnvelope, Operation
from zaevis.domain.core import Action, Actor, Grant, Scope, authorize
from zaevis.domain.evidence import SourceRef, SourceTarget
from zaevis.domain.registry import Registry
from zaevis.infrastructure.command import Clock, SQLiteCommandExecutor
from zaevis.infrastructure.extraction import source_storage
from zaevis.interfaces.agent_contract import (
    GetCapabilities,
    GetContext,
    GetKnowledge,
    GetReceipt,
    GetTask,
    ListKnowledge,
    ProposeKnowledge,
    Request,
    parse_request,
)
from zaevis.interfaces.agent_identity import AgentIdentities
from zaevis.interfaces.agent_secrets import Secret
from zaevis.ports.command import CommandSession
from zaevis.ports.extraction import ExtractionSourceError


def require_access(ok: bool) -> None:
    if not ok:
        raise PermissionError("unavailable")


def verify_sources(
    session: CommandSession, scope: Scope, roots: tuple[SourceRef | SourceTarget, ...]
) -> None:
    session.evidence.verify_current(scope, roots, session.access)


def _historical_sources(
    session: CommandSession, scope: Scope, roots: tuple[SourceRef | SourceTarget, ...]
) -> None:
    access = session.access
    remaining = 256

    def visit(
        source: SourceRef | SourceTarget, consumer: Scope, path: frozenset[UUID]
    ) -> None:
        nonlocal remaining
        remaining -= 1
        require_access(remaining >= 0 and len(path) < 32)
        owner = session.evidence.validate_source(source, consumer)
        authorize(access.principal, access.grants, Action.READ, owner, access.now)
        target = (
            SourceTarget.from_ref(source) if isinstance(source, SourceRef) else source
        )
        require_access(
            session.evidence.source_decision(target, consumer) is None
        )
        _, digest, parents = source_storage(
            session, consumer, target, provenance_limit=remaining
        )
        if isinstance(source, SourceRef) and source.locator == "whole":
            require_access(source.observed_hash == digest)
        if source.artifact_version_id is not None:
            require_access(source.artifact_version_id not in path)
            for parent in parents:
                visit(parent, owner, path | {source.artifact_version_id})

    try:
        for root in roots:
            visit(root, scope, frozenset())
    except (ValueError, PermissionError, ExtractionSourceError):
        raise PermissionError("unavailable") from None


def _read(session: CommandSession, request: Request, scope: Scope) -> object:
    if isinstance(request, GetCapabilities):
        actions = {
            str(g.action) for g in session.access.grants if g.action in (Action.READ, Action.PROPOSE) and g.scope.contains(scope)
        }
        if request.version == "1.1" and any(
            g.action == Action.READ and g.scope == Scope(scope.workspace_id)
            for g in session.access.grants
        ):
            actions.add("context_eligible")
        return tuple(sorted(actions))
    if isinstance(request, ListKnowledge):
        return session.knowledge.list_assets(scope, request.after, request.limit + 1)
    if isinstance(request, GetKnowledge):
        asset = session.knowledge.get_asset(request.asset_id, scope)
        if asset is None:
            raise PermissionError("unavailable")
        authorize(
            session.access.principal,
            session.access.grants,
            Action.READ,
            asset.scope,
            session.access.now,
        )
        item = (
            session.knowledge.get_revision(request.asset_id, request.revision, scope)
            if request.revision
            else session.knowledge.get_current(
                request.asset_id, scope, session.access.now
            )
        )
        if item is not None:
            verify = _historical_sources if request.revision else verify_sources
            verify(session, asset.scope, item.candidate.sources)
            return item
    if isinstance(request, GetTask):
        task = session.work.get_task(scope, request.revision)
        if task is not None:
            verify = _historical_sources if request.revision else verify_sources
            verify(
                session,
                scope,
                tuple(
                    SourceTarget(artifact_version_id=v)
                    for c in task.details.criteria
                    for v in c.evidence
                ),
            )
            return task
    raise PermissionError("unavailable")


def active_grants(grants: tuple[Grant, ...], now: datetime) -> tuple[Grant, ...]:
    return tuple(g for g in grants if g.expires_at is None or now < g.expires_at)


class AgentAccess:
    def __init__(
        self,
        path: Path,
        registry: Registry,
        identities: AgentIdentities,
        *,
        clock: Clock = lambda: datetime.now(UTC),
    ) -> None:
        self.path = path.absolute()
        self.registry = registry
        self.identities = identities
        self.clock = clock

    def execute(self, profile: UUID, secret: Secret, data: bytes) -> object:
        req = parse_request(data)
        if isinstance(req, GetContext):
            from zaevis.interfaces.context_access import read_context

            return read_context(self, profile, secret, req.internal(), package=True)
        proof = self.identities.authenticate(req.workspace_id, profile, secret)
        actor = proof.profile.actor
        scope = Scope(
            req.workspace_id,
            req.project_id,
            req.task_id if isinstance(req, GetTask) else None,
        )
        if isinstance(req, ProposeKnowledge):
            # The executor invokes the loader AFTER BEGIN IMMEDIATE. Keep the
            # identity lock until its domain transaction has committed or rolled back.
            with ExitStack() as locks:

                def load(_: sqlite3.Connection, principal: Actor) -> tuple[Grant, ...]:
                    require_access(principal == actor)
                    return locks.enter_context(self.identities.access(proof))

                source = req.source.reference()

                def validate(
                    session: CommandSession, envelope: CommandEnvelope
                ) -> None:
                    require_access(
                        envelope.operation == Operation.KNOWLEDGE_SUBMIT
                        and envelope.scope == scope
                    )
                    authorize(
                        actor,
                        session.access.grants,
                        Action.READ,
                        scope,
                        session.access.now,
                    )
                    verify_sources(session, scope, (source,))

                writer = SQLiteCommandExecutor(
                    self.path,
                    self.registry,
                    load,
                    clock=self.clock,
                    before_mutation=validate,
                )
                return CommandService(writer).submit_knowledge(
                    actor, req.request_key, req.proposal()
                )

        with self.identities.access(proof) as grants:
            initial = active_grants(grants, self.clock())
        reader = SQLiteCommandExecutor(
            self.path,
            self.registry,
            lambda _, principal: initial if principal == actor else (),
            clock=self.clock,
        )
        if isinstance(req, GetReceipt):
            result: object = reader.lookup(
                actor, scope, Operation.KNOWLEDGE_SUBMIT, req.request_key
            )
        else:
            result = reader.read(
                actor, scope, lambda session: _read(session, req, scope)
            )
            if isinstance(req, (GetKnowledge, GetTask)) and req.revision is None:
                require_access(reader.read(actor, scope, lambda session: _read(session, req, scope)) == result)
        with self.identities.access(proof) as current:
            require_access(active_grants(current, self.clock()) == initial)
            return result
