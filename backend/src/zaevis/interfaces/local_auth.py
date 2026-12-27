"""Private, explicitly configured local identities and current grants."""

import hashlib
import os
import re
import sqlite3
import stat
from pathlib import Path
from typing import Protocol
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, TypeAdapter

from zaevis.domain.core import Action, Actor, ActorKind, Grant, Scope


class PrincipalDirectory(Protocol):
    def check_ready(self) -> None: ...
    def authenticate(self, credential: str) -> Actor | None: ...
    def resolve(self, workspace_id: UUID, actor_id: UUID) -> Actor | None: ...


class _Config(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class GrantConfig(_Config):
    action: Action
    project_id: UUID | None = None
    task_id: UUID | None = None
    expires_at: AwareDatetime | None = None
    revoked_at: AwareDatetime | None = None


class IdentityConfig(_Config):
    token_sha256: str
    actor_id: UUID
    workspace_id: UUID
    kind: ActorKind
    grants: tuple[GrantConfig, ...]


class LocalIdentities:
    """Reload the operator-owned file to reflect revocation without process restart."""

    def __init__(self, path: Path) -> None:
        self._path = path.absolute()
        self._load()

    def _load(self) -> tuple[IdentityConfig, ...]:
        info = self._path.lstat()
        if not stat.S_ISREG(info.st_mode) or self._path.resolve() != self._path:
            raise PermissionError("identity configuration must be a private regular file")
        if os.name == "posix" and info.st_mode & 0o077:
            raise PermissionError("identity configuration must have mode 0600 or stricter")
        data = TypeAdapter(tuple[IdentityConfig, ...]).validate_json(self._path.read_bytes())
        if any(re.fullmatch("[0-9a-f]{64}", entry.token_sha256) is None for entry in data):
            raise ValueError("invalid local identity token digest")
        if (len({entry.token_sha256 for entry in data}) != len(data)
                or len({entry.actor_id for entry in data}) != len(data)):
            raise ValueError("duplicate local identity")
        for entry in data:
            self._grants(entry)
        return data

    @staticmethod
    def _actor(entry: IdentityConfig) -> Actor:
        return Actor(entry.actor_id, entry.workspace_id, entry.kind)

    @staticmethod
    def _grants(entry: IdentityConfig) -> tuple[Grant, ...]:
        return tuple(Grant(entry.actor_id, Scope(entry.workspace_id, grant.project_id, grant.task_id),
                           grant.action, grant.expires_at, grant.revoked_at) for grant in entry.grants)

    def conflicts(self, actor_id: UUID, digest: str) -> bool:
        return any(entry.actor_id == actor_id or entry.token_sha256 == digest for entry in self._load())

    def check_ready(self) -> None:
        self._load()

    def authenticate(self, credential: str) -> Actor | None:
        identity = self.authenticate_with_grants(credential)
        return identity[0] if identity else None

    def authenticate_with_grants(self, credential: str) -> tuple[Actor, tuple[Grant, ...]] | None:
        """Read the credential and its permissions from one configuration snapshot."""
        if not 32 <= len(credential) <= 512 or not credential.isascii():
            return None
        digest = hashlib.sha256(credential.encode("ascii")).hexdigest()
        for entry in self._load():
            if entry.token_sha256 == digest:
                return self._actor(entry), self._grants(entry)
        return None

    def resolve(self, workspace_id: UUID, actor_id: UUID) -> Actor | None:
        for entry in self._load():
            if entry.workspace_id == workspace_id and entry.actor_id == actor_id:
                return self._actor(entry)
        return None

    def grants(self, _: sqlite3.Connection, actor: Actor) -> tuple[Grant, ...]:
        for entry in self._load():
            if self._actor(entry) == actor:
                return self._grants(entry)
        return ()
