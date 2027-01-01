"""File lookups for capture scope (issue #7 A3): nearest marker, link checks, kill switch.

The rules themselves are in domain/capture_scope.py. Nothing here writes; a caller (a hook or
a collector) asks for a ScopeDecision before it stores anything about an event.
"""

import os
import stat
from pathlib import Path, PurePosixPath

from zaevis.domain.capture_scope import (
    MARKER_NAME,
    MAX_MARKER_BYTES,
    CaptureMarker,
    MarkerError,
    Reason,
    ScopeDecision,
    decide,
    parse_marker,
)

KILL_SWITCH_NAME = "capture.off"


def kill_switch_on(state_dir: Path) -> bool:
    """A plain file <state dir>/capture.off stops every capture at once (issue #7 A3)."""
    return (state_dir / KILL_SWITCH_NAME).exists()


def read_marker(path: Path) -> CaptureMarker:
    """Only a regular file, not a link, at most MAX_MARKER_BYTES."""
    try:
        info = path.lstat()
    except OSError as error:
        raise MarkerError() from error
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_MARKER_BYTES:
        raise MarkerError()
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError as error:
        raise MarkerError() from error
    with os.fdopen(fd, "rb") as stream:
        data = stream.read(MAX_MARKER_BYTES + 1)
    return parse_marker(data)


def find_marker(start: Path) -> Path | None:
    """The nearest .zaevis.toml from start (resolved) up to the filesystem root."""
    current = start.resolve()
    if not current.is_dir():
        current = current.parent
    for directory in (current, *current.parents):
        candidate = directory / MARKER_NAME
        if candidate.exists() or candidate.is_symlink():
            return candidate
    return None


def _inside(root: Path, target: Path) -> PurePosixPath | None:
    try:
        return PurePosixPath(target.relative_to(root).as_posix())
    except ValueError:
        return None


def scope_for(cwd: Path, path: Path | None, state_dir: Path) -> ScopeDecision:
    """Decide whether an event may be captured.

    cwd: the agent session's working directory. path: the file the event touches, if any
    (relative paths are taken from cwd). Both are resolved, so a symlink inside the project
    that points elsewhere counts as outside.
    """
    if kill_switch_on(state_dir):
        return decide(None, None, kill_switch=True)
    marker_path = find_marker(cwd)
    if marker_path is None:
        return decide(None, None)
    try:
        marker = read_marker(marker_path)
    except MarkerError:
        return ScopeDecision(False, Reason.INVALID_MARKER)
    root = marker_path.parent.resolve()
    target = (cwd / path if path is not None and not path.is_absolute() else path or cwd).resolve()
    return decide(marker, _inside(root, target))
