"""Operator-only provisioning and intersection with a synchronized local USER session."""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from zaevis.domain.command import canonical_hash
from zaevis.domain.core import Action, Actor, ActorKind, Grant, Scope, authorize
from zaevis.infrastructure.settings import require_runtime_database
from zaevis.infrastructure.sqlite import transaction
from zaevis.ports.collector import Principal, Target, unavailable, utc

type Right = Literal["submit", "approve", "cancel", "retention", "read"]
RIGHTS: tuple[Right, ...] = ("submit", "approve", "cancel", "retention", "read")


@dataclass(frozen=True)
class Session:
    actor: Actor
    grants: tuple[Grant, ...]
    # Opaque issuer generation, never credential material.
    epoch: UUID

    def snapshot(self) -> str:
        return canonical_hash(
            (self.actor, self.epoch, sorted(map(canonical_hash, self.grants)))
        )


type Authenticate = Callable[[], Session]


def owner(target: Target, actor: UUID) -> tuple[str, str, str]:
    return str(target.workspace), str(target.project), str(actor)


class Operator:
    def __init__(self, path: Path):
        self.path = path

    def grant(
        self,
        target: Target,
        session: Session,
        rights: tuple[Right, ...],
        expiry: datetime,
        *,
        expected: int = 0,
        active: bool = True,
    ) -> None:
        require_runtime_database(self.path)
        unavailable(
            session.actor.kind is ActorKind.USER
            and session.actor.workspace_id == target.workspace
            and len(set(rights)) == len(rights)
        )
        key = owner(target, session.actor.id)
        values = (
            sum(1 << RIGHTS.index(r) for r in rights),
            active,
            utc(expiry).isoformat(),
            session.snapshot(),
        )
        with transaction(self.path) as db:
            if expected == 0:
                db.execute(
                    "INSERT INTO collector_authority VALUES(?,?,?,1,1,?,?,?,?)",
                    (*key, *values),
                )
            else:
                unavailable(
                    db.execute(
                        """UPDATE collector_authority SET generation=generation+1,revision=revision+1,
                    rights=?,active=?,expiry=?,snapshot=? WHERE workspace_id=? AND project_id=? AND actor=? AND revision=?""",
                        (*values, *key, expected),
                    ).rowcount
                    == 1
                )

    def policy(self, target: Target, *, expected: int = 0, redaction: int = 1) -> None:
        require_runtime_database(self.path)
        key = str(target.workspace), str(target.project)
        with transaction(self.path) as db:
            if expected == 0:
                db.execute(
                    "INSERT INTO collector_policy VALUES(?,?,1,?,'local-text-v1')",
                    (*key, redaction),
                )
            else:
                unavailable(
                    db.execute(
                        "UPDATE collector_policy SET revision=revision+1,redaction=? WHERE workspace_id=? AND project_id=? AND revision=?",
                        (redaction, *key, expected),
                    ).rowcount
                    == 1
                )

    def issue(self, target: Target, actor: UUID) -> UUID:
        require_runtime_database(self.path)
        producer = uuid4()
        with transaction(self.path) as db:
            db.execute(
                "INSERT INTO collector_producer VALUES(?,?,?,?,'local-manual',1,1)",
                (str(producer), *owner(target, actor)),
            )
        return producer

    def activate(self, producer: UUID, active: bool, *, expected: int) -> None:
        require_runtime_database(self.path)
        with transaction(self.path) as db:
            unavailable(
                db.execute(
                    "UPDATE collector_producer SET revision=revision+1,active=? WHERE producer=? AND revision=?",
                    (active, str(producer), expected),
                ).rowcount
                == 1
            )


@dataclass(frozen=True)
class Access:
    principal: Principal
    policy: int
    redaction: int
    producer_revision: int


def load(
    db: sqlite3.Connection,
    session: Session,
    target: Target,
    producer: UUID | None,
    now: datetime,
    rights: tuple[Right, ...],
) -> Access:
    actor = session.actor
    unavailable(actor.kind is ActorKind.USER)
    for scope in (Scope(target.workspace), Scope(target.workspace, target.project)):
        authorize(
            actor,
            tuple(g for g in session.grants if g.scope == scope),
            Action.READ,
            scope,
            now,
        )
    key = owner(target, actor.id)
    row = db.execute(
        """SELECT a.generation,a.revision,a.rights,a.expiry,a.snapshot,p.revision,p.redaction
        FROM collector_authority a JOIN collector_policy p USING(workspace_id,project_id)
        WHERE workspace_id=? AND project_id=? AND actor=? AND a.active=1""",
        key,
    ).fetchone()
    if row is None:
        raise PermissionError
    generation, revision, mask, expiry, snapshot, policy, redaction = row
    unavailable(now < datetime.fromisoformat(expiry) and snapshot == session.snapshot())
    principal = Principal(
        actor=actor.id,
        generation=generation,
        role="user",
        target=target,
        grants_revision=revision,
        ancestors_read=True,
        rights=tuple(r for i, r in enumerate(RIGHTS) if mask & (1 << i)),
    )
    unavailable(set(rights) <= set(principal.rights))
    version = 0
    if producer is not None:
        source = db.execute(
            """SELECT revision FROM collector_producer WHERE workspace_id=? AND project_id=? AND actor=? AND producer=? AND active=1""",
            (*key, str(producer)),
        ).fetchone()
        if source is None:
            raise PermissionError
        version = source[0]
    return Access(principal, policy, redaction, version)
