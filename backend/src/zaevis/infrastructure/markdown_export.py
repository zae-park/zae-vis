"""Read-only Markdown mirror of canonical knowledge (issue #7 A14). Reference implementation.

Writes one file per knowledge asset under a new directory, for people to read, diff or keep in
git. It is a mirror, never a source: nothing is imported back from it (re-entry goes through
the collector path). The canonical store stays SQLite.

- One authorized snapshot: executor.read(actor, scope, ...) checks READ on the scope, so only
  what the actor may read is exported. Child scopes are not walked; export each scope you want.
- Deterministic: same store + same generated_at -> identical bytes (sorted keys and files), so
  a git diff shows only real changes.
- Safe to write: the target directory must not exist yet; files are 0600 in a 0700 directory;
  file names come from validated type ids and UUIDs, never from content.
- Content is shown as JSON in a fenced block whose fence is longer than any backtick run in it,
  so stored text cannot break out of the block.
"""

import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import UUID

from zaevis.domain.core import Actor, Scope
from zaevis.domain.knowledge import AssetRevision, KnowledgeAsset, LifecycleState
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.ports.command import CommandSession

PAGE = 100  # list_assets accepts 1..101
MAX_ASSETS = 100_000
_TYPE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")


@dataclass(frozen=True, slots=True)
class ExportedAsset:
    path: str  # relative, "/"-separated
    asset_id: UUID
    revision: int
    sha256: str


@dataclass(frozen=True, slots=True)
class ExportReport:
    directory: Path
    assets: tuple[ExportedAsset, ...]
    skipped_archived: int


def _collect(session: CommandSession, scope: Scope, include_archived: bool) -> tuple[list[tuple[KnowledgeAsset, AssetRevision]], int]:
    rows: list[tuple[KnowledgeAsset, AssetRevision]] = []
    skipped = 0
    after: UUID | None = None
    while True:
        page = session.knowledge.list_assets(scope, after, PAGE)
        for asset in page:
            if asset.lifecycle != LifecycleState.ACTIVE and not include_archived:
                skipped += 1
                continue
            revision = session.knowledge.get_revision(asset.id, asset.current_revision, scope)
            if revision is not None:
                rows.append((asset, revision))
            if len(rows) > MAX_ASSETS:
                raise ValueError("LIMIT")
        if len(page) < PAGE:
            return rows, skipped
        after = page[-1].id


def _quote(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def _fence(text: str) -> str:
    longest = max((len(m.group(0)) for m in re.finditer(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def render_asset(asset: KnowledgeAsset, revision: AssetRevision) -> str:
    c = revision.candidate
    content = json.loads(c.content.payload_json)
    body = json.dumps(content, ensure_ascii=False, sort_keys=True, indent=2)
    fence = _fence(body)
    sources = [
        {
            "event_id": str(s.event_id) if s.event_id else None,
            "artifact_version_id": str(s.artifact_version_id) if s.artifact_version_id else None,
            "locator": s.locator,
            "observed_hash": s.observed_hash,
        }
        for s in c.sources
    ]
    sources.sort(key=lambda s: json.dumps(s, sort_keys=True))
    front = [
        "---",
        f"id: {_quote(str(asset.id))}",
        f"type: {_quote(asset.type_id)}",
        f"schema_version: {c.content.schema_version}",
        f"revision: {revision.revision}",
        f"lifecycle: {_quote(asset.lifecycle.value)}",
        f"epistemic_state: {_quote(c.epistemic_state.value)}",
        f"valid_from: {_quote(_iso(c.validity.valid_from))}",
        f"valid_until: {_quote(_iso(c.validity.valid_until))}",
        f"reviewed_at: {_quote(_iso(revision.review.reviewed_at))}",
        f"workspace_id: {_quote(str(asset.scope.workspace_id))}",
        f"project_id: {_quote(str(asset.scope.project_id) if asset.scope.project_id else None)}",
        f"sources: {json.dumps(sources, ensure_ascii=False, sort_keys=True)}",
        "---",
        "",
        f"# {asset.type_id} · {asset.id}",
        "",
        "이 파일은 zaevis 정본의 읽기 전용 사본입니다. 고쳐도 정본에는 반영되지 않습니다.",
        "",
        f"{fence}json",
        body,
        fence,
        "",
    ]
    return "\n".join(front)


def _write(directory: int, name: str, data: bytes) -> None:
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600, dir_fd=directory)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def export_markdown(
    executor: SQLiteCommandExecutor,
    actor: Actor,
    scope: Scope,
    target: Path,
    *,
    generated_at: datetime,
    include_archived: bool = False,
) -> ExportReport:
    """Export the knowledge assets of exactly `scope` into a new directory `target`."""
    if target.exists() or target.is_symlink():
        raise FileExistsError("export into a new directory")
    rows, skipped = executor.read(actor, scope, lambda s: _collect(s, scope, include_archived))
    target.mkdir(mode=0o700, parents=False)
    exported: list[ExportedAsset] = []
    root = os.open(target, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0))
    try:
        made: dict[str, int] = {}
        for asset, revision in sorted(rows, key=lambda r: (r[0].type_id, str(r[0].id))):
            if not _TYPE.fullmatch(asset.type_id):
                raise ValueError("unexpected type id")
            if asset.type_id not in made:
                os.mkdir(asset.type_id, 0o700, dir_fd=root)
                made[asset.type_id] = os.open(asset.type_id, os.O_RDONLY | os.O_DIRECTORY, dir_fd=root)
            data = render_asset(asset, revision).encode()
            _write(made[asset.type_id], f"{asset.id}.md", data)
            exported.append(ExportedAsset(f"{asset.type_id}/{asset.id}.md", asset.id, revision.revision, hashlib.sha256(data).hexdigest()))
        for fd in made.values():
            os.close(fd)
        index = [
            "# zaevis 지식 사본",
            "",
            f"- 범위: workspace {scope.workspace_id}" + (f" · project {scope.project_id}" if scope.project_id else ""),
            f"- 만든 시각: {generated_at.isoformat()}",
            f"- 지식 {len(exported)}개" + (f" · 보관된 것 {skipped}개 제외" if skipped else ""),
            "- 읽기 전용 사본입니다. 고쳐도 정본에는 반영되지 않습니다.",
            "",
            *(f"- [{e.path}]({e.path}) · {e.revision}판" for e in exported),
            "",
        ]
        _write(root, "index.md", "\n".join(index).encode())
        manifest = {
            "format": "zaevis-markdown-export",
            "version": 1,
            "generated_at": generated_at.isoformat(),
            "scope": {"workspace_id": str(scope.workspace_id), "project_id": str(scope.project_id) if scope.project_id else None},
            "files": [{"path": e.path, "asset_id": str(e.asset_id), "revision": e.revision, "sha256": e.sha256} for e in exported],
        }
        _write(root, "manifest.json", (json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode())
    finally:
        os.close(root)
    return ExportReport(target, tuple(exported), skipped)
