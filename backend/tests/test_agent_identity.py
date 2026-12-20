import json
import os
import sqlite3
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from uuid import UUID, uuid4

import pytest

from zaevis.domain.command import IdempotencyConflict
from zaevis.domain.core import ActorKind
from zaevis.interfaces.agent_identity import AgentIdentities, Profile
from zaevis.interfaces.agent_secrets import (
    ClientSecrets,
    IdentityDenied,
    Secret,
    directory,
)
from zaevis.interfaces.local_auth import LocalIdentities

W, X, OWNER, OTHER = uuid4(), uuid4(), uuid4(), uuid4()
USER = Secret("u" * 40)
SECOND = Secret("s" * 40)
AGENT = Secret("a" * 40)


def entry(token: Secret, actor: UUID, workspace: UUID, kind: str = "user") -> dict[str, object]:
    return {
        "token_sha256": sha256(token.value.encode()).hexdigest(),
        "actor_id": str(actor),
        "workspace_id": str(workspace),
        "kind": kind,
        "grants": [],
    }


@dataclass
class Rig:
    path: Path
    client: ClientSecrets
    auth: AgentIdentities

    def reopen(self) -> AgentIdentities:
        return AgentIdentities(
            self.path / "server", self.client, LocalIdentities(self.path / "users"), {W: OWNER, X: OTHER}
        )


@pytest.fixture
def rig() -> Generator[Rig]:
    if os.name != "posix":
        pytest.skip("POSIX secret storage")
    # Anchor in the trusted checkout, not an arbitrary shared temp parent.
    with TemporaryDirectory(dir=Path.cwd()) as base:
        root = Path(base).resolve()
        server = root / "server"
        server.mkdir(mode=0o700)
        client = ClientSecrets(root / "client")
        client.root.mkdir(mode=0o700)
        users = root / "users"
        users.write_text(
            json.dumps([entry(USER, OWNER, W), entry(SECOND, OTHER, X), entry(AGENT, uuid4(), W, "agent")])
        )
        users.chmod(0o600)
        auth = AgentIdentities(server, client, LocalIdentities(users), {W: OWNER, X: OTHER})
        auth.initialize()
        yield Rig(root, client, auth)


def test_unavailable_storage(tmp_path: Path) -> None:
    # Refuse an untrusted directory on POSIX and any unverified ACL on Windows.
    tmp_path.chmod(0o755)
    with pytest.raises(IdentityDenied), directory(tmp_path.resolve()):
        pytest.fail("unsafe directory opened")


def test_lifecycle(rig: Rig, caplog: pytest.LogCaptureFixture) -> None:
    auth = rig.auth
    p = auth.register(USER, W)
    q = auth.register(SECOND, X)
    assert p.id != q.id and p.actor.id != q.actor.id and p.actor.kind == ActorKind.AGENT
    key = rig.client.read(p.id, 1)
    proof = auth.authenticate(W, p.id, key)
    assert proof.profile == p
    with closing(sqlite3.connect(":memory:")) as db:
        assert not LocalIdentities(rig.path / "users").grants(db, p.actor)
    for workspace, profile, token in [
        (X, p.id, key),
        (W, q.id, key),
        (X, q.id, key),
        (W, p.id, USER),
        (W, p.id, rig.client.read(q.id, 1)),
    ]:
        with pytest.raises(IdentityDenied):
            auth.authenticate(workspace, profile, token)
    for invalid in [SECOND, AGENT, key, Secret("wrong")]:
        with pytest.raises(IdentityDenied):
            auth.register(invalid, W)
    assert key.value not in repr((key, proof, p)) + caplog.text
    assert key.value.encode() not in (rig.path / "server" / "profiles.sqlite3").read_bytes()
    new = auth.rotate(USER, W, p.id, 1)
    assert new.actor == p.actor and new.generation == 2
    with pytest.raises(IdentityDenied):
        auth.authenticate(W, p.id, key)
    with pytest.raises(IdentityDenied), auth.require_current(proof):
        pytest.fail()
    new_key = rig.client.read(p.id, 2)
    assert rig.reopen().authenticate(W, p.id, new_key).profile == new
    rig.client.root.chmod(0o755)
    revoked = auth.revoke(USER, W, p.id, 2)
    assert not revoked.active and auth.revoke(USER, W, p.id, 2) == revoked
    with pytest.raises(IdentityDenied):
        rig.reopen().authenticate(W, p.id, new_key)
    with pytest.raises(IdentityDenied):
        auth.rotate(USER, W, p.id, 3)
    rig.client.root.chmod(0o700)
    assert auth.register(USER, W).actor != p.actor


def test_admin_and_collision(rig: Rig) -> None:
    p = rig.auth.register(USER, W)
    key = rig.client.read(p.id, 1)
    users = rig.path / "users"
    for row in (entry(USER, OWNER, W, "agent"), entry(USER, uuid4(), W)):
        users.write_text(json.dumps([row]))
        with pytest.raises(IdentityDenied):
            rig.auth.revoke(USER, W, p.id, 1)
    for row in (entry(SECOND, p.actor.id, W), entry(key, uuid4(), X)):
        users.write_text(json.dumps([entry(USER, OWNER, W), row]))
        with pytest.raises(IdentityDenied):
            rig.auth.authenticate(W, p.id, key)
    users.write_text("[]")
    with pytest.raises(IdentityDenied):
        rig.auth.rotate(USER, W, p.id, 1)


def test_racing_rotations(rig: Rig) -> None:
    p = rig.auth.register(USER, W)
    barrier = Barrier(2)

    def rotate() -> Profile | None:
        auth = rig.reopen()
        barrier.wait(timeout=10)
        try:
            return auth.rotate(USER, W, p.id, 1)
        except IdentityDenied:
            return None

    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(rotate) for _ in range(2)]
        results = [f.result(timeout=15) for f in futures]
    assert results.count(None) == 1
    assert rig.auth.authenticate(W, p.id, rig.client.read(p.id, 2)).profile in results


@pytest.mark.parametrize("write", [True, False])
def test_inflight(rig: Rig, write: bool) -> None:
    p = rig.auth.register(USER, W)
    key = rig.client.read(p.id, 1)
    ready = Event()
    resume = Event()
    data = rig.path / "domain"
    with closing(sqlite3.connect(data, isolation_level=None)) as writer:
        writer.execute("CREATE TABLE effects(kind TEXT)")
        writer.execute("BEGIN IMMEDIATE")

        def call() -> str:
            auth = rig.reopen()
            proof = auth.authenticate(W, p.id, key)
            with closing(sqlite3.connect(data, isolation_level=None)) as db:
                pending = "private"
                ready.set()
                if write:
                    db.execute("BEGIN IMMEDIATE")
                else:
                    assert resume.wait(10)
                with auth.require_current(proof):
                    if write:
                        db.execute("INSERT INTO effects VALUES ('mutation'),('receipt')")
                        db.commit()
                    return pending

        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(call)
            assert ready.wait(10)
            if write:
                rig.auth.revoke(USER, W, p.id, 1)
            else:
                rig.auth.rotate(USER, W, p.id, 1)
            writer.commit()
            resume.set()
            with pytest.raises(IdentityDenied):
                future.result(timeout=10)
        assert not writer.execute("SELECT * FROM effects").fetchall()


def test_private_files(rig: Rig) -> None:
    p = rig.auth.register(USER, W)
    key = rig.client.read(p.id, 1)
    path = next(rig.client.root.iterdir())
    path.chmod(0o644)
    with pytest.raises(IdentityDenied):
        rig.client.read(p.id, 1)
    destination = rig.path / "target"
    path.rename(destination)
    destination.chmod(0o600)
    path.symlink_to(destination)
    with pytest.raises(IdentityDenied):
        rig.client.read(p.id, 1)
    rig.client.root.rename(rig.path / "moved")
    rig.client.root.symlink_to(rig.path / "moved")
    with pytest.raises(IdentityDenied):
        rig.auth.rotate(USER, W, p.id, 1)
    assert rig.auth.authenticate(W, p.id, key).profile == p
    db = rig.path / "server" / "profiles.sqlite3"
    db.chmod(0o644)
    with pytest.raises(IdentityDenied):
        rig.auth.authenticate(W, p.id, key)


def test_crash_recovery(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    p = rig.auth.register(USER, W)
    old = rig.client.read(p.id, 1)
    save = rig.client.save

    def interrupt(profile: UUID, generation: int, secret: Secret) -> None:
        save(profile, generation, secret)
        raise OSError(secret.value)

    with monkeypatch.context() as patch:
        patch.setattr(rig.client, "save", interrupt)
        with pytest.raises(IdentityDenied) as error:
            rig.auth.rotate(USER, W, p.id, 1)
    orphan = rig.client.read(p.id, 2)
    assert orphan.value not in str(error.value) and error.value.__context__ is None
    assert rig.reopen().authenticate(W, p.id, old).profile == p
    with pytest.raises(IdentityDenied):
        rig.auth.authenticate(W, p.id, orphan)
    discard = rig.client.discard

    def stop(profile: UUID, generation: int) -> None:
        if generation == 1:
            raise InterruptedError
        discard(profile, generation)

    monkeypatch.setattr(rig.client, "discard", stop)
    changed = rig.auth.rotate(USER, W, p.id, 1)
    assert rig.reopen().inspect(USER, W, p.id) == changed
    assert rig.client.read(p.id, 1) == old
    for invalid in (old, orphan):
        with pytest.raises(IdentityDenied):
            rig.auth.authenticate(W, p.id, invalid)
    assert rig.reopen().authenticate(W, p.id, rig.client.read(p.id, 2)).profile == changed


def test_guard_serializes_revoke(rig: Rig) -> None:
    profile = rig.auth.register(USER, W)
    key = rig.client.read(profile.id, 1)
    proof = rig.auth.authenticate(W, profile.id, key)
    started = Event()
    committed = Event()

    def revoke() -> None:
        other = rig.reopen()
        started.set()
        other.revoke(USER, W, profile.id, 1)
        assert committed.is_set()

    with ThreadPoolExecutor(1) as pool, closing(sqlite3.connect(rig.path / "domain")) as db:
        db.execute("BEGIN IMMEDIATE")
        with rig.auth.require_current(proof) as actor:
            assert actor == profile.actor
            pending = pool.submit(revoke)
            assert started.wait(5)
            db.execute("CREATE TABLE receipt(id TEXT)")
            db.execute("INSERT INTO receipt VALUES (?)", (actor.id.hex,))
            db.commit()
            committed.set()
        pending.result(timeout=10)
        assert db.execute("SELECT id FROM receipt").fetchone() == (profile.actor.id.hex,)
    with pytest.raises(IdentityDenied), rig.auth.require_current(proof):
        pytest.fail()


def test_missing_registry_and_manager(rig: Rig) -> None:
    unmanaged = AgentIdentities(rig.path / "server", rig.client, LocalIdentities(rig.path / "users"), {})
    with pytest.raises(IdentityDenied):
        unmanaged.register(USER, W)
    p = rig.auth.register(USER, W)
    proof = rig.auth.authenticate(W, p.id, rig.client.read(p.id, 1))
    db = rig.path / "server" / "profiles.sqlite3"
    db.rename(rig.path / "backup")
    with pytest.raises(IdentityDenied), rig.auth.require_current(proof):
        pytest.fail()
    assert not db.exists()


@pytest.mark.parametrize("kind", [IdempotencyConflict, sqlite3.OperationalError, OSError, RuntimeError])
def test_guard_preserves_domain_failure(rig: Rig, kind: type[Exception]) -> None:
    p = rig.auth.register(USER, W)
    proof = rig.auth.authenticate(W, p.id, rig.client.read(p.id, 1))
    failure = kind("synthetic")
    with closing(sqlite3.connect(rig.path / "domain")) as db:
        db.execute("CREATE TABLE effects(kind TEXT)")
        with pytest.raises(kind) as caught, db:
            db.execute("BEGIN IMMEDIATE")
            with rig.auth.require_current(proof):
                db.execute("INSERT INTO effects VALUES ('change'), ('receipt')")
                raise failure
        assert caught.value is failure
        assert not db.execute("SELECT * FROM effects").fetchall()
    assert rig.reopen().rotate(USER, W, p.id, 1).generation == 2


def test_guard_registry_failure_is_private(rig: Rig) -> None:
    p = rig.auth.register(USER, W)
    proof = rig.auth.authenticate(W, p.id, rig.client.read(p.id, 1))
    with closing(sqlite3.connect(rig.path / "server" / "profiles.sqlite3")) as registry:
        registry.execute("DROP TABLE profiles")
    with pytest.raises(IdentityDenied) as caught, rig.auth.require_current(proof):
        pytest.fail()
    assert not str(caught.value)
