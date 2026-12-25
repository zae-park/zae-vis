import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from test_agent_access import Client
from test_context_access import DENIED, allow, read

from zaevis.application.context import ContextPackage
from zaevis.application.context_budget import assemble
from zaevis.domain.core import Actor, Scope
from zaevis.domain.knowledge import (
    Candidate,
    Proposal,
    ProposalOperation,
    ReviewChoice,
    TypedContent,
    ValidityPeriod,
)
from zaevis.domain.work import DecisionRef, ProjectState, TaskDetails
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.knowledge import SQLiteKnowledgeRepository
from zaevis.interfaces import context_access as access
from zaevis.ports.command import CommandSession

pytest_plugins = ("test_agent_access",)


def approve(
    client: Client,
    owner: Scope,
    name: str,
    *,
    decision: bool = False,
    target: UUID | None = None,
    expired: bool = False,
) -> UUID:
    r = client.runtime
    src = r.event(name.encode(), scope=owner)
    content = TypedContent(
        "project.decision" if decision else "procedural.instruction",
        1,
        json.dumps(
            {
                "topic": "test",
                "decision": name,
                "rationale": "why",
                "decision_status": "active",
            }
            if decision
            else {"instruction": name, "applicability": "release", "priority": 1.0}
        ),
    )
    repo = SQLiteKnowledgeRepository(client.api.path, r.registry)
    previous = repo.get_latest(target, owner) if target else None
    candidate = Candidate(
        content,
        (*previous.candidate.sources, src) if previous else (src,),
        validity=ValidityPeriod(
            valid_until=datetime(2024, 1, 1, tzinfo=UTC) if expired else None
        ),
    )
    proposal = Proposal(
        uuid4(),
        owner,
        ProposalOperation.UPDATE if target else ProposalOperation.CREATE,
        candidate,
        target,
        1 if target else None,
    )
    now = datetime.now(UTC)
    repo.submit(proposal, r.user, tuple(r.grants), now)
    result = repo.decide(
        proposal.id, ReviewChoice.APPROVE, r.user, tuple(r.grants), now
    )
    assert result.approved_asset_id
    return result.approved_asset_id


def test_mandatory(client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    allow(client)
    r = client.runtime
    t = Scope(r.scope.workspace_id, r.scope.project_id, uuid4())
    r.commands.create_task(r.user, "task", t, TaskDetails("check"))
    approve(client, r.scope, "local")
    approve(client, Scope(t.workspace_id), "global")
    approve(client, r.other, "private")
    approve(client, r.scope, "past", expired=True)
    monkeypatch.setattr(access, "PAGE_SIZE", 1)
    result = read(client, t)
    assert isinstance(result, access.Snapshot)
    assert [item.instruction for item in result.rules] == ["global", "local"]
    assert result.public_state().task
    assert "owner_id" not in result.public_state().model_dump_json()


def test_decision_replaced(client: Client) -> None:
    allow(client)
    r = client.runtime
    key = approve(client, r.scope, "one", decision=True)
    r.commands.update_project(
        r.user,
        "pin",
        ProjectState(r.scope, "goal", decisions=(DecisionRef(key, 1),) * 2),
    )
    result = read(client, r.scope)
    assert isinstance(result, access.Snapshot) and result.decisions[0].decision == "one"
    package = assemble(
        scope=r.scope,
        generated_at=datetime.now(UTC),
        project_revision=2,
        task_revision=None,
        state=result.public_state(),
        rules=result.rules,
        decisions=result.decisions,
        limit=8192,
    )
    assert isinstance(package, ContextPackage) and len(package.decisions) == 1
    approve(client, r.scope, "two", decision=True, target=key)
    assert read(client, r.scope) == DENIED


def test_new_rule_between_reads(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    allow(client)
    original = SQLiteCommandExecutor.read

    # Inject the competing approval only after the first read transaction closes.
    def change[T](
        self: SQLiteCommandExecutor,
        actor: Actor,
        scope: Scope,
        query: Callable[[CommandSession], T],
    ) -> T:
        monkeypatch.undo()
        result = original(self, actor, scope, query)
        approve(client, client.runtime.scope, "new")
        return result

    monkeypatch.setattr(SQLiteCommandExecutor, "read", change)
    assert read(client, client.runtime.scope) == DENIED


def test_missing_rule_revision(client: Client) -> None:
    allow(client)
    scope = client.runtime.scope
    key = approve(client, scope, "active")
    approve(client, scope, "future", target=key, expired=True)
    initial = read(client, scope)
    assert isinstance(initial, access.Snapshot) and initial.rules[0].ref.revision == 1
    with closing(sqlite3.connect(client.api.path)) as db, db:
        triggers = db.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name='knowledge_revision'"
        ).fetchall()
        for name, _ in triggers:
            db.execute(f"DROP TRIGGER {name}")
        db.execute(
            "DELETE FROM knowledge_revision WHERE asset_id=? AND revision=2",
            (str(key),),
        )
        for _, ddl in triggers:
            db.execute(ddl)
    assert read(client, scope) == DENIED


def test_missing_rule_source(client: Client) -> None:
    allow(client)
    r = client.runtime
    key = approve(client, r.scope, "first")
    approve(client, r.scope, "second", target=key)
    initial = read(client, r.scope)
    assert isinstance(initial, access.Snapshot)
    r.retract(initial.rules[0].sources[0])
    assert read(client, r.scope) == DENIED
    remove_first_source(client, key, 2)
    assert read(client, r.scope) == DENIED


def remove_first_source(client: Client, key: UUID, revision: int) -> None:
    with closing(sqlite3.connect(client.api.path)) as db, db:
        triggers = db.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name='knowledge_source'"
        ).fetchall()
        for name, _ in triggers:
            db.execute(f"DROP TRIGGER {name}")
        db.execute(
            "DELETE FROM knowledge_source WHERE position=0 AND proposal_id IN "
            "(SELECT proposal_id FROM knowledge_revision WHERE asset_id=? AND revision=?)",
            (str(key), revision),
        )
        for _, ddl in triggers:
            db.execute(ddl)
