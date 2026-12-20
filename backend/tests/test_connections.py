import os
import subprocess
from pathlib import Path

import pytest
from test_agent_access import Client
from test_agent_http import headers, http
from test_agent_identity import USER, Rig

pytest_plugins = ("test_agent_access",)


def test_management_requires_manager(client: Client, rig: Rig) -> None:
    w = client.runtime.scope.workspace_id
    with http(client, rig) as web:
        data = {"workspace_id": str(w), "operation": "list"}
        assert web.post("/v2/connections", json=data, headers=headers(client)).status_code == 403
        user = {"Authorization": "Bearer " + USER.value}
        result = web.post("/v2/connections", json=data, headers=user)
        assert result.status_code == 200 and client.key.value not in result.text
        assert set(result.json()["connections"][0]) == {"id", "generation", "active", "grants"}
        assert (
            web.post(
                "/v2/connections",
                json={**data, "operation": "rotate", "profile_id": str(client.profile.id), "generation": 5},
                headers=user,
            ).status_code
            == 403
        )


@pytest.mark.skipif(not os.getenv("PHASE1_BROWSER_SCREENSHOTS"), reason="requires Chromium")
def test_management_browser(client: Client, rig: Rig) -> None:
    with http(client, rig) as web:
        subprocess.run(
            ["node", "connections.cjs"],
            cwd=Path(__file__).parent / "browser",
            timeout=35,
            check=True,
            env={
                **os.environ,
                "BASE": str(web.base_url).rstrip("/"),
                "USER_TOKEN": USER.value,
                "WORKSPACE": str(client.runtime.scope.workspace_id),
                "PROJECT": str(client.runtime.scope.project_id),
            },
        )
