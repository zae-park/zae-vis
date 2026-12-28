"""Offline contract rehearsal only. Neither client calls a model."""

import asyncio
import json
import os
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from p5_probe import FILES, SPEC, Report, git, head, seed, verify
from test_agent_access import Client
from test_agent_cli import setup_profile
from test_agent_http import body, headers, http
from test_agent_identity import USER, Rig
from test_task_progress import CP, UPDATE, criterion

from zaevis.domain.core import Action, Grant, Scope
from zaevis.domain.task_access import Permissions, TaskAction, TaskGrant
from zaevis.domain.work import AcceptanceCriterion, TaskDetails, TaskStatus
from zaevis.infrastructure.work import SQLiteWorkRepository
from zaevis.interfaces.agent_cli import Settings
from zaevis.interfaces.agent_result_v12 import TaskReceipt
from zaevis.interfaces.task_client_v12 import Phase, TaskClient
from zaevis.ports.work import TaskChange

pytest_plugins = ("test_agent_access",)
pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX local profiles")


def commit(root: Path, file: str, data: bytes) -> str:
    (root / file).write_bytes(data)
    git(root, "add", file)
    git(root, "commit", "-qm", file)
    return head(root)


@pytest.mark.parametrize(
    "name,data",
    [
        ("extra.json", b"[]"),
        (FILES[0], b"[[4,0],[5002,0]]"),
        (FILES[0], b"[[true,500],[9999,0]]"),
        (FILES[0], b"x" * 1025),
    ],
)
def test_reject_invalid_commit(tmp_path: Path, name: str, data: bytes) -> None:
    root = tmp_path / "work"
    base = seed(root)
    first = commit(root, name, data)
    with pytest.raises(ValueError):
        verify(root, base, (first,))


def audit(path: Path, scope: Scope, receipts: list[tuple[UUID, TaskReceipt]]) -> None:
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute(
            """
        SELECT r.id,r.actor_id,r.request_key,r.target_id,r.outcome,r.before_revision,r.after_revision,r.result_ref
        FROM command_receipt r JOIN command_audit a ON r.id=a.receipt_id
        JOIN outbox_event e ON r.id=e.receipt_id
        WHERE r.workspace_id=? AND r.project_id=? AND r.task_id=?
        AND r.actor_id IN (?,?) AND r.actor_id=a.actor_id
        AND r.operation=a.operation AND r.operation=e.event_type
        AND r.target_id=a.target_id AND r.outcome=a.outcome AND r.outcome=e.outcome
        AND r.workspace_id=a.workspace_id AND r.workspace_id=e.workspace_id
        AND r.project_id=a.project_id AND r.project_id=e.project_id
        AND r.task_id=a.task_id AND r.task_id=e.task_id
        AND r.before_revision IS a.before_revision AND r.after_revision IS a.after_revision
        AND r.after_revision IS e.aggregate_revision AND r.result_ref IS e.result_ref
        AND r.processed_at=a.occurred_at AND r.processed_at=e.occurred_at
        ORDER BY r.rowid
        """,
            (
                str(scope.workspace_id),
                str(scope.project_id),
                str(scope.task_id),
                str(receipts[0][0]),
                str(receipts[-1][0]),
            ),
        ).fetchall()
        assert rows == [
            (
                str(r.receipt_id),
                str(actor),
                r.request_key,
                str(r.target_id),
                r.outcome,
                r.before_revision,
                r.after_revision,
                str(r.result_ref) if r.result_ref else None,
            )
            for actor, r in receipts
        ]


def test_synthetic_chain(tmp_path: Path, client: Client, rig: Rig) -> None:
    answers = iter([b"[[250,500],[7100,0]]", b"[[0,500],[4999,500],[5000,0]]"])
    rehearse(tmp_path, client, rig, lambda _: next(answers))


def rehearse(
    tmp_path: Path,
    client: Client,
    rig: Rig,
    vectors: Callable[[str], bytes],
    *,
    approve: Callable[[str], None] | None = None,
    bridge: Callable[[str], str | None] | None = None,
) -> None:
    def confirm(message: str) -> None:
        if approve is not None:
            approve(message)

    root = tmp_path / "work"
    base = seed(root)
    runtime = client.runtime
    w = runtime.scope.workspace_id
    t = Scope(w, runtime.scope.project_id, uuid4())
    details = TaskDetails(
        SPEC.decode(),
        criteria=(
            AcceptanceCriterion("ordinary", "Two ordinary shipping tests pass"),
            AcceptanceCriterion(
                "boundary", "Three boundary tests and both ordinary tests pass"
            ),
        ),
    )
    confirm(f"USER {t} {details}")
    runtime.commands.create_task(runtime.user, "seed", t, details)
    runtime.commands.change_task(
        runtime.user, "ready", t, TaskChange(1, 0, TaskStatus.READY, details)
    )
    ids = client.api.identities
    dest = ids.register(USER, w)
    second = replace(client, profile=dest, key=rig.client.read(dest.id, 1))
    for profile, actions in (
        (
            client.profile,
            (
                TaskAction.CLAIM,
                TaskAction.UPDATE,
                TaskAction.CHECKPOINT,
                TaskAction.OFFER,
            ),
        ),
        (dest, (TaskAction.ACCEPT, TaskAction.UPDATE)),
    ):
        actor = profile.actor.id
        grants = Permissions(
            (Grant(actor, Scope(w), Action.READ),),
            tuple(TaskGrant(actor, t, action) for action in actions),
        )
        confirm(f"USER profile {profile.id} {grants}")
        ids.replace_permissions(
            USER, profile, grants, expected=Permissions(), path=client.api.path
        )
    work = SQLiteWorkRepository(client.api.path)
    receipts: list[tuple[UUID, TaskReceipt]] = []

    events: list[str] = []

    def publish(report: Report) -> UUID:
        data = report.encode()
        confirm("USER Event + Artifact Version " + data.decode())
        source = runtime.event(data)
        assert source.event_id
        events.append(str(source.event_id))
        ref = runtime.artifact(source, data)
        assert ref.observed_hash == sha256(data).hexdigest() and ref.artifact_version_id
        return ref.artifact_version_id

    with http(client, rig) as web:

        def denied(op: str, task: UUID | None, **fields: object) -> None:
            raw = body(client, op, version="1.2", task_id=str(task), **fields)
            reply = web.post("/v2/agent", headers=headers(client), content=raw)
            assert reply.json()["code"] == "UNAVAILABLE"

        async def scenario(port: int) -> None:
            a, b = TaskClient(), TaskClient()
            for caller, account in ((a, client), (b, second)):
                profile = setup_profile(account, rig, port)
                isolated = profile.rename(
                    profile.with_name(f"{account.profile.id}.json")
                )
                caller.select(Settings.load(isolated), t)

            async def apply(
                c: TaskClient, op: str, key: str, **fields: object
            ) -> TaskReceipt:
                observation = await c.step(refresh=True)
                confirm(str(observation))
                if c.phase == Phase.REVIEW:
                    c.confirm(observation)
                intent = c.prepare(op, key, **fields)
                confirm(
                    f"{intent.profile_id} generation {intent.generation} {intent.payload.decode()}"
                )
                receipt = await c.commit(intent)
                receipts.append(
                    ((client.profile if c is a else dest).actor.id, receipt)
                )
                return receipt

            await apply(a, "claim_task", "claim", expected_fence=0, lease_seconds=1800)
            assert a.current and a.current.lease and a.current.lease.fence == 1
            first = commit(
                root, FILES[0], vectors(f"A {t.task_id} {base}\n{SPEC.decode()}")
            )
            report = verify(root, base, (first,))
            v1 = publish(report)
            await apply(
                a,
                UPDATE,
                "initial",
                next_action="Add boundary tests",
                status="in_progress",
                blockers=[],
                criterion_results=[
                    criterion(v1, "ordinary"),
                    criterion(None, "boundary"),
                ],
            )
            cp = await apply(
                a,
                CP,
                "record",
                notes={
                    "summary": first,
                    "completed": ["ordinary.json"],
                    "remaining": ["boundary.json"],
                    "artifacts": [str(v1)],
                    "tests": [{"name": "ordinary", "result": "passed"}],
                },
            )
            offer = await apply(
                a,
                "offer_handoff",
                "send",
                checkpoint_id=str(cp.target_id),
                target_profile_id=str(dest.id),
                offer_seconds=600,
            )
            assert (await b.inbox()).items[0].offer_id == offer.target_id
            shown = await b.step(offer_id=offer.target_id)
            assert shown.offer and shown.offer.checkpoint.notes.summary == first
            confirm(str(shown))
            b.confirm(shown)
            accept = b.prepare(
                "accept_handoff",
                "accept",
                offer_id=str(offer.target_id),
                lease_seconds=1800,
            )
            confirm(
                f"{accept.profile_id} generation {accept.generation} {accept.payload.decode()}"
            )
            taken = await b.commit(accept)
            receipts.append((dest.actor.id, taken))
            assert (
                taken.result_ref
                and b.current
                and b.current.lease
                and b.current.lease.fence == 2
                and b.current.lease.lease_active
            )
            assert (await b.history(taken.result_ref)).optional_evidence
            assert (await b.evidence(v1, "whole")).digest == sha256(
                report.encode()
            ).hexdigest()
            denied("get_own_lease", t.task_id)
            denied("get_own_lease", uuid4())
            denied(
                UPDATE,
                t.task_id,
                expected_revision=4,
                expected_fence=1,
                request_key="stale",
                next_action="stale",
                status="in_progress",
                blockers=[],
                criterion_results=[criterion(v1, "ordinary")],
            )
            summary = shown.offer.checkpoint.notes
            assert summary.remaining == ("boundary.json",)
            prompt = json.dumps(
                {
                    "task": str(t.task_id),
                    "checkpoint": str(cp.target_id),
                    "handoff": str(offer.target_id),
                    "commit": summary.summary,
                    "remaining": summary.remaining,
                    "tests": report.tests,
                    "exit": report.exit_status,
                    "version": str(v1),
                }
            )
            final = commit(root, FILES[1], vectors(f"B {prompt}\n{SPEC.decode()}"))
            complete = verify(root, base, (first, final))
            assert complete.tests == 5 and complete.parent == first
            v2 = publish(complete)
            await apply(
                b,
                UPDATE,
                "final",
                next_action="Finish",
                status="in_progress",
                blockers=[],
                criterion_results=[
                    criterion(v1, "ordinary"),
                    criterion(v2, "boundary"),
                ],
            )
            await apply(b, "finish_task", "finish")
            current = work.get_task(t)
            original = work.get_checkpoint(t, cp.target_id)
            successor = work.get_checkpoint(t, taken.result_ref)
            closed = work.get_handoff(t, offer.target_id)
            assert (
                original
                and successor
                and closed
                and closed.checkpoint_id == original.id
            )
            assert (
                closed.accepted_checkpoint_id == successor.id
                and original.notes == successor.notes
            )
            assert (original.task.revision, successor.task.revision) == (4, 5)
            assert (
                successor.task.owner_id == dest.actor.id
                and original.task.owner_id == client.profile.actor.id
            )
            assert (
                current
                and current.status == TaskStatus.COMPLETED
                and current.revision == 7
            )
            assert [c.evidence for c in current.details.criteria] == [(v1,), (v2,)]
            assert not original.task.details.criteria[1].evidence
            audit(client.api.path, t, receipts)
            assert len(receipts) == 7
            answer = f"{original.id} {original.notes.remaining[0]} {current.status.value} {current.revision}"
            handoff = json.dumps(
                {
                    "historical_checkpoint": str(original.id),
                    "then_remaining": original.notes.remaining,
                    "current_status": current.status.value,
                    "current_revision": current.revision,
                }
            )
            response = bridge(handoff) if bridge else answer
            if response is not None and response.strip() != answer:
                raise ValueError("manual bridge response mismatch")
            print(
                json.dumps(
                    {
                        "mode": "synthetic-only"
                        if approve is None
                        else "manual-input-unattested",
                        "a": json.loads(report.encode()),
                        "b": json.loads(complete.encode()),
                        "ledger": len(receipts),
                        "events": events,
                        "bridge": "synthetic-echo"
                        if bridge is None
                        else ("unattested-match" if response else "skipped"),
                        "bridge_input_sha256": sha256(handoff.encode()).hexdigest(),
                        "bridge_reply_sha256": sha256(answer.encode()).hexdigest()
                        if response
                        else None,
                        "receipts": [
                            str(receipt.receipt_id) for _, receipt in receipts
                        ],
                        "profiles": [str(client.profile.id), str(dest.id)],
                        "fences": [original.task.fence, successor.task.fence],
                        "revisions": [
                            original.task.revision,
                            successor.task.revision,
                            current.revision,
                        ],
                        "task": str(t.task_id),
                        "checkpoint": str(original.id),
                        "offer": str(closed.id),
                        "successor": str(successor.id),
                        "versions": [str(v1), str(v2)],
                    }
                )
            )

        assert web.base_url.port
        asyncio.run(scenario(web.base_url.port))
