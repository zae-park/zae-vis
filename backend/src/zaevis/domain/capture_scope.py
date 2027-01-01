"""Which captured paths are in scope (issue #7 A3, #6 decision 1). Pure rules, no file access.

A project opts in with a marker file (.zaevis.toml) at its root. No marker means the event is
dropped before it is written anywhere: capture is an allow list, not a deny list. The file
lookup and link checks live in infrastructure/capture_scope.py.

    capture = "on"          # "on" or "off"
    project_id = "<uuid>"   # optional; checked later against the registered producer
    ignore = ["secrets/**", "*.sqlite"]
"""

import re
import tomllib
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from typing import cast
from uuid import UUID

MARKER_NAME = ".zaevis.toml"
MAX_MARKER_BYTES = 8 * 1024
MAX_IGNORE_PATTERNS = 64
MAX_PATTERN_LENGTH = 200

# Always ignored, whatever the marker says: credentials and VCS internals.
BUILTIN_IGNORE: tuple[str, ...] = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "id_rsa*",
    "id_ed25519*",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".git/**",
    MARKER_NAME,
)


class Reason(StrEnum):
    OK = "ok"
    KILL_SWITCH = "kill_switch"  # capture turned off globally
    NO_MARKER = "no_marker"  # no opted-in project above this path
    INVALID_MARKER = "invalid_marker"
    MARKER_OFF = "marker_off"
    OUTSIDE = "outside"  # resolves outside the project (e.g. through a symlink)
    IGNORED = "ignored"


class MarkerError(ValueError):
    def __init__(self) -> None:
        super().__init__("INVALID")


@dataclass(frozen=True, slots=True)
class CaptureMarker:
    capture: bool
    project_id: UUID | None
    ignore: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ScopeDecision:
    allowed: bool
    reason: Reason
    project_id: UUID | None = None
    relative: PurePosixPath | None = None  # path inside the project, when known


_KEYS = {"capture", "project_id", "ignore"}


def _pattern(text: object) -> str:
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_PATTERN_LENGTH:
        raise MarkerError()
    if text.startswith("/") or "\\" in text or "\x00" in text:
        raise MarkerError()
    parts = PurePosixPath(text).parts
    if ".." in parts:
        raise MarkerError()
    return text


def parse_marker(data: bytes) -> CaptureMarker:
    """Strict: unknown keys, wrong types and oversized files are refused rather than guessed."""
    if len(data) > MAX_MARKER_BYTES:
        raise MarkerError()
    try:
        raw = tomllib.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise MarkerError() from error
    if set(raw) - _KEYS:
        raise MarkerError()
    capture = raw.get("capture", "on")
    if capture not in ("on", "off"):
        raise MarkerError()
    project: UUID | None = None
    if "project_id" in raw:
        value = raw["project_id"]
        if not isinstance(value, str):
            raise MarkerError()
        try:
            project = UUID(value)
        except ValueError as error:
            raise MarkerError() from error
    patterns: object = raw.get("ignore", [])
    if not isinstance(patterns, list):
        raise MarkerError()
    items = cast(list[object], patterns)
    if len(items) > MAX_IGNORE_PATTERNS:
        raise MarkerError()
    ignore = tuple(_pattern(p) for p in items)
    return CaptureMarker(capture == "on", project, ignore)


def _glob_regex(pattern: str) -> re.Pattern[str]:
    """gitignore-like: '**' spans directories, '*' and '?' stay within one segment.

    A pattern without '/' matches the name at any depth; one with '/' is anchored to the
    project root. A trailing '/' or '/**' matches everything below that directory.
    """
    anchored = "/" in pattern.rstrip("/")
    body = pattern.rstrip("/") + ("/**" if pattern.endswith("/") else "")
    out: list[str] = []
    i = 0
    while i < len(body):
        if body.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif body.startswith("**", i):
            out.append(".*")
            i += 2
        elif body[i] == "*":
            out.append("[^/]*")
            i += 1
        elif body[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(body[i]))
            i += 1
    prefix = "" if anchored else "(?:.*/)?"
    return re.compile(f"{prefix}{''.join(out)}(?:/.*)?")


def ignored(relative: PurePosixPath, patterns: tuple[str, ...]) -> bool:
    text = relative.as_posix()
    return any(_glob_regex(p).fullmatch(text) for p in (*BUILTIN_IGNORE, *patterns))


def decide(marker: CaptureMarker | None, relative: PurePosixPath | None, *, kill_switch: bool = False) -> ScopeDecision:
    """relative: the event's path inside the marker's project, or None when it resolved outside.

    For events without a file (a prompt), pass PurePosixPath(".") for the session's cwd.
    """
    if kill_switch:
        return ScopeDecision(False, Reason.KILL_SWITCH)
    if marker is None:
        return ScopeDecision(False, Reason.NO_MARKER)
    if not marker.capture:
        return ScopeDecision(False, Reason.MARKER_OFF, marker.project_id)
    if relative is None:
        return ScopeDecision(False, Reason.OUTSIDE, marker.project_id)
    if relative != PurePosixPath(".") and ignored(relative, marker.ignore):
        return ScopeDecision(False, Reason.IGNORED, marker.project_id, relative)
    return ScopeDecision(True, Reason.OK, marker.project_id, relative)
