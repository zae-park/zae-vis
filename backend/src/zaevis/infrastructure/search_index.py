"""Derived full-text index with usage-based ranking (issue #7 A13 + A9). Reference implementation.

A separate SQLite file next to the canonical store, never the store itself:
- It is derived. Delete it and rebuild() makes it again from canonical knowledge; nothing in
  the canonical database or its migrations changes.
- Korean and other CJK text: FTS5 trigram tokenizer (SQLite >= 3.34), so substrings match
  without a morphological analyser. Query words of one or two characters (회의, 배포 — common in
  Korean) are too short for trigrams and are matched as substrings instead.
- A9 decay: each hit's text score is multiplied by a usage factor from recorded use (how often,
  how recently; half-life 30 days). It only reorders. Nothing is hidden, archived or deleted
  because it is old or unused.

Every search goes through executor.read(actor, scope, ...): READ is checked on the scope, and
each hit is checked against the canonical store (still active, same revision) in the same
snapshot, so a stale or out-of-scope index row never reaches the caller. The index file holds
knowledge text: 0600 where file modes exist.

Usage counts are the one thing not derived from the canonical store. They are a local ranking
hint: rebuild() keeps them for assets that still exist; losing the file only resets ranking.
"""

import json
import math
import os
import re
import sqlite3
import unicodedata
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import UUID

from zaevis.domain.core import Actor, Scope
from zaevis.domain.knowledge import LifecycleState
from zaevis.infrastructure.command import SQLiteCommandExecutor
from zaevis.ports.command import CommandSession

FORMAT = 1
PAGE = 100  # list_assets accepts 1..101
MAX_ASSETS = 100_000
MAX_QUERY = 200
MAX_TERMS = 8
HALF_LIFE_DAYS = 30.0
USAGE_WEIGHT = 0.5  # a much-used, recent asset scores up to 1.5x; an unused one 1x

_SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE docs(
  rowid INTEGER PRIMARY KEY, asset_id TEXT NOT NULL UNIQUE, revision INTEGER NOT NULL,
  type_id TEXT NOT NULL, workspace_id TEXT NOT NULL, project_id TEXT, task_id TEXT, text TEXT NOT NULL);
CREATE VIRTUAL TABLE docs_fts USING fts5(text, content='docs', content_rowid='rowid', tokenize='trigram');
CREATE TABLE usage(asset_id TEXT PRIMARY KEY, uses INTEGER NOT NULL, last_used TEXT NOT NULL);
"""


@dataclass(frozen=True, slots=True)
class Hit:
    asset_id: UUID
    revision: int
    type_id: str
    score: float  # text match (0..1, relative to the best match) x usage factor; only for ordering
    usage: float  # the usage factor used, 1.0 .. 1 + USAGE_WEIGHT


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def _text(payload_json: str) -> str:
    """All string values of a payload, in a stable order, for indexing."""
    out: list[str] = []

    def walk(value: object) -> None:
        if isinstance(value, str):
            out.append(value)
        elif isinstance(value, dict):
            for key in sorted(value):  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType]
                walk(value[key])  # pyright: ignore[reportUnknownArgumentType]
        elif isinstance(value, list):
            for item in value:  # pyright: ignore[reportUnknownVariableType]
                walk(item)  # pyright: ignore[reportUnknownArgumentType]

    walk(json.loads(payload_json))
    return _norm(" ".join(out))


def _scope_key(scope: Scope) -> tuple[str, str | None, str | None]:
    return (str(scope.workspace_id), str(scope.project_id) if scope.project_id else None,
            str(scope.task_id) if scope.task_id else None)


def _collect(session: CommandSession, scope: Scope) -> list[tuple[str, int, str, str]]:
    rows: list[tuple[str, int, str, str]] = []
    after: UUID | None = None
    while True:
        page = session.knowledge.list_assets(scope, after, PAGE)
        for asset in page:
            if asset.lifecycle != LifecycleState.ACTIVE:
                continue
            revision = session.knowledge.get_revision(asset.id, asset.current_revision, scope)
            if revision is not None:
                rows.append((str(asset.id), revision.revision, asset.type_id, _text(revision.candidate.content.payload_json)))
            if len(rows) > MAX_ASSETS:
                raise ValueError("LIMIT")
        if len(page) < PAGE:
            return rows
        after = page[-1].id


def _private(path: Path) -> None:
    if os.name == "posix":
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        os.close(fd)


def rebuild(executor: SQLiteCommandExecutor, actor: Actor, scope: Scope, path: Path) -> int:
    """(Re)build the index for exactly `scope` at `path`. Returns the number of indexed assets.

    Built in a new file and moved into place, so a reader never sees a half-built index.
    Usage counts of assets that are still indexed are carried over.
    """
    rows = executor.read(actor, scope, lambda s: _collect(s, scope))
    usage: list[tuple[str, int, str]] = []
    if path.is_file():
        with closing(sqlite3.connect(path)) as old:
            try:
                usage = old.execute("SELECT asset_id, uses, last_used FROM usage").fetchall()
            except sqlite3.DatabaseError:
                usage = []  # unreadable index: start ranking over
    keep = {r[0] for r in rows}
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    _private(tmp)
    workspace, project, task = _scope_key(scope)
    with closing(sqlite3.connect(tmp)) as db:
        db.executescript(_SCHEMA)
        db.executemany("INSERT INTO meta VALUES (?, ?)", [
            ("format", str(FORMAT)), ("workspace_id", workspace), ("project_id", project or ""), ("task_id", task or ""),
        ])
        db.executemany(
            "INSERT INTO docs(asset_id, revision, type_id, workspace_id, project_id, task_id, text) VALUES (?,?,?,?,?,?,?)",
            [(a, rev, t, workspace, project, task, text) for a, rev, t, text in rows],
        )
        db.execute("INSERT INTO docs_fts(docs_fts) VALUES ('rebuild')")
        db.executemany("INSERT INTO usage VALUES (?, ?, ?)", [u for u in usage if u[0] in keep])
        db.commit()
    os.replace(tmp, path)
    return len(rows)


def usage_factor(uses: int, last_used: datetime | None, now: datetime) -> float:
    """1.0 for never used; up to 1 + USAGE_WEIGHT for frequent, recent use. Decays with a half-life."""
    if uses <= 0 or last_used is None:
        return 1.0
    days = max(0.0, (now - last_used).total_seconds() / 86400)
    recency = 0.5 ** (days / HALF_LIFE_DAYS)
    frequency = min(1.0, math.log1p(uses) / math.log1p(20))
    return 1.0 + USAGE_WEIGHT * recency * frequency


def record_use(path: Path, asset_ids: tuple[UUID, ...], now: datetime) -> None:
    """Note that these assets were used (e.g. put into an agent's context)."""
    with closing(sqlite3.connect(path)) as db:
        db.executemany(
            "INSERT INTO usage VALUES (?, 1, ?) ON CONFLICT(asset_id) DO UPDATE SET uses = uses + 1, last_used = excluded.last_used",
            [(str(a), now.isoformat()) for a in asset_ids],
        )
        db.commit()


def _terms(query: str) -> list[str]:
    words = [w for w in re.split(r"\s+", _norm(query)[:MAX_QUERY]) if w]
    return list(dict.fromkeys(words))[:MAX_TERMS]


def _match(db: sqlite3.Connection, terms: list[str], scope: tuple[str, str | None, str | None]) -> dict[str, tuple[int, str, float]]:
    """asset_id -> (revision, type_id, text score in 0..1). Every term must match (AND)."""
    long = [t for t in terms if len(t) >= 3]
    short = [t for t in terms if len(t) < 3]
    where = "d.workspace_id IS ? AND d.project_id IS ? AND d.task_id IS ?"
    args: list[object] = list(scope)
    for term in short:
        where += " AND instr(d.text, ?) > 0"
        args.append(term)
    if long:
        expression = " AND ".join('"' + t.replace('"', '""') + '"' for t in long)
        sql = f"SELECT d.asset_id, d.revision, d.type_id, -bm25(docs_fts) FROM docs_fts JOIN docs d ON d.rowid = docs_fts.rowid WHERE docs_fts MATCH ? AND {where}"
        rows = db.execute(sql, [expression, *args]).fetchall()
    else:
        sql = f"SELECT d.asset_id, d.revision, d.type_id, 0.0 FROM docs d WHERE {where}"
        rows = db.execute(sql, args).fetchall()
    raw: dict[str, tuple[int, str, float]] = {}
    for asset_id, revision, type_id, bm25 in rows:
        text = db.execute("SELECT text FROM docs WHERE asset_id = ?", (asset_id,)).fetchone()[0]
        occurrences = sum(text.count(t) for t in short)
        raw[asset_id] = (revision, type_id, max(0.0, float(bm25)) + occurrences)
    # Relative to the best match of this query, so the scale does not depend on corpus size.
    best = max((v[2] for v in raw.values()), default=0.0)
    return {a: (rev, t, v / best if best > 0 else 1.0) for a, (rev, t, v) in raw.items()}


def search(executor: SQLiteCommandExecutor, actor: Actor, scope: Scope, path: Path, query: str,
           *, now: datetime, limit: int = 10) -> tuple[Hit, ...]:
    """Search the index of exactly `scope`, ranked by text match x usage factor."""
    if not 1 <= limit <= 100:
        raise ValueError("invalid limit")
    terms = _terms(query)
    if not terms or not path.is_file():
        executor.read(actor, scope, lambda s: None)  # still refuse a reader without READ
        return ()
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
        matched = _match(db, terms, _scope_key(scope))
        usage = {a: (u, datetime.fromisoformat(t)) for a, u, t in db.execute("SELECT asset_id, uses, last_used FROM usage")}

    def verify(session: CommandSession) -> tuple[Hit, ...]:
        hits: list[Hit] = []
        for asset_id, (revision, type_id, text_score) in matched.items():
            asset = session.knowledge.get_asset(UUID(asset_id), scope)
            if asset is None or asset.lifecycle != LifecycleState.ACTIVE or asset.current_revision != revision:
                continue  # stale row: changed, archived or not in this scope any more
            uses, last = usage.get(asset_id, (0, None))
            factor = usage_factor(uses, last, now)
            hits.append(Hit(asset.id, revision, type_id, text_score * factor, factor))
        hits.sort(key=lambda h: (-h.score, str(h.asset_id)))
        return tuple(hits[:limit])

    return executor.read(actor, scope, verify)
