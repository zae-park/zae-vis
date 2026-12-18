"""Review decisions must use current visibility, including inherited evidence."""

from uuid import UUID, uuid4

import httpx
import pytest
from test_extraction import Runtime, manual_facts
from test_phase1_integration import serve_runtime
from test_phase2_integration import FACT, snapshot
from test_review_ui import identities

from zaevis.application.lifecycle import Submission
from zaevis.domain.core import Action, Grant, Scope
from zaevis.domain.evidence import SourceRef
from zaevis.domain.knowledge import ReviewChoice
from zaevis.infrastructure.lifecycle_reader import local_lifecycle

pytest_plugins = ("test_extraction",)


def pending(runtime: Runtime, source: SourceRef) -> UUID:
    life = local_lifecycle(runtime.executor, runtime.registry)
    draft = life.preview(runtime.user, runtime.request(source))
    selection = Submission(uuid4(), draft.report.candidates[0].fingerprint)
    life.submit(runtime.user, "submit", draft, selection)
    return selection.proposal_id


@pytest.mark.parametrize("choice", list(ReviewChoice))
@pytest.mark.parametrize("loss", ["scope", "ancestor", "target"])
def test_hidden_decision(runtime: Runtime, choice: ReviewChoice, loss: str) -> None:
    user, scope = runtime.user, runtime.scope
    life = local_lifecycle(runtime.executor, runtime.registry)
    source = runtime.event(manual_facts(FACT))
    if loss != "scope":
        parent = runtime.event(b"source", scope=Scope(scope.workspace_id))
        source = runtime.artifact(parent, manual_facts(FACT))
    pid = pending(runtime, source)
    if loss == "target":
        asset = life.review(user, "approve", scope, pid, ReviewChoice.APPROVE).result.result_ref
        assert asset is not None
        pid = uuid4()
        life.archive(user, "archive", scope, pid, asset, 1, "expired")
    token = str(uuid4())
    with (
        serve_runtime(runtime.executor, identities(runtime, token), runtime.registry) as url,
        httpx.Client(
            base_url=f"{url}/v2/workspaces/{scope.workspace_id}/",
            headers={"Authorization": "Bearer " + token},
            params={"project_id": str(scope.project_id)},
            trust_env=False,
        ) as client,
    ):
        assert client.get(f"review/proposals/{pid}").status_code == 200
        runtime.grants[:] = [g for g in runtime.grants if g.action != Action.READ]
        if loss != "scope":
            runtime.grants.append(Grant(user.id, scope, Action.READ))
        assert client.get(f"review/proposals/{pid}").status_code in (403, 404)
        before = snapshot(runtime.root)
        with pytest.raises(PermissionError):
            life.review(user, "direct", scope, pid, choice)
        assert snapshot(runtime.root) == before
        withdraw = choice == ReviewChoice.WITHDRAW
        for target in (pid, uuid4()):
            result = client.post(
                f"proposals/{target}/" + ("withdraw" if withdraw else "review"),
                json={} if withdraw else {"choice": choice.value},
                headers={"Idempotency-Key": str(uuid4())},
            )
            assert result.status_code == (403 if loss == "scope" else 404)
            code = "PERMISSION_DENIED" if loss == "scope" else "RESOURCE_UNAVAILABLE"
            assert result.json() == {"error": {"code": code, "retryable": False}}
            assert snapshot(runtime.root) == before


@pytest.mark.parametrize("choice", [ReviewChoice.REJECT, ReviewChoice.WITHDRAW])
def test_inactive_source_is_still_readable(runtime: Runtime, choice: ReviewChoice) -> None:
    source = runtime.event(manual_facts(FACT))
    pid = pending(runtime, source)
    runtime.retract(source)
    life = local_lifecycle(runtime.executor, runtime.registry)
    result = life.review(runtime.user, "cleanup", runtime.scope, pid, choice)
    assert result.result.outcome == ("rejected" if choice == ReviewChoice.REJECT else "withdrawn")
    runtime.grants[:] = [g for g in runtime.grants if g.action != Action.READ]
    before = snapshot(runtime.root)
    assert life.review(runtime.user, "cleanup", runtime.scope, pid, choice) == result
    assert snapshot(runtime.root) == before
