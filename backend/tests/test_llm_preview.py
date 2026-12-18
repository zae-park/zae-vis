import os
import subprocess
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from fastapi.encoders import jsonable_encoder
from test_extraction import Runtime
from test_llm_provider import FACT, TEXT, response
from test_phase1_integration import serve_runtime
from test_review_ui import identities

from zaevis.adapters.providers.offline import FakeProvider
from zaevis.domain.core import Scope
from zaevis.infrastructure.llm_preview import OfflineFixture
from zaevis.infrastructure.sqlite import transaction

pytest_plugins = ("test_extraction",)


def counts(runtime: Runtime) -> list[int]:
    with transaction(runtime.executor.database_path) as db:
        return [
            int(db.execute("SELECT count(*) FROM " + name).fetchone()[0])
            for name in (
                "knowledge_proposal",
                "knowledge_asset",
                "command_receipt",
                "command_audit",
                "outbox_event",
            )
        ]


def test_preview_restrictions(runtime: Runtime) -> None:
    token = str(uuid4())
    ref = runtime.event(TEXT.encode())
    fixture = OfflineFixture(runtime.scope, ref, FakeProvider(response(FACT)))
    path = f"/v2/workspaces/{runtime.scope.workspace_id}/review/llm-preview"
    headers = {"Authorization": "Bearer " + token}
    body = {"id": str(uuid4()), "source": jsonable_encoder(ref)}
    params = {"project_id": str(runtime.scope.project_id)}
    before = counts(runtime)
    with serve_runtime(runtime.executor, identities(runtime, token), runtime.registry) as url:
        assert (
            httpx.post(url + path, headers=headers, json=body, params=params, trust_env=False).status_code == 404
        )
    with (
        serve_runtime(
            runtime.executor, identities(runtime, token), runtime.registry, offline_fixture=fixture
        ) as url,
        httpx.Client(base_url=url, trust_env=False, headers=headers) as client,
    ):
        with patch.object(FakeProvider, "complete") as call:
            assert client.post(path, json=body).status_code == 404
            assert (
                client.post(path, json={**body, "url": "https://invalid.test"}, params=params).status_code == 422
            )
            assert (
                client.post(
                    path, json=body, params=params, headers={"Authorization": "Bearer invalid"}
                ).status_code
                == 401
            )
            call.assert_not_called()
        result = client.post(path, json=body, params=params)
        assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
        assert result.json()["report"]["candidates"][0]["recommendation"] == "hold"
        assert "credentials" not in result.text and "prompt_version" not in result.text
        assert (
            client.post(
                path.replace("llm-preview", "submit"),
                json=result.json(),
                params=params,
                headers={"Idempotency-Key": str(uuid4())},
            ).status_code
            == 422
        )
        assert before == counts(runtime)
        runtime.grants.clear()
        with patch.object(FakeProvider, "complete") as call:
            assert client.post(path, json=body, params=params).status_code == 404
            call.assert_not_called()


@pytest.mark.skipif(not os.getenv("PHASE1_BROWSER_SCREENSHOTS"), reason="requires Chromium")
def test_llm_browser(runtime: Runtime) -> None:
    scope = Scope(runtime.user.workspace_id)
    fixture = OfflineFixture(scope, runtime.event(TEXT.encode(), scope=scope), FakeProvider(response(FACT)))
    before = counts(runtime)
    token = str(uuid4())
    with serve_runtime(
        runtime.executor, identities(runtime, token), runtime.registry, offline_fixture=fixture
    ) as url:
        subprocess.run(
            ["node", "llm.cjs"],
            cwd=Path(__file__).parent / "browser",
            check=True,
            timeout=60,
            env={**os.environ, "REVIEW_TOKEN": token, "REVIEW_URL": url},
        )
    assert before == counts(runtime)
