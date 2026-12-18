"""Phase 2 exit evidence across a single synthetic workspace and its isolated restore."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from threading import Barrier
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.encoders import jsonable_encoder
from test_activation_corrections import setup_activation
from test_extraction import Runtime, manual_facts
from test_llm_provider import response
from test_phase1_integration import serve_runtime
from test_review_ui import identities

from zaevis.adapters.providers.offline import FakeProvider
from zaevis.application.commands import CommandService
from zaevis.application.lifecycle import Submission
from zaevis.domain.command import Outcome
from zaevis.domain.concept import SchemaRef
from zaevis.domain.core import Action, Actor, ActorKind, Grant, Scope
from zaevis.domain.evidence import SourceInactive, SourceRef
from zaevis.domain.knowledge import EvidenceChange, ReviewChoice
from zaevis.infrastructure.backup import BackupService
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.evolution_reader import EvolutionReader
from zaevis.infrastructure.lifecycle_reader import local_lifecycle
from zaevis.infrastructure.llm_preview import OfflineFixture
from zaevis.infrastructure.managed_files import DATABASE_FILE, managed_path
from zaevis.infrastructure.sqlite import transaction
from zaevis.ports.activation import Stage
from zaevis.ports.lifecycle import LifecycleConflict
from zaevis.ports.workspace import Workspace

pytest_plugins = ("test_extraction",)
FACT: dict[str, object] = {"subject": "room", "predicate": "seats", "value": 12}


def snapshot(root: Path) -> tuple[str, ...]:
    uri = (root / DATABASE_FILE).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        return tuple(sorted(db.iterdump()))


def post(client: httpx.Client, path: str, body: object, status: int = 200) -> httpx.Response:
    result = client.post(path, json=body, headers={"Idempotency-Key": str(uuid4())})
    assert result.status_code == status, (path, result.text)
    return result


def approve_fact(client: httpx.Client, source: SourceRef, asset: UUID | None = None) -> UUID:
    request = {"source": jsonable_encoder(source), "id": str(uuid4())}
    preview = post(client, "review/preview", request).json()
    row = preview["draft"]["report"]["candidates"][0]
    proposal = str(uuid4())
    selection = {"proposal_id": proposal, "fingerprint": row["fingerprint"]}
    if asset:
        assert row["relation"] == "conflicting_value"
        selection.update(target_id=str(asset), expected_revision=1, evidence_change="correct", reason="recount")
    post(client, "review/submit", {**request, "selection": selection, "digest": preview["digest"]})
    receipt = post(client, f"proposals/{proposal}/review", {"choice": "approve"}).json()
    assert receipt["after_revision"] == (2 if asset else 1)
    duplicate = post(client, "review/preview", request).json()
    assert duplicate["draft"]["report"]["candidates"][0]["recommendation"] == "no_change"
    return UUID(receipt["result_ref"])


def check_restore(runtime: Runtime, sources: tuple[SourceRef, ...]) -> None:
    root = runtime.root
    backup, copy, invalid = (root.with_name(root.name + suffix) for suffix in ("-backup", "-copy", "-invalid"))
    state = snapshot(root)
    service = BackupService(root)
    manifest = service.backup(backup)
    assert service.restore(backup, copy) == manifest
    assert snapshot(copy) == state
    for source in sources:
        assert sha256((copy / managed_path(source.observed_hash)).read_bytes()).hexdigest() == source.observed_hash
    with pytest.raises(PermissionError, match="isolated restore"):
        SQLiteCommandExecutor(copy / DATABASE_FILE, runtime.registry, lambda _, actor: tuple(runtime.grants))
    path = managed_path(sources[-1].observed_hash)
    (backup / path).write_bytes(b"damaged")
    with pytest.raises(ValueError):
        service.restore(backup, invalid)
    assert not invalid.exists() and snapshot(root) == state
    assert sha256((root / path).read_bytes()).hexdigest() == sources[-1].observed_hash


def test_phase2_runtime_exit_scenario(runtime: Runtime) -> None:
    scope, write, read, proposal = setup_activation(runtime)
    user = runtime.user
    a = runtime.event(manual_facts(FACT), scope=scope)
    b = runtime.event(manual_facts({**FACT, "value": 14}), scope=scope)
    fixture = OfflineFixture(scope, a, FakeProvider(response({**FACT, "quote": json.dumps(FACT)})))
    token = str(uuid4())
    headers = {"Authorization": "Bearer " + token}
    base = f"/v2/workspaces/{scope.workspace_id}/"
    with (
        serve_runtime(
            runtime.executor, identities(runtime, token), runtime.registry, offline_fixture=fixture
        ) as url,
        httpx.Client(base_url=url + base, headers=headers, trust_env=False) as client,
    ):
        before = snapshot(runtime.root)
        model = post(client, "review/llm-preview", {"id": str(uuid4()), "source": jsonable_encoder(a)}).json()
        assert len(model["citations"]) == 1 and snapshot(runtime.root) == before
        asset = approve_fact(client, a)
        life = local_lifecycle(runtime.executor, runtime.registry)
        original = life.reader.revision(user, scope, asset, 1)
        assert original is not None and original.candidate.sources == (a,)
        assert approve_fact(client, b, asset) == asset
        listing = client.get("knowledge").json()["items"]
        assert len(listing) == 1 and listing[0]["id"] == str(asset)

    write.submit(user, "add", proposal, (b,))
    plan_id = uuid4()
    plan = read.preview_activation(user, scope, proposal.id, plan_id)
    assert not plan.targets and not plan.ambiguous
    write.prepare_activation(user, "prepare", scope, proposal.id, plan_id)
    foreign = Scope(uuid4())
    outsider = Actor(uuid4(), foreign.workspace_id, ActorKind.USER)
    grants = tuple(Grant(outsider.id, foreign, action) for action in (Action.READ, Action.WRITE))
    other = SQLiteCommandExecutor(
        runtime.executor.database_path, runtime.registry, lambda _, actor: grants if actor == outsider else ()
    )
    CommandService(other).create_workspace(outsider, "other-workspace", Workspace(foreign.workspace_id, "Other"))
    prior = snapshot(runtime.root)
    assert local_lifecycle(other, runtime.registry).reader.revision(outsider, foreign, asset, 2) is None
    assert EvolutionReader(other).activation(outsider, foreign, plan_id) is None
    with pytest.raises(PermissionError):
        EvolutionReader(other).activation(outsider, scope, plan_id)
    with pytest.raises(ValueError, match="incorrect"):
        write.approve_activation(user, "bad", scope, plan_id, "0" * 64)
    assert snapshot(runtime.root) == prior
    write.approve_activation(user, "authorize", scope, plan_id, plan.hash)
    with transaction(runtime.executor.database_path) as db:
        db.execute("""CREATE TRIGGER abort_exit BEFORE INSERT ON outbox_event
                    WHEN NEW.event_type='activation.apply' BEGIN SELECT RAISE(ABORT,'exit fault'); END""")
    prior = snapshot(runtime.root)
    with pytest.raises(sqlite3.IntegrityError, match="exit fault"):
        write.apply_activation(user, "apply", scope, plan_id, plan.hash)
    assert snapshot(runtime.root) == prior
    with transaction(runtime.executor.database_path) as db:
        db.execute("DROP TRIGGER abort_exit")
    receipt = write.apply_activation(user, "apply", scope, plan_id, plan.hash)
    assert receipt.result.after_revision == 2
    applied = snapshot(runtime.root)
    assert write.apply_activation(user, "apply", scope, plan_id, plan.hash) == receipt
    assert snapshot(runtime.root) == applied

    restarted = SQLiteCommandExecutor(
        runtime.executor.database_path,
        runtime.registry,
        lambda _, actor: tuple(runtime.grants) if actor == user else (),
    )
    evolution = EvolutionReader(restarted)
    assert evolution.baseline(user, scope) == plan.after
    assert evolution.active_schema(user, scope, SchemaRef("sample.corrected", 1)) is not None
    assert tuple(e.stage for e in evolution.activation_events(user, scope, plan_id)) == tuple(Stage)
    reader = local_lifecycle(restarted, runtime.registry).reader
    assert reader.revision(user, scope, asset, 1) == original
    current = reader.revision(user, scope, asset, 2)
    assert current is not None and current.candidate.sources == (b,)
    assert json.loads(current.candidate.content.payload_json)["value"] == 14
    at = datetime(2027, 1, 1, tzinfo=UTC)
    assert restarted.read(user, scope, lambda s: s.knowledge.get_current(asset, scope, at)) == current
    with (
        serve_runtime(restarted, identities(runtime, token), runtime.registry) as url,
        httpx.Client(base_url=url + base, headers=headers, trust_env=False) as client,
    ):
        assert client.get("knowledge").json()["items"] == listing
        assert client.get(f"evolution/plans/{plan_id}").json()["workflow"]["state"] == "applied"
    check_restore(runtime, (a, b))


def test_withdrawal_and_revoked_access(runtime: Runtime) -> None:
    user, scope = runtime.user, runtime.scope
    life = local_lifecycle(runtime.executor, runtime.registry)
    source = runtime.event(manual_facts(FACT))
    draft = life.preview(user, runtime.request(source))
    choice = Submission(uuid4(), draft.report.candidates[0].fingerprint)
    life.submit(user, "submit", draft, choice)
    pending = snapshot(runtime.root)
    agent = Actor(uuid4(), scope.workspace_id, ActorKind.AGENT)
    limited = SQLiteCommandExecutor(
        runtime.executor.database_path,
        runtime.registry,
        lambda _, actor: (Grant(agent.id, scope, Action.READ),) if actor == agent else (),
    )
    restricted = local_lifecycle(limited, runtime.registry)
    with pytest.raises(PermissionError):
        restricted.review(agent, "agent", scope, choice.proposal_id, ReviewChoice.APPROVE)
    assert life.reader.proposal(user, scope, choice.proposal_id) is not None
    assert life.reader.proposal(user, Scope(uuid4()), choice.proposal_id) is None
    assert snapshot(runtime.root) == pending
    runtime.retract(source)
    withdrawn = snapshot(runtime.root)
    assert withdrawn != pending
    with pytest.raises(SourceInactive):
        life.review(user, "withdrawn", scope, choice.proposal_id, ReviewChoice.APPROVE)
    assert snapshot(runtime.root) == withdrawn
    assert (
        life.review(user, "reject", scope, choice.proposal_id, ReviewChoice.REJECT).result.outcome
        == Outcome.REJECTED
    )
    assert runtime.executor.read(user, scope, lambda s: s.knowledge.list_assets(scope, None, 10)) == ()

    # An exact quote in prose is insufficient for a manual submission.
    prose = runtime.event(b"Room has twelve seats.")
    fixture = OfflineFixture(scope, prose, FakeProvider(response({**FACT, "quote": "twelve seats"})))
    token = str(uuid4())
    before = snapshot(runtime.root)
    with (
        serve_runtime(
            runtime.executor, identities(runtime, token), runtime.registry, offline_fixture=fixture
        ) as url,
        httpx.Client(
            base_url=f"{url}/v2/workspaces/{scope.workspace_id}/",
            params={"project_id": str(scope.project_id)},
            headers={"Authorization": "Bearer " + token},
            trust_env=False,
        ) as client,
    ):
        request = {"id": str(uuid4()), "source": jsonable_encoder(prose)}
        model = post(client, "review/llm-preview", request).json()
        assert model["report"]["candidates"][0]["recommendation"] == "hold"
        runtime.grants[:] = [grant for grant in runtime.grants if grant.action != Action.READ]
        denied = post(client, "review/llm-preview", request, 404)
        assert "twelve seats" not in denied.text and "citations" not in denied.text
    assert snapshot(runtime.root) == before


def test_competing_corrections(runtime: Runtime) -> None:
    life = local_lifecycle(runtime.executor, runtime.registry)
    user, scope = runtime.user, runtime.scope
    initial = life.preview(user, runtime.request(runtime.event(manual_facts(FACT))))
    first = Submission(uuid4(), initial.report.candidates[0].fingerprint)
    life.submit(user, "first", initial, first)
    asset = life.review(user, "approve", scope, first.proposal_id, ReviewChoice.APPROVE).result.result_ref
    assert asset is not None
    proposals: dict[UUID, SourceRef] = {}
    for count in (13, 14):
        source = runtime.event(manual_facts({**FACT, "value": count}))
        draft = life.preview(user, runtime.request(source))
        change = Submission(
            uuid4(), draft.report.candidates[0].fingerprint, asset, 1, "recount", EvidenceChange.CORRECT
        )
        life.submit(user, str(change.proposal_id), draft, change)
        proposals[change.proposal_id] = source

    barrier = Barrier(2)

    def decide(pid: UUID) -> Outcome:
        barrier.wait(timeout=10)
        try:
            return life.review(user, "decide-" + str(pid), scope, pid, ReviewChoice.APPROVE).result.outcome
        except LifecycleConflict:
            return Outcome.CONFLICT

    with ThreadPoolExecutor(2) as workers:
        outcomes = dict(zip(proposals, workers.map(decide, proposals), strict=True))
    assert set(outcomes.values()) == {Outcome.APPROVED, Outcome.CONFLICT}
    winner = next(pid for pid, result in outcomes.items() if result == Outcome.APPROVED)
    latest = runtime.executor.read(user, scope, lambda s: s.knowledge.get_latest(asset, scope))
    assert latest is not None and latest.revision == 2 and latest.candidate.sources == (proposals[winner],)
