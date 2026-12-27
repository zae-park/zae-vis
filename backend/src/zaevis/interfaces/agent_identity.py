"""Managed profiles. Internal identity checks only, never a grant or transport."""

import os
import re
import secrets
import sqlite3
from collections.abc import Callable, Generator, Mapping
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

from zaevis.domain.core import Action, Actor, ActorKind, Grant, Scope
from zaevis.domain.task_access import Permissions, TaskAction, TaskGrant
from zaevis.infrastructure.evidence import check_scope_parent
from zaevis.infrastructure.settings import require_runtime_database
from zaevis.infrastructure.sqlite import transaction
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


# Resolve a registered profile or a stored actor on the already locked connection.
type PeerLookup = Callable[[UUID, bool], tuple[Actor, Permissions]]


class RegistryBusy(IdentityDenied):
    """Preserve legacy denial while allowing 1.2 to distinguish contention."""


class AgentIdentities:
    def __init__(
        self, server: Path, client: ClientSecrets, local: LocalIdentities, managers: Mapping[UUID, UUID]
    ) -> None:
        self._server = server
        self._client = client
        self._local = local
        self._managers = dict(managers)
        self._approvals: dict[UUID, tuple[int, Path, Profile, Permissions]] = {}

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
        except sqlite3.OperationalError as exc:
            if getattr(exc, "sqlite_errorcode", 0) & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise RegistryBusy() from None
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

    @property
    def management_enabled(self) -> bool:
        return bool(self._managers)

    def connections(self, user: Secret, workspace: UUID) -> list[tuple[Profile, tuple[Grant, ...]]]:
        with self._transaction() as db:
            self._manage(db, workspace, user)
            profiles = [
                self._get(db, workspace, UUID(row[0]))[0]
                for row in db.execute(
                    "SELECT profile FROM profiles WHERE workspace=? ORDER BY rowid DESC", (workspace.hex,)
                )
            ]
            return [(p, self._grants(db, p) if p.active else ()) for p in profiles]

    def managed_permissions(
        self, user: Secret, workspace: UUID, path: Path,
    ) -> list[tuple[Profile, Permissions, bool]]:
        """Return a consistent manager view, including process-local approval."""
        with self._transaction() as db:
            self._manage(db, workspace, user)
            result: list[tuple[Profile, Permissions, bool]] = []
            for row in db.execute("SELECT profile FROM profiles WHERE workspace=? ORDER BY rowid DESC",
                                  (workspace.hex,)):
                profile, _ = self._get(db, workspace, UUID(row[0]))
                snapshot = self._manager_snapshot(db, user, profile) if profile.active else Permissions()
                approved = self._approvals.get(profile.id) == (os.getpid(), path.resolve(), profile, snapshot)
                result.append((profile, snapshot, approved))
            return result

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
            self._clear_tasks(db, profile)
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
        with self.access(evidence):
            yield evidence.profile.actor

    def replace_grants(
        self, user: Secret, profile: Profile, grants: tuple[Grant, ...],
        *, expected: tuple[Grant, ...] | None = None,
    ) -> None:
        actor = profile.actor
        with self._transaction() as db:
            self._manage(db, actor.workspace_id, user)
            current, _ = self._get(db, actor.workspace_id, profile.id)
            check(current.active and current == profile)
            check(not self._local.conflicts(actor.id, ""))
            if expected is not None and self._grants(db, profile) != expected:
                raise GrantConflict()
            if (grants or expected is not None) and self._tasks(db, profile):
                raise GrantConflict()
            if not grants:
                self._clear_tasks(db, profile.id)
            self._write_legacy(db, profile, grants)

    @staticmethod
    def _write_legacy(db: sqlite3.Connection, profile: Profile, grants: tuple[Grant, ...]) -> None:
        actor = profile.actor
        db.execute("""CREATE TABLE IF NOT EXISTS permissions(
              profile TEXT NOT NULL REFERENCES profiles(profile), project TEXT NOT NULL,
              task TEXT NOT NULL, action TEXT NOT NULL CHECK(action IN ('read','propose')),
              expiry TEXT, PRIMARY KEY(profile,project,task,action)) STRICT""")
        db.execute("DELETE FROM permissions WHERE profile=?", (profile.id.hex,))
        for g in grants:
            check(
                g.actor_id == actor.id
                and g.scope.workspace_id == actor.workspace_id
                and type(g.action) is Action and g.action in (Action.READ, Action.PROPOSE)
                and g.revoked_at is None
            )
            check(g.scope.task_id is None or g.action is Action.READ)
            check(g.expires_at is None or g.expires_at.utcoffset() is not None)
            db.execute(
                "INSERT INTO permissions VALUES(?,?,?,?,?)",
                (
                    profile.id.hex,
                    str(g.scope.project_id or ""),
                    str(g.scope.task_id or ""),
                    g.action,
                    g.expires_at.astimezone(UTC).isoformat() if g.expires_at else None,
                ),
            )
    @staticmethod
    def _grants(db: sqlite3.Connection, profile: Profile) -> tuple[Grant, ...]:
        if (
            db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='permissions'").fetchone()
            is None
        ):
            return ()
        actor = profile.actor
        grants: list[Grant] = []
        for row in db.execute(
            "SELECT * FROM permissions WHERE profile=? ORDER BY project,task,action", (profile.id.hex,)
        ):
            scope = Scope(
                actor.workspace_id,
                UUID(row["project"]) if row["project"] else None,
                UUID(row["task"]) if row["task"] else None,
            )
            action = Action(row["action"])
            check(action in (Action.READ, Action.PROPOSE))
            expiry = datetime.fromisoformat(row["expiry"]) if row["expiry"] is not None else None
            check(expiry is None or expiry.utcoffset() is not None)
            grants.append(Grant(actor.id, scope, action, expiry))
        return tuple(grants)

    @staticmethod
    def _has_tasks(db: sqlite3.Connection) -> bool:
        return db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='task_permissions'"
        ).fetchone() is not None

    def _clear_tasks(self, db: sqlite3.Connection, profile: UUID) -> None:
        if self._has_tasks(db):
            db.execute("DELETE FROM task_permissions WHERE profile=?", (profile.hex,))
        self._approvals.pop(profile, None)

    def _tasks(self, db: sqlite3.Connection, profile: Profile) -> tuple[TaskGrant, ...]:
        if not self._has_tasks(db):
            return ()
        return tuple(
            TaskGrant(
                profile.actor.id,
                Scope(profile.actor.workspace_id, UUID(row["project"]), UUID(row["task"])),
                TaskAction(row["action"]),
                datetime.fromisoformat(row["expiry"]) if row["expiry"] is not None else None,
            )
            for row in db.execute(
                "SELECT * FROM task_permissions WHERE profile=? ORDER BY project,task,action",
                (profile.id.hex,),
            )
        )

    def _snapshot(self, db: sqlite3.Connection, profile: Profile) -> Permissions:
        return Permissions(self._grants(db, profile), self._tasks(db, profile))

    def _manager_snapshot(self, db: sqlite3.Connection, user: Secret, profile: Profile) -> Permissions:
        workspace = profile.actor.workspace_id
        self._manage(db, workspace, user)
        current, _ = self._get(db, workspace, profile.id)
        check(current.active and current == profile and type(profile.generation) is int)
        check(not self._local.conflicts(current.actor.id, ""))
        return self._snapshot(db, current)

    def permission_snapshot(self, user: Secret, profile: Profile) -> Permissions:
        with self._transaction() as db:
            return self._manager_snapshot(db, user, profile)

    def replace_permissions(
        self, user: Secret, profile: Profile, grants: Permissions, *, expected: Permissions, path: Path,
    ) -> None:
        """Explicit full review on this server instance. Path comes from runtime config."""
        require_runtime_database(path)
        with transaction(path) as domain, self._transaction() as db:
            if self._manager_snapshot(db, user, profile) != expected:
                raise GrantConflict()
            for grant in (*grants.legacy, *grants.tasks):
                scope = grant.scope
                check(grant.actor_id == profile.actor.id and scope.workspace_id == profile.actor.workspace_id)
                check_scope_parent(domain, Scope(scope.workspace_id))
                check_scope_parent(domain, Scope(scope.workspace_id, scope.project_id))
                check_scope_parent(domain, scope)
            self._write_legacy(db, profile, grants.legacy)
            db.execute("""CREATE TABLE IF NOT EXISTS task_permissions(
              profile TEXT NOT NULL REFERENCES profiles(profile), project TEXT NOT NULL CHECK(project<>''),
              task TEXT NOT NULL CHECK(task<>''), action TEXT NOT NULL CHECK(action IN
              ('task_claim','task_update','task_checkpoint','task_offer','task_accept','task_end')),
              expiry TEXT, PRIMARY KEY(profile,project,task,action)) STRICT""")
            db.execute("DELETE FROM task_permissions WHERE profile=?", (profile.id.hex,))
            for task in grants.tasks:
                check(type(task) is TaskGrant and type(task.action) is TaskAction)
                check(task.expires_at is None or task.expires_at > datetime.now(UTC))
                db.execute("INSERT INTO task_permissions VALUES(?,?,?,?,?)", (
                    profile.id.hex, str(task.scope.project_id), str(task.scope.task_id), task.action,
                    task.expires_at.astimezone(UTC).isoformat() if task.expires_at else None,
                ))
            approved = self._snapshot(db, profile)
        # Old binaries cannot invalidate a durable approval. Never persist one.
        self._approvals[profile.id] = (os.getpid(), path.resolve(), profile, approved)

    def _approved(
        self, db: sqlite3.Connection, path: Path, current: Profile, *, capabilities: bool = False
    ) -> Permissions:
        snapshot = self._snapshot(db, current)
        approved = self._approvals.get(current.id) == (os.getpid(), path.resolve(), current, snapshot)
        if capabilities and not approved:
            return Permissions(legacy=snapshot.legacy)
        check(approved)
        return snapshot

    @contextmanager
    def _user_access(
        self, workspace: UUID, user: Secret,
    ) -> Generator[tuple[sqlite3.Connection, Actor, tuple[Grant, ...]]]:
        with self._transaction() as db:
            check(not user.value.startswith("zae_agent_"))
            identity = self._local.authenticate_with_grants(user.value)
            if identity is None:
                raise IdentityDenied()
            actor, grants = identity
            check(actor.kind is ActorKind.USER and actor.workspace_id == workspace)
            check(db.execute("SELECT 1 FROM profiles WHERE digest=? OR actor=?",
                             (_digest(user), actor.id.hex)).fetchone() is None)
            yield db, actor, grants

    @contextmanager
    def operations_access(
        self, path: Path, workspace: UUID, user: Secret,
    ) -> Generator[tuple[Actor, tuple[Grant, ...], PeerLookup]]:
        """USER observation only. Resolve both actors under the same registry pin."""
        with self._user_access(workspace, user) as (db, actor, grants):
            def peer(identity: UUID, by_actor: bool) -> tuple[Actor, Permissions]:
                check(by_actor and db.in_transaction)
                row = db.execute("SELECT profile FROM profiles WHERE actor=? AND workspace=?",
                                 (identity.hex, workspace.hex)).fetchone()
                if row is None:
                    raise IdentityDenied()
                profile, digest = self._get(db, workspace, UUID(row[0]))
                check(profile.active and digest is not None and not self._local.conflicts(identity, digest or ""))
                return profile.actor, self._approved(db, path, profile)
            yield actor, grants, peer

    @contextmanager
    def recovery_access(
        self, path: Path, workspace: UUID, user: Secret, target: UUID | None,
    ) -> Generator[tuple[Actor, tuple[Grant, ...], tuple[Actor, Permissions] | None]]:
        """Pin local USER and optional destination under the existing domain writer."""
        with self._user_access(workspace, user) as (db, actor, grants):
            destination = None
            if target is not None:
                # Replay depends on USER visibility, not a new assignment to the destination.
                with suppress(IdentityDenied):
                    current, digest = self._get(db, workspace, target)
                    check(current.active and digest is not None)
                    check(not self._local.conflicts(current.actor.id, digest or ""))
                    destination = (current.actor, self._approved(db, path, current))
            yield actor, grants, destination

    @contextmanager
    def task_access(
        self, path: Path, workspace: UUID, profile: UUID, generation: int, secret: Secret,
        *, read_only: bool = False, capabilities: bool = False,
    ) -> Generator[tuple[Actor, Permissions, PeerLookup]]:
        """Domain writer must already be held and commit before leaving this context."""
        check(re.fullmatch(r"zae_agent_[A-Za-z0-9_-]{43}", secret.value) is not None)
        with self._transaction() as db:
            current, digest = self._get(db, workspace, profile)
            check(current.active and type(generation) is int and generation == current.generation)
            check(digest is not None and secrets.compare_digest(digest, _digest(secret)))
            check(not self._local.conflicts(current.actor.id, _digest(secret)))
            def peer(identity: UUID, by_actor: bool) -> tuple[Actor, Permissions]:
                check(not read_only and not capabilities and db.in_transaction)
                if by_actor:
                    row = db.execute("SELECT profile FROM profiles WHERE actor=? AND workspace=?",
                                     (identity.hex, workspace.hex)).fetchone()
                    if row is None:
                        raise IdentityDenied()
                    identity = UUID(row[0])
                other, other_digest = self._get(db, workspace, identity)
                if not other.active or other_digest is None or other.actor.id == current.actor.id:
                    raise IdentityDenied()
                check(not self._local.conflicts(other.actor.id, other_digest))
                return other.actor, self._approved(db, path, other)

            if read_only:
                grants = Permissions(legacy=self._grants(db, current))
            else:
                grants = self._approved(db, path, current, capabilities=capabilities)
            yield current.actor, grants, peer

    @contextmanager
    def access(self, evidence: Evidence) -> Generator[tuple[Grant, ...]]:
        """Pin current identity and grants until the caller commits."""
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
            grants = self._grants(db, current)
            # This guard only reads the registry. Release its lock before
            # propagating domain errors outside registry error translation.
            try:
                yield grants
            except (OSError, sqlite3.Error, ValueError) as exc:
                caller_error = exc
        if caller_error is not None:
            raise caller_error



class GrantConflict(Exception):
    """An authenticated manager edited an outdated snapshot."""
