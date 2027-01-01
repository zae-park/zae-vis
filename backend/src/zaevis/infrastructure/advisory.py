"""Advisory hints against the stored knowledge (issue #7 A10). Reference implementation.

Reads, in one authorized snapshot, the active assets of exactly the proposal's scope and runs
domain.advisory.hints. Read-only: nothing is rejected, merged or written.
"""

from uuid import UUID

from zaevis.domain.advisory import Existing, Hint, hints
from zaevis.domain.core import Actor, Scope
from zaevis.domain.knowledge import LifecycleState
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.ports.command import CommandSession

PAGE = 100  # list_assets accepts 1..101
MAX_COMPARED = 5_000


def _existing(session: CommandSession, scope: Scope, type_id: str, exclude: UUID | None) -> tuple[Existing, ...]:
    out: list[Existing] = []
    after: UUID | None = None
    while len(out) < MAX_COMPARED:
        page = session.knowledge.list_assets(scope, after, PAGE)
        for asset in page:
            if asset.lifecycle != LifecycleState.ACTIVE or asset.type_id != type_id or asset.id == exclude:
                continue
            revision = session.knowledge.get_revision(asset.id, asset.current_revision, scope)
            if revision is not None:
                content = revision.candidate.content
                out.append(Existing(asset.id, revision.revision, content.type_id, content.payload_json))
        if len(page) < PAGE:
            break
        after = page[-1].id
    return tuple(out[:MAX_COMPARED])


def advise(executor: SQLiteCommandExecutor, actor: Actor, scope: Scope, type_id: str, payload_json: str,
           *, exclude: UUID | None = None) -> tuple[Hint, ...]:
    """Hints for content that is about to be proposed (or is being reviewed) in `scope`."""
    existing = executor.read(actor, scope, lambda s: _existing(s, scope, type_id, exclude))
    return hints(type_id, payload_json, existing)


def advise_proposal(executor: SQLiteCommandExecutor, actor: Actor, scope: Scope, proposal_id: UUID) -> tuple[Hint, ...]:
    """Hints for a stored proposal. An update is not compared with the asset it replaces."""

    def read(session: CommandSession) -> tuple[Hint, ...]:
        record = session.knowledge.get_proposal(proposal_id, scope)
        candidate = record.proposal.candidate if record else None
        if record is None or candidate is None:
            return ()
        content = candidate.content
        existing = _existing(session, scope, content.type_id, record.proposal.target_id)
        return hints(content.type_id, content.payload_json, existing)

    return executor.read(actor, scope, read)
