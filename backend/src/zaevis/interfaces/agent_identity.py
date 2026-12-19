"""Managed profiles. Internal identity checks only, never a grant or transport."""

import os
import re
import secrets
import sqlite3
from collections.abc import Generator, Mapping
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

from zaevis.domain.core import Actor, ActorKind
from zaevis.interfaces.agent_secrets import (
    ClientSecrets,
    IdentityDenied,
    Secret,
    check,
    directory,
    private_file,
)
from zaevis.interfaces.local_auth import LocalIdentities

_SCHEMA = """
CREATE TABLE profiles (
 profile TEXT PRIMARY KEY, actor TEXT NOT NULL UNIQUE, workspace TEXT NOT NULL,
 generation INTEGER NOT NULL CHECK(generation > 0),
 state TEXT NOT NULL, digest TEXT UNIQUE,
 CHECK ((state='ACTIVE' AND digest IS NOT NULL AND length(digest)=64)
     OR (state='REVOKED' AND digest IS NULL))
) STRICT
"""
_DB = "profiles.sqlite3"


@dataclass(frozen=True, slots=True)
class Profile:
    id: UUID
    actor: Actor
    generation: int
    active: bool


@dataclass(frozen=True, slots=True)
class Evidence:
    profile: Profile
    digest: str = field(repr=False)


def _digest(secret: Secret) -> str:
    check(32 <= len(secret.value) <= 512 and secret.value.isascii())
    return sha256(secret.value.encode("ascii")).hexdigest()


class AgentIdentities:
    def __init__(
        self, server: Path, client: ClientSecrets, local: LocalIdentities, managers: Mapping[UUID, UUID]
    ) -> None:
        self._server = server
        self._client = client
        self._local = local
        self._managers = dict(managers)

    @contextmanager
    def _transaction(self, *, create: bool = False) -> Generator[sqlite3.Connection]:
        try:
            with directory(self._server) as parent:
                if create:
                    os.close(os.open(_DB, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=parent))
                for name in os.listdir(parent):
                    with suppress(FileNotFoundError):  # concurrent journal cleanup
                        private_file(os.stat(name, dir_fd=parent, follow_symlinks=False))
                    check(name in {_DB, _DB + "-journal"})
                path = self._server / _DB
                private_file(path.lstat())
                with closing(
                    sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, isolation_level=None)
                ) as db:
                    db.row_factory = sqlite3.Row
                    db.execute("BEGIN IMMEDIATE")
                    with db:
                        yield db
                return
        except (OSError, sqlite3.Error, ValueError):
            pass
        raise IdentityDenied()

    def initialize(self) -> None:
        """Explicit provisioning only. A missing registry never triggers re-enrollment."""
        with self._transaction(create=True) as db:
            db.execute(_SCHEMA)

    def _manage(self, db: sqlite3.Connection, workspace: UUID, user: Secret) -> None:
        check(not user.value.startswith("zae_agent_"))
        digest = _digest(user)
        check(db.execute("SELECT 1 FROM profiles WHERE digest=?", (digest,)).fetchone() is None)
        actor = self._local.authenticate(user.value)
        if (
            actor is None
            or actor.kind != ActorKind.USER
            or actor.workspace_id != workspace
            or self._managers.get(workspace) != actor.id
        ):
            raise IdentityDenied()

    @staticmethod
    def _get(db: sqlite3.Connection, workspace: UUID, profile: UUID) -> tuple[Profile, str | None]:
        row = db.execute(
            "SELECT * FROM profiles WHERE profile=? AND workspace=?", (profile.hex, workspace.hex)
        ).fetchone()
        if row is None:
            raise IdentityDenied()
        actor = Actor(UUID(hex=row["actor"]), workspace, ActorKind.AGENT)
        active = row["state"] == "ACTIVE"
        check(row["generation"] > 0 and (active or row["state"] == "REVOKED"))
        return Profile(profile, actor, row["generation"], active), row["digest"]

    def inspect(self, user: Secret, workspace: UUID, profile: UUID) -> Profile:
        with self._transaction() as db:
            self._manage(db, workspace, user)
            return self._get(db, workspace, profile)[0]

    def _issue(self, db: sqlite3.Connection, profile: Profile) -> None:
        check(not os.path.samefile(self._server, self._client.root))
        token = Secret("zae_agent_" + secrets.token_urlsafe(32))
        digest = _digest(token)
        check(not self._local.conflicts(profile.actor.id, digest))
        db.execute(
            """INSERT INTO profiles VALUES (?,?,?,?,'ACTIVE',?)
          ON CONFLICT(profile) DO UPDATE SET generation=excluded.generation,digest=excluded.digest
          WHERE profiles.state='ACTIVE' AND profiles.generation=excluded.generation-1
          AND profiles.actor=excluded.actor AND profiles.workspace=excluded.workspace""",
            (
                profile.id.hex,
                profile.actor.id.hex,
                profile.actor.workspace_id.hex,
                profile.generation,
                digest,
            ),
        )
        check(db.total_changes == 1)
        try:
            if profile.generation > 1:
                # A previous crash can leave an uncommitted next generation.
                self._client.discard(profile.id, profile.generation)
            self._client.save(profile.id, profile.generation, token)
            check(secrets.compare_digest(_digest(self._client.read(profile.id, profile.generation)), digest))
            return
        except (OSError, ValueError, IdentityDenied):
            # Strip storage errors before crossing the generator context manager.
            pass
        raise IdentityDenied()

    def register(self, user: Secret, workspace: UUID) -> Profile:
        with self._transaction() as db:
            self._manage(db, workspace, user)
            profile = Profile(uuid4(), Actor(uuid4(), workspace, ActorKind.AGENT), 1, True)
            self._issue(db, profile)
        return profile

    def rotate(self, user: Secret, workspace: UUID, profile: UUID, expected: int) -> Profile:
        return self._change(user, workspace, profile, expected, True)

    def revoke(self, user: Secret, workspace: UUID, profile: UUID, expected: int) -> Profile:
        return self._change(user, workspace, profile, expected, False)

    def _change(self, user: Secret, workspace: UUID, profile: UUID, expected: int, active: bool) -> Profile:
        with self._transaction() as db:
            self._manage(db, workspace, user)
            old, _ = self._get(db, workspace, profile)
            if not active and not old.active:
                return old
            check(old.active and type(expected) is int and old.generation == expected)
            new = Profile(profile, old.actor, expected + 1, active)
            if active:
                self._issue(db, new)
            else:
                db.execute(
                    "UPDATE profiles SET generation=?,state='REVOKED',digest=NULL WHERE profile=?",
                    (new.generation, profile.hex),
                )
        # A cleanup failure must never undo revocation or report a failed commit.
        with suppress(OSError, IdentityDenied):
            self._client.discard(profile, expected)
        return new

    def authenticate(self, workspace: UUID, profile: UUID, secret: Secret) -> Evidence:
        check(re.fullmatch(r"zae_agent_[A-Za-z0-9_-]{43}", secret.value) is not None)
        with self._transaction() as db:
            current, digest = self._get(db, workspace, profile)
            check(current.active and digest is not None and secrets.compare_digest(digest, _digest(secret)))
            check(not self._local.conflicts(current.actor.id, _digest(secret)))
            return Evidence(current, _digest(secret))

    @contextmanager
    def require_current(self, evidence: Evidence) -> Generator[Actor]:
        """Enter after taking the domain writer lock. Commit before exiting."""
        caller_error: Exception | None = None
        profile = evidence.profile
        with self._transaction() as db:
            current, digest = self._get(db, profile.actor.workspace_id, profile.id)
            check(
                current.active
                and profile == current
                and digest is not None
                and secrets.compare_digest(digest, evidence.digest)
            )
            check(not self._local.conflicts(current.actor.id, evidence.digest))
            # This guard only reads the registry. Release its lock before
            # propagating domain errors outside registry error translation.
            try:
                yield current.actor
            except (OSError, sqlite3.Error, ValueError) as exc:
                caller_error = exc
        if caller_error is not None:
            raise caller_error
