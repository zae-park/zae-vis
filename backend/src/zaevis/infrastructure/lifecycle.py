"""SQLite write-time checks for lifecycle proposals."""

import sqlite3
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from typing import cast
from uuid import UUID

from zaevis.adapters.manual_extraction import (
    FACT_SCHEMA,
    MANUAL_HEADER,
    ManualExtraction,
)
from zaevis.application.extraction import candidate_fingerprint
from zaevis.application.validation import POLICY_VERSION, canonical_matches, classify
from zaevis.domain.command import canonical_hash
from zaevis.domain.core import Action, ReferenceUnavailable, Scope, authorize
from zaevis.domain.evidence import SourceInactive, SourceStatus
from zaevis.domain.knowledge import (
    Proposal,
    ProposalOperation,
    ProposalRecord,
    fact_identity,
)
from zaevis.infrastructure.evidence import scope_values
from zaevis.infrastructure.extraction import inspect_source, read_managed_source
from zaevis.infrastructure.managed_files import (
    MANAGED_PREFIX,
    managed_path,
    open_relative,
)
from zaevis.infrastructure.validation import visible_facts
from zaevis.ports.command import CommandSession
from zaevis.ports.extraction import (
    ExtractedCandidate,
    ExtractionInput,
    ExtractionRequest,
    ExtractionSourceError,
    Uncertainty,
)
from zaevis.ports.lifecycle import LifecycleBinding, LifecycleConflict
from zaevis.ports.validation import CanonicalMatch, Relation


class SQLiteLifecycleStore:
    def __init__(self, connection: sqlite3.Connection, root: Path) -> None:
        self._connection = connection
        self._root = root

    def review_sources(self, session: CommandSession, proposal: Proposal) -> tuple[SourceStatus, ...]:
        """Require visible provenance without requiring active evidence for rejection or withdrawal."""
        scope = proposal.scope
        try:
            sources = proposal.candidate.sources if proposal.candidate is not None else ()
            statuses = tuple(inspect_source(session, scope, source)[2] for source in sources)
            if proposal.target_id is not None and proposal.expected_revision is not None:
                asset = session.knowledge.get_asset(proposal.target_id, scope)
                if asset is None or asset.scope != scope:
                    raise ReferenceUnavailable("target unavailable")
                revision = session.knowledge.get_revision(asset.id, proposal.expected_revision, scope)
                if revision is None:
                    raise ReferenceUnavailable("revision unavailable")
                for source in revision.candidate.sources:
                    inspect_source(session, scope, source)
            return statuses
        except (PermissionError, ExtractionSourceError, ValueError):
            raise ReferenceUnavailable("proposal unavailable") from None

    def binding(self, proposal_id: UUID) -> LifecycleBinding | None:
        row = cast(tuple[int, str, str, str, str] | None, self._connection.execute("""
            SELECT policy_version, fingerprint, batch_digest, comparison_digest, proposal_digest
            FROM knowledge_lifecycle_binding WHERE proposal_id = ?
        """, (str(proposal_id),)).fetchone())
        return LifecycleBinding(*row) if row is not None else None

    def insert(self, proposal_id: UUID, binding: LifecycleBinding) -> None:
        self._connection.execute("INSERT INTO knowledge_lifecycle_binding VALUES (?, ?, ?, ?, ?, ?)", (
            str(proposal_id), binding.policy_version, binding.fingerprint, binding.batch_digest,
            binding.comparison_digest, binding.proposal_digest,
        ))

    def pending_ids(self, scope: Scope, after: UUID | None, limit: int) -> tuple[UUID, ...]:
        rows = cast(list[tuple[str]], self._connection.execute("""
            SELECT p.id FROM knowledge_proposal p LEFT JOIN knowledge_decision d ON d.proposal_id = p.id
            WHERE p.workspace_id = ? AND p.project_id IS ? AND p.id > ? AND d.proposal_id IS NULL
            ORDER BY p.id LIMIT ?
        """, (*scope_values(scope), str(after or ""), limit)).fetchall())
        return tuple(UUID(row[0]) for row in rows)

    def proposal_matches(self, session: CommandSession, record: ProposalRecord) -> tuple[CanonicalMatch, ...]:
        proposal = record.proposal
        candidate = proposal.candidate
        if candidate is None or candidate.content.type_id != "semantic.fact":
            return ()
        if self.binding(proposal.id) is not None:
            candidate = replace(candidate, sources=candidate.sources[:1])
        return canonical_matches(proposal.scope, candidate, visible_facts(session, proposal.scope, candidate.validity))

    def check(self, session: CommandSession, proposal: Proposal, binding: LifecycleBinding | None) -> None:
        candidate = proposal.candidate
        if candidate is None:
            access = session.access
            authorize(access.principal, access.grants, Action.READ, proposal.scope, access.now)
            assert proposal.target_id is not None and proposal.expected_revision is not None
            asset = session.knowledge.get_asset(proposal.target_id, proposal.scope)
            if asset is None or asset.scope != proposal.scope or asset.current_revision != proposal.expected_revision:
                raise LifecycleConflict("archive target revision is unavailable")
            previous = session.knowledge.get_revision(proposal.target_id, proposal.expected_revision, proposal.scope)
            if previous is None:
                raise LifecycleConflict("archive target revision is unavailable")
            for source in previous.candidate.sources:
                inspect_source(session, proposal.scope, source)
            return
        if candidate.content.type_id != "semantic.fact":
            return
        if binding is None:
            self._check_manual_boundary(session, proposal)
            return
        access = session.access
        authorize(access.principal, access.grants, Action.READ, proposal.scope, access.now)
        if binding.policy_version != POLICY_VERSION or binding.proposal_digest != canonical_hash(proposal):
            raise LifecycleConflict("lifecycle policy or proposal binding changed")
        if len(candidate.sources) > 16:
            raise LifecycleConflict("too many lifecycle evidence references")
        primary = replace(candidate, sources=candidate.sources[:1])
        request = ExtractionRequest(proposal.id, proposal.scope, primary.sources[0], (FACT_SCHEMA,))
        reference, digest, status = inspect_source(session, proposal.scope, request.source, ancestor=self._reject_fact_ancestor)
        if status != SourceStatus.ACTIVE:
            raise SourceInactive("candidate source is inactive")
        data = read_managed_source(self._root, request.source, reference, digest, request.max_bytes)
        batch = ManualExtraction().extract(ExtractionInput(request, data), lambda: None)
        fingerprints = tuple(sorted(candidate_fingerprint(request, ManualExtraction.method, item)
                                    for item in batch.candidates))
        if (batch.issues or binding.fingerprint not in fingerprints
                or canonical_hash(fingerprints) != binding.batch_digest or any(
                    classify(proposal.scope, primary, proposal.scope, item.candidate)
                    in (Relation.CONFLICTING_VALUE, Relation.UNCERTAIN) for item in batch.candidates
                )):
            raise LifecycleConflict("source batch or its review requirements changed")
        for source in candidate.sources[1:]:
            reference, digest, status = inspect_source(session, proposal.scope, source, ancestor=self._reject_fact_ancestor)
            if status != SourceStatus.ACTIVE:
                raise SourceInactive("candidate source is inactive")
            read_managed_source(self._root, source, reference, digest, 1024 * 1024)
        if canonical_hash(canonical_matches(
            proposal.scope, primary, visible_facts(session, proposal.scope, primary.validity),
        )) != binding.comparison_digest:
            raise LifecycleConflict("canonical comparison changed")
        if proposal.target_id is not None:
            target = session.knowledge.get_asset(proposal.target_id, proposal.scope)
            if target is None or target.scope != proposal.scope or target.current_revision != proposal.expected_revision:
                raise LifecycleConflict("proposal target changed")
        # Include nonoverlapping and unreadable identities without disclosing their IDs.
        if proposal.operation == ProposalOperation.CREATE and any(
            fact_identity(other.candidate.content) == fact_identity(candidate.content)
            for _, other in session.knowledge.fact_revisions(proposal.scope, candidate.validity)
        ):
            raise LifecycleConflict("fresh validation or an explicit revision is required")
        item = ExtractedCandidate(primary, Uncertainty.UNREVIEWED_ASSERTION)
        if candidate_fingerprint(request, ManualExtraction.method, item) != binding.fingerprint:
            raise LifecycleConflict("candidate fingerprint changed")

    def _managed_fact_bytes(self, reference: str, digest: str) -> bytes | None:
        if not reference.startswith(MANAGED_PREFIX):
            return None
        try:
            with open_relative(self._root, managed_path(digest)) as stream:
                data = stream.read(1024 * 1024 + 1)
        except (OSError, ValueError):
            raise LifecycleConflict("managed source is unavailable") from None
        if len(data) > 1024 * 1024 or sha256(data).hexdigest() != digest:
            raise LifecycleConflict("managed fact source exceeds the write bound or failed integrity")
        return data

    def _reject_fact_ancestor(self, reference: str, digest: str) -> None:
        data = self._managed_fact_bytes(reference, digest)
        if data is not None and MANUAL_HEADER.encode() in data.splitlines():
            raise LifecycleConflict("derived evidence cannot replace the original fact batch")

    def _check_manual_boundary(self, session: CommandSession, proposal: Proposal) -> None:
        assert proposal.candidate is not None
        for source in proposal.candidate.sources:
            reference, digest, _ = inspect_source(
                session, proposal.scope, source, ancestor=self._reject_fact_ancestor,
            )
            data = self._managed_fact_bytes(reference, digest)
            if data is None:
                continue
            if source.locator.startswith("bytes:"):
                raise LifecycleConflict("managed extraction ranges require lifecycle validation")
            if source.observed_hash != digest:
                raise LifecycleConflict("managed reference must attest to the whole source")
            if MANUAL_HEADER.encode() in data.splitlines():
                raise LifecycleConflict("managed fact records require lifecycle validation")
