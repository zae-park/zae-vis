"""Read-only inspection of supported legacy worklog layouts."""

import hashlib
import re
from datetime import date
from pathlib import Path

from zaevis.domain.legacy import ImportFinding, ImportItem
from zaevis.infrastructure.managed_files import (
    checked_root,
    open_relative,
    relative_parts,
)

_ROOTS = {"sources", "inbox", "processed", "log", "projects", "summaries"}
_TEXT_LIMIT = 8 * 1024 * 1024
_AUDIO_LIMIT = 128 * 1024 * 1024
_SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"(?:api[_-]?key|token|password|authorization)\s*[:=]\s*\S+",
    re.IGNORECASE,
)
_AUDIO = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4",
          ".flac": "audio/flac", ".ogg": "audio/ogg"}


def _media(parts: tuple[str, ...]) -> tuple[str, str] | None:
    category, name = parts[0], parts[-1]
    if len(parts) < 2 or name.startswith((".", "_")):
        return None
    extension = Path(name).suffix.lower()
    media = {".md": "text/markdown", ".txt": "text/plain"}.get(extension)
    if category == "sources" and len(parts) == 3 and re.fullmatch(r"[a-zA-Z0-9_-]+", parts[1]):
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", name) is None:
            return None
        date.fromisoformat(name[:-3])
        return category, "text/markdown"
    if category in {"inbox", "processed"} and len(parts) == 3:
        if parts[1] in {"transcripts", "claude-sessions"} and media is not None:
            return category, media
        if parts[1] == "audio" and extension in _AUDIO:
            return category, _AUDIO[extension]
    if len(parts) != 2 or extension != ".md":
        return None
    if category in {"log", "summaries"} and re.fullmatch(r"\d{4}-\d{2}\.md", name):
        date.fromisoformat(name[:-3] + "-01")
        return category, "text/markdown"
    if category == "projects" and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*\.md", name):
        return category, "text/markdown"
    return None


def inventory(root: Path) -> tuple[str, ...]:
    findings: list[str] = []

    def scan(directory: Path, depth: int) -> None:
        checked_root(directory)
        for child in sorted(directory.iterdir()):
            relative = child.relative_to(root).as_posix()
            if child.is_symlink() or child.is_junction():
                findings.append(relative)
            elif child.is_dir() and depth < 2:
                scan(child, depth + 1)
            else:
                findings.append(relative)

    for category in sorted(_ROOTS):
        directory = root / category
        if directory.is_symlink() or directory.is_junction():
            findings.append(category)
        elif directory.is_dir():
            scan(directory, 1)
        elif directory.exists():
            findings.append(category)
    return tuple(sorted(findings))


def _marker_candidates(value: str) -> tuple[str, ...]:
    if match := re.fullmatch(r"([A-Za-z0-9_-]+) (\d{4}-\d{2}-\d{2})", value):
        name, day = match.groups()
        if name == "shell":
            name = "shell-history"
        names = (name, "agent-sessions") if name == "claude-code" else (
            (name, "claude-code") if name == "agent-sessions" else (name,)
        )
        return tuple(f"sources/{source}/{day}.md" for source in names)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[_ ][^/\\:]+)?", value):
        stem = re.sub(r"\.(md|txt)$", "", value)
        return tuple(f"{box}/{folder}/{stem}.{extension}"
                     for box in ("processed", "inbox")
                     for folder, extension in (("transcripts", "txt"), ("transcripts", "md"),
                                               ("claude-sessions", "md")))
    return ()


def _log_warnings(path: str, content: str, available: frozenset[str]) -> tuple[str, ...]:
    period = date.fromisoformat(Path(path).stem + "-01")
    warnings: list[str] = []
    for number, line in enumerate(content.splitlines(), start=1):
        if not re.match(r"^\s*[-*]\s+", line):
            continue
        match = re.match(r"^\s*[-*]\s+(\d{1,2})-(\d{1,2})\s+\S", line)
        if match is None:
            warnings.append(f"line:{number}:invalid_log_entry")
        else:
            try:
                month, day = (int(value) for value in match.groups())
                if date(period.year, month, day).month != period.month:
                    warnings.append(f"line:{number}:wrong_log_month")
            except ValueError:
                warnings.append(f"line:{number}:invalid_log_date")
        if "[[" in line:
            warnings.append(f"line:{number}:project_mapping_unconfirmed")
        if source := re.search(r"\(src:\s*([^)]*)\)\s*$", line):
            for marker in re.split(r"\s*[,;]\s*", source[1].strip()):
                candidates = _marker_candidates(marker)
                if not candidates or not available.intersection(candidates):
                    warnings.append(f"line:{number}:unresolved_source")
                else:
                    warnings.append(f"line:{number}:unverified_source")
        elif "(src:" in line:
            warnings.append(f"line:{number}:invalid_source_marker")
    return tuple(warnings)


def _audio_matches(media: str, header: bytes) -> bool:
    match media:
        case "audio/wav":
            return header[:4] in {b"RIFF", b"RF64"} and header[8:12] == b"WAVE"
        case "audio/mpeg":
            return header.startswith(b"ID3") or len(header) >= 2 and header[0] == 0xff and header[1] & 0xe0 == 0xe0
        case "audio/mp4":
            return header[4:8] == b"ftyp"
        case "audio/flac":
            return header.startswith(b"fLaC")
        case "audio/ogg":
            return header.startswith(b"OggS")
        case _:
            return False


def inspect_file(root: Path, path: str, available: frozenset[str]) -> ImportFinding:
    try:
        parts = relative_parts(path)
        # Open even if the format is unknown to identify symlinks and invalid file types.
        with open_relative(root, path) as stream:
            media = _media(parts)
            if media is None:
                return ImportFinding(path, None, "unsupported")
            kind, content_type = media
            limit = _TEXT_LIMIT if content_type.startswith("text/") else _AUDIO_LIMIT
            data = stream.read(limit + 1)
            if len(data) > limit:
                return ImportFinding(path, None, "unsupported", ("size_limit",))
        warnings = ["may_contain_private_data", "untrusted_content"]
        if content_type.startswith("text/"):
            text = data.decode("utf-8-sig")
            if "\0" in text or not text.strip():
                return ImportFinding(path, None, "invalid", ("invalid_text",))
            if _SECRET.search(text):
                return ImportFinding(path, None, "excluded", ("suspected_credentials",))
            if kind == "log":
                warnings.extend(_log_warnings(path, text, available))
            if kind == "projects":
                warnings.append("project_mapping_unconfirmed")
        elif not _audio_matches(content_type, data[:16]):
            return ImportFinding(path, None, "invalid", ("unrecognized_audio_header",))
        item = ImportItem(path, hashlib.sha256(data).hexdigest(), len(data), kind, content_type)
        return ImportFinding(path, item, "supported", tuple(warnings))
    except FileNotFoundError:
        return ImportFinding(path, None, "missing")
    except (OSError, ValueError):
        return ImportFinding(path, None, "invalid", ("unsafe_path_or_invalid_format",))
