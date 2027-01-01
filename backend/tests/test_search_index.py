"""Issue #7 A13 + A9: derived trigram index and usage-based ranking. Synthetic data only."""

import os
import sqlite3
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from test_agent_access import Client
from test_context_required import approve

from zaevis.domain.core import Actor, ActorKind
from zaevis.infrastructure.search_index import (
    HALF_LIFE_DAYS,
    Hit,
    rebuild,
    record_use,
    search,
    usage_factor,
)

pytest_plugins = ("test_agent_access",)
NOW = datetime(2027, 1, 1, tzinfo=UTC)


def ids(hits: tuple[Hit, ...]) -> list[UUID]:
    return [h.asset_id for h in hits]


def test_korean_substrings_and_short_words(client: Client, tmp_path: Path) -> None:
    r = client.runtime
    test = approve(client, r.scope, "배포 전에 통합 테스트를 실행한다")
    minutes = approve(client, r.scope, "회의록은 매주 금요일에 정리한다")
    index = tmp_path / "search.sqlite"
    assert rebuild(r.executor, r.user, r.scope, index) == 2
    assert ids(search(r.executor, r.user, r.scope, index, "테스트", now=NOW)) == [test]
    assert ids(search(r.executor, r.user, r.scope, index, "통합테스트", now=NOW)) == []  # no spacing magic
    assert ids(search(r.executor, r.user, r.scope, index, "회의", now=NOW)) == [minutes], "two-letter words"
    assert ids(search(r.executor, r.user, r.scope, index, "금요일 회의", now=NOW)) == [minutes]
    assert ids(search(r.executor, r.user, r.scope, index, "금요일 배포", now=NOW)) == [], "all words must match"
    # Every string field is indexed (the helper sets applicability "release" on both), case-folded.
    assert set(ids(search(r.executor, r.user, r.scope, index, "RELEASE", now=NOW))) == {test, minutes}
    assert search(r.executor, r.user, r.scope, index, "   ", now=NOW) == ()
    assert ids(search(r.executor, r.user, r.scope, index, 'x" OR "배포', now=NOW)) == [], "query is data, not FTS syntax"
    if os.name == "posix":
        assert stat.S_IMODE(index.stat().st_mode) == 0o600


def test_usage_reorders_but_never_hides(client: Client, tmp_path: Path) -> None:
    r = client.runtime
    a = approve(client, r.scope, "배포 체크리스트 A")
    b = approve(client, r.scope, "배포 체크리스트 B")
    index = tmp_path / "i.sqlite"
    rebuild(r.executor, r.user, r.scope, index)
    first = search(r.executor, r.user, r.scope, index, "체크리스트", now=NOW)
    assert set(ids(first)) == {a, b} and all(h.usage == 1.0 for h in first)
    for _ in range(5):
        record_use(index, (b,), NOW - timedelta(days=1))
    ranked = search(r.executor, r.user, r.scope, index, "체크리스트", now=NOW)
    assert ids(ranked) == [b, a] and ranked[0].usage > 1.0 and ranked[1].usage == 1.0
    much_later = search(r.executor, r.user, r.scope, index, "체크리스트", now=NOW + timedelta(days=3650))
    assert set(ids(much_later)) == {a, b}, "old, unused knowledge is still found"
    rebuild(r.executor, r.user, r.scope, index)
    assert ids(search(r.executor, r.user, r.scope, index, "체크리스트", now=NOW)) == [b, a], "rebuild keeps usage"


def test_usage_factor_decays() -> None:
    assert usage_factor(0, None, NOW) == 1.0
    fresh = usage_factor(20, NOW, NOW)
    half = usage_factor(20, NOW - timedelta(days=HALF_LIFE_DAYS), NOW)
    assert fresh == pytest.approx(1.5) and half == pytest.approx(1.25)
    assert 1.0 < usage_factor(1, NOW, NOW) < fresh
    assert usage_factor(5, NOW - timedelta(days=3650), NOW) == pytest.approx(1.0, abs=1e-6)


def test_scope_permission_and_stale_rows(client: Client, tmp_path: Path) -> None:
    r = client.runtime
    mine = approve(client, r.scope, "배포 규칙 하나")
    approve(client, r.other, "배포 규칙 다른 프로젝트")
    index = tmp_path / "i.sqlite"
    rebuild(r.executor, r.user, r.scope, index)
    assert ids(search(r.executor, r.user, r.scope, index, "배포", now=NOW)) == [mine]
    assert search(r.executor, r.user, r.other, index, "배포", now=NOW) == (), "an index answers only its own scope"
    stranger = Actor(uuid4(), r.scope.workspace_id, ActorKind.USER)
    with pytest.raises(PermissionError):
        search(r.executor, stranger, r.scope, index, "배포", now=NOW)
    with pytest.raises(PermissionError):
        search(r.executor, stranger, r.scope, tmp_path / "missing.sqlite", "배포", now=NOW)
    with pytest.raises(PermissionError):
        rebuild(r.executor, stranger, r.scope, tmp_path / "other.sqlite")
    assert not (tmp_path / "other.sqlite").exists()
    # A new revision makes the indexed row stale: it is dropped until the index is rebuilt.
    approve(client, r.scope, "배포 규칙 둘", target=mine)
    assert search(r.executor, r.user, r.scope, index, "배포", now=NOW) == ()
    rebuild(r.executor, r.user, r.scope, index)
    (hit,) = search(r.executor, r.user, r.scope, index, "배포", now=NOW)
    assert hit.asset_id == mine and hit.revision == 2


def test_index_is_separate_and_disposable(client: Client, tmp_path: Path) -> None:
    r = client.runtime
    approve(client, r.scope, "배포 전에 통합 테스트를 실행한다")
    index = tmp_path / "i.sqlite"
    rebuild(r.executor, r.user, r.scope, index)
    with sqlite3.connect(r.executor.database_path) as canonical:
        tables = {row[0] for row in canonical.execute("SELECT name FROM sqlite_master")}
    assert not any("fts" in t or t == "usage" for t in tables), "nothing is added to the canonical store"
    index.write_bytes(b"not a database")
    assert rebuild(r.executor, r.user, r.scope, index) == 1, "a broken index is simply rebuilt"
    assert not index.with_name(index.name + ".tmp").exists()
