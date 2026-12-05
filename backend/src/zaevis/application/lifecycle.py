"""Connect trusted extraction and read-only validation to explicit Proposal commands."""

from dataclasses import dataclass, replace
from uuid import UUID

from zaevis.adapters.manual_extraction import FACT_SCHEMA, ManualExtraction
from zaevis.application.commands import CommandService
from zaevis.application.extraction import ExtractionService
from zaevis.application.validation import POLICY_VERSION, ValidationService
from zaevis.domain.command import (
    IdempotencyConflict,
    Operation,
    Receipt,
    canonical_hash,
)
from zaevis.domain.core import Actor, Scope
from zaevis.domain.knowledge import (
    Candidate,
    EvidenceChange,
    Proposal,
    ProposalOperation,
    ReviewChoice,
)
from zaevis.ports.extraction import ExtractionRequest, ExtractionResult
from zaevis.ports.lifecycle import LifecycleBinding, LifecycleConflict, LifecycleReader
from zaevis.ports.validation import (
    CanonicalMatch,
    EvidenceSupport,
    Recommendation,
    Relation,
    ValidationReport,
)


@dataclass(frozen=True, slots=True)
class Draft:
    request: ExtractionRequest
    extraction: ExtractionResult
    report: ValidationReport


@dataclass(frozen=True, slots=True)
class Submission:
    proposal_id: UUID
    fingerprint: str
    target_id: UUID | None = None
    expected_revision: int | None = None
    reason: str | None = None
    evidence_change: EvidenceChange = EvidenceChange.PRESERVE


class KnowledgeLifecycle:
    def __init__(
        self, extractor: ExtractionService, validator: ValidationService, commands: CommandService,
        reader: LifecycleReader,
    ) -> None:
        self._extractor = extractor
        self._validator = validator
        self._commands = commands
        self.reader = reader

    def preview(self, actor: Actor, request: ExtractionRequest) -> Draft:
        if (request.source.locator != "whole" or request.scope.task_id is not None
                or request != ExtractionRequest(request.id, request.scope, request.source, (FACT_SCHEMA,))):
            raise LifecycleConflict("lifecycle v1 requires the whole managed source and default fact policy")
        extracted = self._extractor.run(actor, request)
        if extracted.method != ManualExtraction.method:
            raise LifecycleConflict("unsupported lifecycle extraction method")
        return Draft(request, extracted, self._validator.validate(actor, request, extracted))

    def submit(self, actor: Actor, key: str, draft: Draft, selection: Submission) -> Receipt:
        scope = draft.request.scope
        request = ("knowledge_lifecycle_v1", draft, selection)
        committed = self._commands.receipt(actor, key, scope, Operation.KNOWLEDGE_SUBMIT)
        if committed is not None:
            if committed.envelope.request_hash != canonical_hash(request):
                raise IdempotencyConflict("request key already used with different content")
            return committed
        current = self.preview(actor, draft.request)
        if current != draft:
            raise LifecycleConflict("preview changed or is invalid")
        row = next((row for row in current.report.candidates if row.fingerprint == selection.fingerprint), None)
        if row is None or row.support != EvidenceSupport.MATCH or row.recommendation in (
            Recommendation.BLOCK, Recommendation.HOLD, Recommendation.NO_CHANGE,
        ):
            raise LifecycleConflict("candidate requires new evidence or review")
        if any(match.relation in (Relation.CONFLICTING_VALUE, Relation.UNCERTAIN) for match in row.batch):
            raise LifecycleConflict("resolve the complete extraction batch first")
        item = next(item for item in current.extraction.candidates if item.fingerprint == selection.fingerprint)
        candidate = item.value.candidate
        if row.recommendation == Recommendation.CREATE:
            proposal = Proposal(selection.proposal_id, scope, ProposalOperation.CREATE, candidate,
                                selection.target_id, selection.expected_revision, selection.reason,
                                selection.evidence_change)
        else:
            proposal = self._revision(actor, scope, selection, candidate, row.recommendation, row.canonical)
        binding = LifecycleBinding(
            POLICY_VERSION, selection.fingerprint, canonical_hash(tuple(sorted(
                item.fingerprint for item in current.extraction.candidates
            ))),
            canonical_hash(row.canonical), canonical_hash(proposal),
        )
        return self._commands._submit_knowledge(actor, key, proposal, request, binding)  # pyright: ignore[reportPrivateUsage]

    def archive(
        self, actor: Actor, key: str, scope: Scope, proposal_id: UUID, asset_id: UUID,
        expected_revision: int, reason: str,
    ) -> Receipt:
        if not reason.strip():
            raise ValueError("an archive reason is required")
        return self._commands.submit_knowledge(actor, key, Proposal(
            proposal_id, scope, ProposalOperation.ARCHIVE, target_id=asset_id,
            expected_revision=expected_revision, reason=reason,
        ))

    def review(
        self, actor: Actor, key: str, scope: Scope, proposal_id: UUID, choice: ReviewChoice, *,
        evidence_support_confirmed: bool = False, explanation: str | None = None,
    ) -> Receipt:
        return self._commands.review_knowledge(
            actor, key, scope, proposal_id, choice, evidence_support_confirmed=evidence_support_confirmed,
            explanation=explanation,
        )

    def _revision(
        self, actor: Actor, scope: Scope, selection: Submission, candidate: Candidate,
        recommendation: Recommendation, matches: tuple[CanonicalMatch, ...],
    ) -> Proposal:
        target_id, expected = selection.target_id, selection.expected_revision
        if target_id is None or expected is None:
            raise LifecycleConflict("select an explicit asset and expected revision")
        required = (Relation.ADDITIONAL_EVIDENCE if recommendation == Recommendation.ADD_EVIDENCE
                    else Relation.CONFLICTING_VALUE)
        if not any(match.asset_id == target_id and match.current_revision == expected
                   and match.revision == expected and match.relation == required for match in matches):
            raise LifecycleConflict("selected revision is not eligible")
        if required == Relation.CONFLICTING_VALUE and (
            not (selection.reason and selection.reason.strip())
            or any(match.asset_id != target_id and match.relation == required for match in matches)
        ):
            raise LifecycleConflict("an explicit correction must resolve the selected conflict")
        prior = self.reader.revision(actor, scope, target_id, expected)
        if prior is None:
            raise LifecycleConflict("selected revision is unavailable")
        if selection.evidence_change == EvidenceChange.PRESERVE:
            candidate = replace(candidate, sources=tuple(dict.fromkeys((*candidate.sources, *prior.candidate.sources))))
        return Proposal(selection.proposal_id, scope, ProposalOperation.UPDATE, candidate,
                        target_id, expected, selection.reason, selection.evidence_change)
