"""Single-item internal application service. One runtime registry per operational DB."""

import sqlite3
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from threading import RLock
from uuid import UUID, uuid4

from zaevis.domain.command import (
    CommandEnvelope,
    CommandResult,
    Outcome,
    Receipt,
    canonical_hash,
)
from zaevis.domain.core import Scope
from zaevis.domain.evidence import (
    Artifact,
    ArtifactVersion,
    Event,
    SourceRef,
    SourceStatus,
    SourceTarget,
)
from zaevis.infrastructure.backup import verify_collector_database
from zaevis.infrastructure.collector_auth import (
    Access,
    Authenticate,
    Right,
    Session,
    load,
    owner,
)
from zaevis.infrastructure.collector_history import OP, request
from zaevis.infrastructure.collector_input import (
    Fault,
    Input,
    envelope,
    screen,
    selection,
)
from zaevis.infrastructure.command import collector_lookup, collector_record
from zaevis.infrastructure.current_evidence import check_bytes
from zaevis.infrastructure.evidence import SQLiteEvidenceRepository
from zaevis.infrastructure.managed_files import MANAGED_PREFIX, ManagedFiles
from zaevis.infrastructure.settings import require_runtime_database
from zaevis.infrastructure.sqlite import transaction
from zaevis.ports import collector as c
from zaevis.ports.collector_job import Receipt as Proof
from zaevis.ports.collector_job import replay_key
from zaevis.ports.work import WorkAccess

APPLY: tuple[Right, ...] = ("submit", "read", "approve", "retention")


@dataclass(frozen=True)
class Preview:
    token: UUID = field(repr=False)
    plan_hash: str
    disposition: str
    start: int
    end: int
    digest: str
    text: str = field(repr=False)


@dataclass(frozen=True)
class Applied:
    receipt: Receipt
    disposition: str
    proof: Proof


@dataclass(frozen=True, repr=False)
class Pending:
    data: c.Envelope
    plan: c.Plan
    access: Access
    approval: c.Approval | None = None
    seal: str = ""

    def fingerprint(self) -> str:
        return canonical_hash(
            (
                self.data.fingerprint(),
                self.plan.fingerprint(),
                self.access.producer_revision,
                self.approval.fingerprint() if self.approval else None,
            )
        )

    def sealed(self) -> "Pending":
        return replace(self, seal=self.fingerprint())


def scope(target: c.Target) -> Scope:
    return Scope(target.workspace, target.project)


def validate(stage: Pending, access: Access, now: datetime) -> None:
    c.unavailable(stage.access == access and stage.seal == stage.fingerprint())
    plan = c.Plan.model_validate(stage.plan)
    data = c.Envelope.model_validate(stage.data)
    plan.bind(data)
    c.unavailable(plan.stage.received_at <= now < plan.stage.expires_at)
    if stage.approval:
        current = c.Current(
            submitter=access.principal,
            reviewer=access.principal,
            now=now,
            policy_revision=access.policy,
            redaction_revision=access.redaction,
            source_active=True,
            operational=True,
            input_digest=data.fingerprint(),
        )
        c.Approval.model_validate(stage.approval).check_current(plan, data, current)


def resolve(
    db: sqlite3.Connection,
    path: Path,
    session: Session,
    plan: c.Plan,
    data: c.Envelope,
    now: datetime,
) -> CommandResult | None:
    item = plan.selections[0]
    source = "collector:" + str(data.source_instance)
    row = db.execute(
        """SELECT effect,event,version,artifact,media FROM collector_effect WHERE producer=? AND identity=?""",
        (str(data.source_instance), item.identity),
    ).fetchone()
    if not row:
        if db.execute(
            """SELECT 1 FROM event e LEFT JOIN collector_effect f ON f.event=e.id
            WHERE lower(trim(e.source_instance,char(9)||char(10)||char(13)||' '))=?
            AND e.workspace_id=? AND f.event IS NULL""",
            (source, str(plan.target.workspace)),
        ).fetchone():
            raise Fault("CONFLICT")
        return None
    effect, event, version, artifact, media = row
    if effect != plan.item_key(item) or media != data.media_type:
        raise Fault("CONFLICT")
    repo = SQLiteEvidenceRepository(path, connection=db)
    target = scope(plan.target)
    refs = (
        SourceTarget(event_id=UUID(event)),
        SourceTarget(artifact_version_id=UUID(version)),
    )
    for ref in refs:
        c.unavailable(repo.current_status(ref, target) == SourceStatus.ACTIVE)
    if plan.retention == "original":
        repo.verify_current(
            target, refs, WorkAccess(session.actor, session.grants, now)
        )
    else:
        check_bytes(
            path.parent,
            MANAGED_PREFIX + item.selected_digest,
            item.selected_digest,
            refs[0],
        )
    return CommandResult(
        UUID(event),
        Outcome.REPLAYED,
        result_ref=UUID(version),
        aggregate_id=UUID(artifact),
    )


def lookup(
    db: sqlite3.Connection, session: Session, target: c.Target, key: str
) -> Applied | None:
    r = collector_lookup(db, session.actor, scope(target), key)
    if not r:
        return None
    row = db.execute(
        """SELECT a.disposition,b.id,b.command,b.plan_hash,b.receipt,a.selected_effect
        FROM collector_apply_result a JOIN collector_apply_result b ON b.receipt=coalesce(a.origin,a.receipt)
        WHERE a.receipt=?""",
        (str(r.id),),
    ).fetchone()
    if row is None:
        raise Fault("UNCERTAIN")
    status, job, command, plan, receipt, effect = row
    return Applied(
        r,
        status,
        Proof(
            id=UUID(receipt),
            effect=effect,
            operation="skip" if status == "skipped" else "collect",
            job=UUID(job),
            command=command,
            plan_hash=plan,
        ),
    )


def stamp(now: datetime) -> str:
    return now.isoformat(timespec="microseconds")


class Collector:
    def __init__(
        self,
        path: Path,
        authenticate: Authenticate,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        checkpoint: Callable[[str], None] = lambda _: None,
    ):
        self.path = path.absolute()
        self.authenticate = authenticate
        self.clock = clock
        self.checkpoint = checkpoint
        self._lock = RLock()
        self._pending: dict[UUID, Pending] = {}

    @contextmanager
    def _boundary(self) -> Generator[None]:
        with self._lock:
            try:
                require_runtime_database(self.path)
                now = c.utc(self.clock())
                self._pending = {
                    k: v
                    for k, v in self._pending.items()
                    if now < v.plan.stage.expires_at
                }
                yield
            except Fault:
                raise
            except (TypeError, ValueError, UnicodeError):
                raise Fault("INVALID") from None
            except Exception:  # noqa: BLE001 - sanitize adapter exceptions
                raise Fault("UNAVAILABLE") from None

    def _access(
        self,
        db: sqlite3.Connection,
        target: c.Target,
        producer: UUID | None,
        rights: tuple[Right, ...],
    ) -> tuple[Session, Access, datetime]:
        require_runtime_database(self.path)
        session = self.authenticate()
        now = c.utc(self.clock())
        return (
            session,
            load(db, session, c.Target.model_validate(target), producer, now, rights),
            now,
        )

    def _get(
        self,
        db: sqlite3.Connection,
        target: c.Target,
        token: UUID,
        rights: tuple[Right, ...],
    ) -> tuple[Session, Pending, datetime]:
        stage = self._pending.get(token)
        if (
            not stage
            or stage.plan.stage.token != token
            or stage.plan.target != target
            or self.authenticate().actor.id != stage.plan.reviewer.actor
        ):
            raise PermissionError
        try:
            session, access, now = self._access(
                db, target, stage.data.source_instance, ()
            )
            validate(stage, access, now)
        except Exception:
            self._pending.pop(token, None)
            raise
        c.unavailable(set(rights) <= set(access.principal.rights))
        return session, stage, now

    def prepare(
        self,
        target: c.Target,
        producer: UUID,
        inputs: tuple[Input, ...],
        *,
        start: int = 0,
        end: int | None = None,
        retention: c.Retention = "original",
        source_digest: str | None = None,
        version: str = "1",
        exclude: bool = False,
    ) -> Preview:
        with self._boundary(), transaction(self.path) as db:
            c.unavailable(type(producer) is UUID)
            session, access, now = self._access(db, target, producer, APPLY)
            verify_collector_database(db)
            if (
                len(self._pending) >= 16
                or sum(
                    v.plan.reviewer.actor == session.actor.id
                    for v in self._pending.values()
                )
                >= 4
            ):
                raise Fault("LIMIT")
            data = envelope(
                target, producer, inputs, start, end, retention, source_digest, version
            )
            item = data.items[0]
            loc, part = selection(data)
            principal = access.principal
            stage = c.Stage(
                version="collector.v1",
                token=uuid4(),
                submitter=principal,
                received_at=now,
                expires_at=now + timedelta(hours=1),
                input_digest=data.fingerprint(),
                policy_revision=access.policy,
                redaction_revision=access.redaction,
            )
            choice = c.Selection(
                index=0,
                identity=data.identity(item),
                item_digest=item.fingerprint(),
                selected_digest=loc.digest,
                disposition="collect",
                assurance="unverified" if retention == "original" else "report-only",
            )

            def build(s: c.Selection) -> c.Plan:
                return c.Plan(
                    version="collector.v1",
                    stage=stage,
                    target=target,
                    reviewer=principal,
                    retention=retention,
                    processor="local-text-v1",
                    max_bytes=len(part),
                    max_cost_micros=0,
                    network=False,
                    selections=(s,),
                )

            prior = resolve(db, self.path, session, build(choice), data, now)
            c.require(type(exclude) is bool)
            choice = c.Selection.model_validate(
                {
                    **choice.model_dump(),
                    "disposition": "excluded"
                    if exclude
                    else "duplicate"
                    if prior
                    else "collect",
                }
            )
            plan = build(choice)
            pending = Pending(data, plan, access).sealed()
            _, final, at = self._access(db, target, producer, APPLY)
            validate(pending, final, at)
            self._pending[stage.token] = pending
            return Preview(
                stage.token,
                plan.fingerprint(),
                choice.disposition,
                start,
                loc.end,
                loc.digest,
                screen(part),
            )

    def approve(
        self,
        target: c.Target,
        token: UUID,
        plan_hash: str,
        key: str,
        *,
        consent: bool,
        sensitive_reviewed: bool,
    ) -> None:
        with self._boundary(), transaction(self.path) as db:
            _, pending, now = self._get(db, target, token, APPLY)
            c.require(sensitive_reviewed is True and pending.approval is None)
            plan = pending.plan
            screen(key.encode())
            approval = c.Approval(
                version="collector.v1",
                plan_hash=plan_hash,
                reviewer=plan.reviewer,
                consent_at=now,
                expires_at=plan.stage.expires_at,
                request_key=key,
                consent=consent,
            )
            approved = replace(pending, approval=approval).sealed()
            validate(approved, pending.access, now)
            self._pending[token] = approved

    def cancel(self, target: c.Target, token: UUID) -> None:
        with self._boundary(), transaction(self.path) as db:
            self._get(db, target, token, ("cancel",))
            del self._pending[token]

    def receipt(self, target: c.Target, key: str) -> Applied:
        with self._boundary(), transaction(self.path) as db:
            session, access, _ = self._access(db, target, None, ("read",))
            verify_collector_database(db)
            result = lookup(db, session, target, key)
            if not result or self._access(db, target, None, ("read",))[1] != access:
                raise PermissionError
            return result

    def apply(self, target: c.Target, token: UUID, plan_hash: str, key: str) -> Applied:
        with self._boundary():
            with transaction(self.path) as db:
                try:
                    session, access, _ = self._access(db, target, None, ("read",))
                except PermissionError:
                    stale = self._pending.get(token)
                    if (
                        stale
                        and stale.plan.target == target
                        and stale.plan.reviewer.actor == self.authenticate().actor.id
                    ):
                        self._pending.pop(token, None)
                    raise
                verify_collector_database(db)
                prior = lookup(db, session, target, key)
                if prior:
                    if (
                        request(plan_hash, prior.proof.effect)
                        != prior.receipt.envelope.request_hash
                    ):
                        raise Fault("CONFLICT")
                    c.unavailable(
                        self._access(db, target, None, ("read",))[1] == access
                    )
                    return prior
                session, pending, now = self._get(db, target, token, APPLY)
                approval = pending.approval
                if (
                    not approval
                    or approval.plan_hash != plan_hash
                    or approval.request_key != key
                ):
                    raise PermissionError
                self._write(db, session, pending, approval, now)
                self.checkpoint("before_commit")
                verify_collector_database(db)
                if pending.plan.selections[0].disposition != "excluded":
                    c.unavailable(
                        resolve(
                            db,
                            self.path,
                            session,
                            pending.plan,
                            pending.data,
                            self.clock(),
                        )
                        is not None
                    )
                self._get(db, target, token, APPLY)
            self._pending.pop(token, None)
            try:
                self.checkpoint("committed")
                return self.receipt(target, key)
            except Exception:  # noqa: BLE001 - sanitize adapter exceptions
                raise Fault("UNCERTAIN") from None

    def _write(
        self,
        db: sqlite3.Connection,
        session: Session,
        pending: Pending,
        approval: c.Approval,
        now: datetime,
    ) -> None:
        data, plan = pending.data, pending.plan
        s = plan.selections[0]
        effect = plan.item_key(s)
        loc, part = selection(data)
        item = data.items[0]
        prior = resolve(db, self.path, session, plan, data, now)
        ws, project, actor = owner(plan.target, session.actor.id)
        producer = str(data.source_instance)
        apply_id = uuid4()
        target = scope(plan.target)
        if s.disposition == "excluded":
            result = CommandResult(apply_id, Outcome.REPLAYED)
            status = "skipped"
        elif prior and s.disposition == "duplicate":
            result = prior
            status = "replayed"
        elif not prior and s.disposition == "collect":
            status = "collect"
            self.checkpoint("before_publish")
            self._get(db, plan.target, plan.stage.token, APPLY)
            ref = ManagedFiles(self.path.parent).publish(
                BytesIO(part), loc.digest, expected_size=len(part)
            )
            self.checkpoint("published")
            repo = SQLiteEvidenceRepository(self.path, connection=db)
            event = Event(
                uuid4(),
                target,
                "collector:" + producer,
                s.identity,
                "collector.received.v1",
                plan.stage.received_at,
                now,
                ref,
                loc.digest,
                None if plan.retention == "original" else "collector:protected",
            )
            c.require(repo.ingest_event(event) == event)
            artifact = Artifact(uuid4(), target)
            repo.create_artifact(artifact)
            version = ArtifactVersion(
                uuid4(),
                artifact.id,
                loc.digest,
                data.media_type,
                ref,
                (SourceRef("whole", loc.digest, event_id=event.id),),
            )
            repo.append_version(version, target)
            result = CommandResult(
                event.id, result_ref=version.id, aggregate_id=artifact.id
            )
        else:
            raise Fault("CONFLICT")
        cmd = CommandEnvelope(
            approval.request_key, target, OP, request(approval.plan_hash, effect)
        )
        receipt = Receipt(uuid4(), session.actor.id, cmd, result, now)
        collector_record(db, receipt)
        rid = str(receipt.id)
        origin = None
        if status == "collect":
            origin = rid
            metadata = (
                effect,
                ws,
                project,
                producer,
                actor,
                s.identity,
                s.item_digest,
                item.digest,
                loc.digest,
                loc.start,
                loc.end,
                data.media_type,
                plan.processor,
                plan.retention,
                s.assurance,
                item.source_version,
                None,
                item.source_digest,
                pending.access.policy,
                pending.access.redaction,
                str(result.target_id),
                str(result.aggregate_id),
                str(result.result_ref),
                rid,
            )
            db.execute(
                "INSERT INTO collector_effect VALUES("
                + ",".join("?" for _ in range(26))
                + ")",
                (*metadata, canonical_hash((*metadata, str(apply_id))), str(apply_id)),
            )
        elif status == "replayed":
            origin = db.execute(
                "SELECT origin FROM collector_effect WHERE effect=?", (effect,)
            ).fetchone()[0]
        record = (
            str(apply_id),
            rid,
            ws,
            project,
            producer,
            actor,
            actor,
            replay_key(plan, approval),
            approval.plan_hash,
            cmd.request_hash,
            stamp(approval.consent_at),
            stamp(approval.expires_at),
            plan.reviewer.generation,
            plan.reviewer.grants_revision,
            pending.access.producer_revision,
            pending.access.policy,
            pending.access.redaction,
            effect,
            s.identity,
            status,
            effect if origin else None,
            origin,
        )
        db.execute(
            "INSERT INTO collector_apply_result VALUES("
            + ",".join("?" for _ in range(23))
            + ")",
            (*record, canonical_hash(record)),
        )
