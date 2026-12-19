import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Event
from uuid import UUID, uuid4

import pytest
from test_agent_identity import OWNER, USER, Rig, entry
from test_extraction import Runtime

from zaevis.domain.command import IdempotencyConflict, Receipt
from zaevis.domain.core import Action, Grant, Scope
from zaevis.domain.evidence import SourceRef
from zaevis.infrastructure.sqlite import transaction
from zaevis.interfaces.agent_access import AgentAccess
from zaevis.interfaces.agent_contract import ContractError
from zaevis.interfaces.agent_identity import AgentIdentities, Profile
from zaevis.interfaces.agent_secrets import IdentityDenied, Secret
from zaevis.interfaces.local_auth import LocalIdentities

pytest_plugins = ("test_agent_identity", "test_extraction")


@dataclass
class Client:
    runtime: Runtime
    api: AgentAccess
    profile: Profile
    key: Secret
    read: Grant
    propose: Grant

    def allow(self, *grants: Grant) -> None:
        self.api.identities.replace_grants(USER, self.profile, grants)

    def call(self, op: str = "list_knowledge", **fields: object) -> object:
        scope = self.runtime.scope
        raw = json.dumps(
            {
                "workspace_id": str(scope.workspace_id),
                "project_id": str(scope.project_id),
                "operation": op,
                "version": "1.0",
                **fields,
            }
        ).encode()
        return self.api.execute(self.profile.id, self.key, raw)

    def submit(self, src: SourceRef, id: UUID) -> object:
        source = {"observed_hash": src.observed_hash}
        if src.event_id:
            source["event_id"] = str(src.event_id)
        else:
            source["artifact_version_id"] = str(src.artifact_version_id)
        return self.call(
            "propose_knowledge",
            request_key="same",
            proposal_id=str(id),
            source=source,
            fact={"subject": "a", "predicate": "b", "value": 1},
        )

    def state(self) -> list[list[tuple[object, ...]]]:
        with closing(sqlite3.connect(self.api.path)) as db:
            return [
                db.execute(f"SELECT * FROM {table}").fetchall()
                for table in (
                    "command_receipt",
                    "command_audit",
                    "outbox_event",
                    "knowledge_proposal",
                    "knowledge_asset",
                )
            ]


@pytest.fixture
def client(runtime: Runtime, rig: Rig) -> Client:
    w = runtime.scope.workspace_id
    users = rig.path / "users"
    users.write_text(json.dumps([entry(USER, OWNER, w)]))
    identities = AgentIdentities(rig.path / "server", rig.client, LocalIdentities(users), {w: OWNER})
    p = identities.register(USER, w)
    api = AgentAccess(runtime.executor.database_path, runtime.registry, identities)
    return Client(
        runtime,
        api,
        p,
        rig.client.read(p.id, 1),
        Grant(p.actor.id, runtime.scope, Action.READ),
        Grant(p.actor.id, runtime.scope, Action.PROPOSE),
    )


def test_boundaries(client: Client) -> None:
    before = client.state()
    with pytest.raises(PermissionError):
        client.call()
    client.allow(client.read)
    assert client.call() == ()
    with pytest.raises(PermissionError):
        client.call(project_id=str(client.runtime.other.project_id))
    for op in ("approve", "apply_activation", "write", "withdraw"):
        with pytest.raises(ContractError):
            client.call(op)
    with pytest.raises(IdentityDenied):
        client.allow(Grant(client.profile.actor.id, client.runtime.scope, Action.WRITE))
    assert client.call() == ()
    assert before == client.state()


def test_lineage_and_receipt(client: Client) -> None:
    w = Scope(client.runtime.scope.workspace_id)
    src = client.runtime.artifact(client.runtime.event(b"parent", scope=w), b"child")
    id = uuid4()
    before = client.state()
    client.allow(client.read, client.propose)
    with pytest.raises(PermissionError):
        client.submit(src, id)
    assert before == client.state()
    client.allow(Grant(client.profile.actor.id, w, Action.READ), client.propose)
    receipt = client.submit(src, id)
    assert isinstance(receipt, Receipt)
    after = client.state()
    client.allow(client.propose)
    assert client.submit(src, id) == receipt == client.call("get_receipt", request_key="same")
    with pytest.raises(IdempotencyConflict):
        client.submit(src, uuid4())
    client.allow()
    with pytest.raises(PermissionError):
        client.call("get_receipt", request_key="same")
    assert after == client.state()


def test_waiting_writer(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    client.allow(client.read, client.propose)
    src = client.runtime.event(b"event")
    before = client.state()
    ready = Event()
    original = client.api.identities.authenticate

    def auth(w: UUID, p: UUID, s: Secret):
        result = original(w, p, s)
        ready.set()
        return result

    monkeypatch.setattr(client.api.identities, "authenticate", auth)
    with ThreadPoolExecutor(1) as pool:
        with transaction(client.api.path):
            pending = pool.submit(client.submit, src, uuid4())
            assert ready.wait(5)
            client.allow(client.propose)
        with pytest.raises(PermissionError):
            pending.result(timeout=8)
    assert before == client.state()


def test_expire_during_read(client: Client) -> None:
    now = datetime.now(UTC)
    expiry = now + timedelta(seconds=1)
    client.allow(Grant(client.profile.actor.id, client.runtime.scope, Action.READ, expiry))
    ticks = iter([now, now, expiry])
    client.api.clock = lambda: next(ticks)
    with pytest.raises(PermissionError):
        client.call()


def test_source_and_profile_boundaries(client: Client, rig: Rig) -> None:
    client.allow(client.read, client.propose)
    source = client.runtime.event(b"ok")
    hidden = client.runtime.event(b"restricted", protected=True)
    inactive = client.runtime.event(b"archive", scope=client.runtime.other)
    before = client.state()
    for invalid in (hidden, inactive, SourceRef("whole", "0" * 64, event_id=source.event_id)):
        with pytest.raises(PermissionError):
            client.submit(invalid, uuid4())
    assert client.state() == before
    client.submit(source, uuid4())
    ids = client.api.identities
    second = ids.register(USER, client.runtime.scope.workspace_id)
    ids.replace_grants(USER, second, (Grant(second.actor.id, client.runtime.scope, Action.PROPOSE),))
    client.profile = second
    client.key = rig.client.read(second.id, 1)
    assert client.call("get_receipt", request_key="same") is None
