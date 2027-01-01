"""Issue #7 A3: capture scope by marker file, link checks and the kill switch."""

import os
import uuid
from pathlib import Path, PurePosixPath

import pytest

from zaevis.domain.capture_scope import (
    CaptureMarker,
    MarkerError,
    Reason,
    decide,
    ignored,
    parse_marker,
)
from zaevis.infrastructure.capture_scope import KILL_SWITCH_NAME, scope_for

PROJECT = uuid.UUID("00000000-0000-4000-8000-000000000002")


def marker(root: Path, text: str) -> None:
    (root / ".zaevis.toml").write_text(text, encoding="utf-8")


def test_parse_marker_strict() -> None:
    m = parse_marker(f'capture = "on"\nproject_id = "{PROJECT}"\nignore = ["secrets/**", "*.sqlite"]\n'.encode())
    assert m == CaptureMarker(True, PROJECT, ("secrets/**", "*.sqlite"))
    assert parse_marker(b"") == CaptureMarker(True, None, ())
    for bad in (
        b'capture = "maybe"',
        b'extra = 1',
        b'project_id = "not-a-uuid"',
        b'project_id = 3',
        b'ignore = "secrets/**"',
        b'ignore = ["../outside"]',
        b'ignore = ["/abs"]',
        b'ignore = [""]',
        b"not = toml = at all",
        b"\xff\xfe",
        b"#" * (8 * 1024 + 1),
    ):
        with pytest.raises(MarkerError):
            parse_marker(bad)


@pytest.mark.parametrize(
    ("path", "patterns", "expected"),
    [
        ("secrets/a.txt", ("secrets/**",), True),
        ("src/secrets/a.txt", ("secrets/**",), False),  # anchored: has a '/'
        ("src/db.sqlite", ("*.sqlite",), True),  # unanchored name: any depth
        ("build/out/x.js", ("build/",), True),
        ("a/b/c.log", ("**/*.log",), True),
        ("notes.md", ("*.log",), False),
        (".env", (), True),  # built-in
        ("app/.env.local", (), True),
        ("keys/server.pem", (), True),
        (".git/config", (), True),
        ("src/main.py", (), False),
    ],
)
def test_ignore_patterns(path: str, patterns: tuple[str, ...], expected: bool) -> None:
    assert ignored(PurePosixPath(path), patterns) is expected


def test_decide_reasons() -> None:
    on = CaptureMarker(True, PROJECT, ("private/**",))
    assert decide(on, PurePosixPath("src/a.py")).allowed
    assert decide(on, PurePosixPath(".")).allowed, "cwd events (prompts) are allowed in an opted-in project"
    assert decide(None, PurePosixPath("a")).reason is Reason.NO_MARKER
    assert decide(CaptureMarker(False, PROJECT, ()), PurePosixPath("a")).reason is Reason.MARKER_OFF
    assert decide(on, None).reason is Reason.OUTSIDE
    assert decide(on, PurePosixPath("private/x")).reason is Reason.IGNORED
    assert decide(on, PurePosixPath("src/a.py"), kill_switch=True).reason is Reason.KILL_SWITCH


def test_no_marker_means_no_capture(tmp_path: Path) -> None:
    (tmp_path / "work").mkdir()
    state = tmp_path / "state"
    state.mkdir()
    assert scope_for(tmp_path / "work", None, state).reason is Reason.NO_MARKER


def test_nearest_marker_wins_and_paths_resolve(tmp_path: Path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    outer = tmp_path / "outer"
    inner = outer / "inner"
    (inner / "src").mkdir(parents=True)
    marker(outer, 'capture = "on"')
    marker(inner, f'capture = "off"\nproject_id = "{PROJECT}"')
    assert scope_for(outer, Path("a.txt"), state).allowed
    d = scope_for(inner / "src", Path("x.py"), state)
    assert d.reason is Reason.MARKER_OFF and d.project_id == PROJECT


def test_symlink_out_of_the_project_is_outside(tmp_path: Path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    secret_dir = tmp_path / "elsewhere"
    secret_dir.mkdir()
    (secret_dir / "data.txt").write_text("synthetic", encoding="utf-8")
    marker(project, 'capture = "on"')
    os.symlink(secret_dir, project / "link")
    d = scope_for(project, Path("link/data.txt"), state)
    assert d.reason is Reason.OUTSIDE
    assert scope_for(project, secret_dir / "data.txt", state).reason is Reason.OUTSIDE


def test_marker_must_be_a_regular_file(tmp_path: Path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    real = tmp_path / "real.toml"
    real.write_text('capture = "on"', encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    os.symlink(real, project / ".zaevis.toml")
    assert scope_for(project, None, state).reason is Reason.INVALID_MARKER
    other = tmp_path / "other"
    other.mkdir()
    marker(other, 'capture = "sometimes"')
    assert scope_for(other, None, state).reason is Reason.INVALID_MARKER


def test_kill_switch_stops_everything(tmp_path: Path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    marker(project, 'capture = "on"')
    assert scope_for(project, None, state).allowed
    (state / KILL_SWITCH_NAME).write_text("", encoding="utf-8")
    assert scope_for(project, None, state).reason is Reason.KILL_SWITCH


def test_ignored_file_inside_project(tmp_path: Path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    project = tmp_path / "project"
    (project / "secrets").mkdir(parents=True)
    marker(project, 'ignore = ["secrets/**"]')
    assert scope_for(project, Path("secrets/token.txt"), state).reason is Reason.IGNORED
    assert scope_for(project, Path(".env"), state).reason is Reason.IGNORED
    assert scope_for(project, Path("README.md"), state).allowed
