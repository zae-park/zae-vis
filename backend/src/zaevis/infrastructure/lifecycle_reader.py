"""Authorized Evolution Center read model and local lifecycle composition."""

from dataclasses import replace
from uuid import UUID

from zaevis.adapters.manual_extraction import ManualExtraction
from zaevis.application.commands import CommandService
from zaevis.application.extraction import ExtractionService
from zaevis.application.lifecycle import KnowledgeLifecycle
from zaevis.application.validation import ValidationService
from zaevis.domain.command import canonical_hash
from zaevis.domain.core import Action, Actor, Scope, authorize
from zaevis.domain.evidence import SourceStatus
from zaevis.domain.knowledge import AssetRevision, ProposalStatus, ReviewChoice
from zaevis.domain.registry import Registry
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.extraction import SQLiteExtractionSource, inspect_source
from zaevis.infrastructure.validation import SQLiteValidationCatalog
from zaevis.ports.command import CommandSession
from zaevis.ports.extraction import ExtractionSourceError
from zaevis.ports.lifecycle import PendingPage, ProposalView, SubmittedValidation
from zaevis.ports.validation import CheckState, EvidenceSupport


def _revision(session: CommandSession, scope: Scope, asset_id: UUID, number: int) -> AssetRevision | None:
    asset = session.knowledge.get_asset(asset_id, scope)
    if asset is None or asset.scope != scope:
        return None
    revision = session.knowledge.get_revision(asset_id, number, scope)
    if revision is not None:
        for source in revision.candidate.sources:
            inspect_source(session, scope, source)
    return revision


def _view(session: CommandSession, scope: Scope, proposal_id: UUID) -> ProposalView | None:
    record = session.knowledge.get_proposal(proposal_id, scope)
    if record is None:
        return None
    proposal = record.proposal
    try:
        statuses = (tuple(inspect_source(session, scope, source)[2] for source in proposal.candidate.sources)
                    if proposal.candidate is not None else ())
        if (proposal.target_id is not None and proposal.expected_revision is not None
                and _revision(session, scope, proposal.target_id, proposal.expected_revision) is None):
            return None
    except (PermissionError, ExtractionSourceError, ValueError):
        return None
    conflict = record.conflict
    if conflict is not None:
        try:
            readable = _revision(session, scope, conflict.asset_id, conflict.revision) is not None
        except (PermissionError, ExtractionSourceError, ValueError):
            readable = False
        if not readable:
            record = replace(record, conflict=None)
    access = session.access
    binding = session.lifecycle.binding(proposal_id)
    comparisons = session.lifecycle.proposal_matches(session, record)
    fresh = binding is None or canonical_hash(comparisons) == binding.comparison_digest
    actions: list[ReviewChoice] = []
    if record.status == ProposalStatus.PENDING:
        for action, choices in (
            (Action.APPROVE_KNOWLEDGE, (ReviewChoice.APPROVE, ReviewChoice.REJECT)),
            (Action.PROPOSE, (ReviewChoice.WITHDRAW,) if record.author_id == access.principal.id else ()),
        ):
            try:
                authorize(access.principal, access.grants, action, scope, access.now)
            except PermissionError:
                continue
            actions.extend(choice for choice in choices
                           if choice != ReviewChoice.APPROVE
                           or (fresh and all(status == SourceStatus.ACTIVE for status in statuses)))
    submitted = (SubmittedValidation(CheckState.PASS, CheckState.PASS, CheckState.PASS, CheckState.PASS,
                                     EvidenceSupport.MATCH) if binding is not None else None)
    return ProposalView(record, statuses, comparisons,
                        binding.fingerprint if binding else None, binding.policy_version if binding else None,
                        tuple(actions), submitted)


class SQLiteLifecycleReader:
    def __init__(self, executor: SQLiteCommandExecutor) -> None:
        self._executor = executor

    def revision(self, actor: Actor, scope: Scope, asset_id: UUID, revision: int) -> AssetRevision | None:
        try:
            return self._executor.read(actor, scope, lambda session: _revision(session, scope, asset_id, revision))
        except (PermissionError, ExtractionSourceError, ValueError):
            return None

    def proposal(self, actor: Actor, scope: Scope, proposal_id: UUID) -> ProposalView | None:
        try:
            return self._executor.read(actor, scope, lambda session: _view(session, scope, proposal_id))
        except (PermissionError, ValueError):
            return None

    def pending(self, actor: Actor, scope: Scope, *, after: UUID | None = None, limit: int = 25) -> PendingPage:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")

        def query(session: CommandSession) -> PendingPage:
            items: list[ProposalView] = []
            cursor = after
            while ids := session.lifecycle.pending_ids(scope, cursor, 100):
                for id_ in ids:
                    view = _view(session, scope, id_)
                    if view is not None:
                        if len(items) == limit:
                            return PendingPage(tuple(items), items[-1].record.proposal.id)
                        items.append(view)
                cursor = ids[-1]
            return PendingPage(tuple(items), None)

        try:
            return self._executor.read(actor, scope, query)
        except (PermissionError, ValueError):
            return PendingPage((), None)


def local_lifecycle(executor: SQLiteCommandExecutor, registry: Registry) -> KnowledgeLifecycle:
    source = SQLiteExtractionSource(executor)
    return KnowledgeLifecycle(
        ExtractionService(source, registry, ManualExtraction()),
        ValidationService(source, registry, SQLiteValidationCatalog(executor)),
        CommandService(executor), SQLiteLifecycleReader(executor),
    )
