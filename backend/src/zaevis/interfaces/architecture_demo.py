"""Create a fresh, isolated Architecture demo with synthetic data."""

import hashlib
import json
import os
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

from zaevis.application.commands import CommandService
from zaevis.domain.core import Action, Actor, ActorKind, Scope, new_id
from zaevis.domain.evidence import Artifact, ArtifactVersion, Event, SourceRef
from zaevis.domain.knowledge import (
    Candidate,
    Proposal,
    ProposalOperation,
    ReviewChoice,
    TypedContent,
)
from zaevis.domain.registry import BUILTIN_TYPES, Registry
from zaevis.domain.work import (
    AcceptanceCriterion,
    CheckpointNotes,
    ProjectState,
    TaskDetails,
    TaskStatus,
)
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.infrastructure.managed_files import DATABASE_FILE
from zaevis.infrastructure.schema import JsonSchemaValidator
from zaevis.infrastructure.settings import initialize_runtime
from zaevis.interfaces.local_auth import LocalIdentities
from zaevis.ports.work import TaskChange
from zaevis.ports.workspace import Workspace


def make_demo(root: Path) -> dict[str, str]:
    db = root / DATABASE_FILE
    initialize_runtime(db)
    credentials = root / "demo-token"
    settings = root / "demo-identities.json"
    token = secrets.token_urlsafe(32)
    workspace, project, task = new_id(), new_id(), new_id()
    actor = Actor(new_id(), workspace, ActorKind.USER)
    actions = (Action.READ, Action.WRITE, Action.PROPOSE, Action.APPROVE_KNOWLEDGE)
    for path, value in (
        (credentials, token + "\n"),
        (settings, json.dumps([{
            "actor_id": str(actor.id), "workspace_id": str(workspace), "kind": actor.kind,
            "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
            "grants": [{"action": action} for action in actions],
        }])),
    ):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            output.write(value)
    identities = LocalIdentities(settings)
    registry = Registry(JsonSchemaValidator(), BUILTIN_TYPES)
    executor = SQLiteCommandExecutor(db, registry, identities.grants)
    commands = CommandService(executor)
    project_scope = Scope(workspace, project)
    task_scope = Scope(workspace, project, task)
    commands.create_workspace(actor, "demo-workspace", Workspace(workspace, "합성 데모 Workspace"))
    commands.create_project(actor, "demo-project", ProjectState(project_scope, "배포 전 검증 흐름 확인"))
    now = datetime.now(UTC)
    digest = hashlib.sha256(b"synthetic evidence").hexdigest()
    event_id = commands.ingest_event(actor, "demo-event", Event(
        new_id(), project_scope, "demo", "test-notes", "test", now, now, "opaque:synthetic", digest,
    )).result.target_id
    artifact = Artifact(new_id(), project_scope)
    commands.create_artifact(actor, "demo-artifact", artifact)
    version_id = new_id()
    source = SourceRef("whole", digest, event_id=event_id)
    commands.append_artifact(actor, "demo-version", project_scope, ArtifactVersion(
        version_id, artifact.id, digest, "text/plain", "opaque:synthetic", (source,),
    ))
    proposal = Proposal(new_id(), project_scope, ProposalOperation.CREATE, Candidate(TypedContent(
        "semantic.fact", 2, '{"subject":"합성 테스트","predicate":"완료 조건","value":true}',
    ), (source,)))
    commands.submit_knowledge(actor, "demo-submit", proposal)
    approved = commands.review_knowledge(actor, "demo-approve", project_scope, proposal.id, ReviewChoice.APPROVE)
    details = TaskDetails("합성 테스트 결과 검토", next_action="체크포인트와 테스트 이력 확인",
                          criteria=(AcceptanceCriterion("check", "검증 결과 확인"),))
    commands.create_task(actor, "demo-task", task_scope, details)
    commands.change_task(actor, "demo-ready", task_scope, TaskChange(1, 0, TaskStatus.READY, details))
    commands.change_task(actor, "demo-start", task_scope, TaskChange(
        2, 0, TaskStatus.IN_PROGRESS, details, timedelta(minutes=30),
    ))
    point = commands.checkpoint(actor, "demo-point", task_scope, 3, 1,
                                CheckpointNotes("합성 테스트 결과", artifacts=(version_id,)))
    return {"workspace": str(workspace), "project": str(project), "task": str(task),
            "checkpoint": str(point.result.target_id), "event": str(event_id), "version": str(version_id),
            "knowledge": str(approved.result.result_ref), "identity_file": str(settings),
            "token_file": str(credentials)}
