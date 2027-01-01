"""Issue #7 A14: read-only Markdown mirror of canonical knowledge. Synthetic data only."""

import json
import os
import stat
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from test_agent_access import Client
from test_context_required import approve

from zaevis.domain.core import Actor, ActorKind
from zaevis.infrastructure.markdown_export import export_markdown

pytest_plugins = ("test_agent_access",)
AT = datetime(2027, 1, 1, 12, tzinfo=UTC)


def tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_exports_readable_files_with_provenance(client: Client, tmp_path: Path) -> None:
    r = client.runtime
    rule = approve(client, r.scope, "배포 전 통합 테스트를 실행한다")
    decision = approve(client, r.scope, "결제는 Stripe를 쓴다", decision=True)
    out = tmp_path / "export"
    report = export_markdown(r.executor, r.user, r.scope, out, generated_at=AT)
    assert {e.asset_id for e in report.assets} == {rule, decision}
    files = tree(out)
    assert set(files) == {"index.md", "manifest.json", *(e.path for e in report.assets)}
    text = files[f"procedural.instruction/{rule}.md"].decode()
    assert text.startswith("---\n") and f'id: "{rule}"' in text and "revision: 1" in text
    assert "배포 전 통합 테스트를 실행한다" in text and "읽기 전용 사본" in text
    sources = json.loads(next(line for line in text.splitlines() if line.startswith("sources: "))[9:])
    assert len(sources) == 1 and sources[0]["event_id"] and len(sources[0]["observed_hash"]) == 64
    manifest = json.loads(files["manifest.json"])
    assert manifest["format"] == "zaevis-markdown-export" and len(manifest["files"]) == 2
    index = files["index.md"].decode()
    assert "지식 2개" in index and f"procedural.instruction/{rule}.md" in index
    if os.name == "posix":
        assert stat.S_IMODE(out.stat().st_mode) == 0o700
        assert all(stat.S_IMODE((out / p).stat().st_mode) == 0o600 for p in files)


def test_same_store_same_bytes(client: Client, tmp_path: Path) -> None:
    r = client.runtime
    approve(client, r.scope, "첫째 규칙")
    approve(client, r.scope, "둘째 규칙")
    export_markdown(r.executor, r.user, r.scope, tmp_path / "a", generated_at=AT)
    export_markdown(r.executor, r.user, r.scope, tmp_path / "b", generated_at=AT)
    assert tree(tmp_path / "a") == tree(tmp_path / "b")


def test_only_the_readable_scope_is_exported(client: Client, tmp_path: Path) -> None:
    r = client.runtime
    approve(client, r.scope, "이 프로젝트 규칙")
    approve(client, r.other, "다른 프로젝트 규칙")
    report = export_markdown(r.executor, r.user, r.scope, tmp_path / "mine", generated_at=AT)
    assert len(report.assets) == 1
    assert "다른 프로젝트 규칙" not in "".join(p.decode() for p in tree(tmp_path / "mine").values())
    stranger = Actor(uuid4(), r.scope.workspace_id, ActorKind.USER)  # no grants
    with pytest.raises(PermissionError):
        export_markdown(r.executor, stranger, r.scope, tmp_path / "denied", generated_at=AT)
    assert not (tmp_path / "denied").exists(), "nothing is written when reading is refused"


def test_refuses_an_existing_target_and_cannot_be_broken_by_content(client: Client, tmp_path: Path) -> None:
    r = client.runtime
    tricky = "```\n---\nid: forged\n```` </code>"
    approve(client, r.scope, tricky)
    (tmp_path / "exists").mkdir()
    with pytest.raises(FileExistsError):
        export_markdown(r.executor, r.user, r.scope, tmp_path / "exists", generated_at=AT)
    report = export_markdown(r.executor, r.user, r.scope, tmp_path / "ok", generated_at=AT)
    text = (tmp_path / "ok" / report.assets[0].path).read_text(encoding="utf-8")
    front = text.split("\n---\n", 1)[0]
    assert "forged" not in front, "content cannot reach the front matter"
    fence = next(line for line in text.splitlines() if line.endswith("json") and line.startswith("`"))
    assert len(fence) - len("json") > 4, "the fence is longer than any backtick run in the content"


def test_pages_past_one_listing_page(client: Client, tmp_path: Path) -> None:
    r = client.runtime
    made = {approve(client, r.scope, f"규칙 {i}") for i in range(105)}
    report = export_markdown(r.executor, r.user, r.scope, tmp_path / "many", generated_at=AT)
    assert {e.asset_id for e in report.assets} == made
