"""No paths in the collector interface. The picker is a separate trusted adapter."""

import os
import re
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Literal
from uuid import UUID

from zaevis.infrastructure.managed_files import open_relative
from zaevis.ports import collector as c

LIMIT = 1048576


class Fault(ValueError):
    def __init__(self, code: c.Code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class Input:
    data: bytes = field(repr=False)
    media: Literal["text/plain", "text/markdown"] = "text/plain"
    file: bool = False


def pick(root: Path, name: str) -> Input:
    if (
        os.name != "posix"
        or "/" in name
        or "\\" in name
        or not name.lower().endswith((".txt", ".md", ".markdown"))
    ):
        raise Fault("UNSUPPORTED")
    try:
        with open_relative(root, name) as stream:
            before = os.fstat(stream.fileno())
            if before.st_size > LIMIT:
                raise Fault("LIMIT")
            data = stream.read(LIMIT + 1)
            after = os.fstat(stream.fileno())
            c.require(
                len(data) == before.st_size == after.st_size
                and before.st_mtime_ns == after.st_mtime_ns
                and before.st_ctime_ns == after.st_ctime_ns
            )
            return Input(
                data,
                "text/plain" if name.lower().endswith(".txt") else "text/markdown",
                True,
            )
    except Fault:
        raise
    except (OSError, ValueError):
        raise Fault("INVALID") from None


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def screen(data: bytes) -> str:
    text = c.screened(data.decode())
    c.require(
        bool(text)
        and not re.search(
            r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]|-----BEGIN [^-]*PRIVATE KEY-----|\b(?:password|api[_-]?key|token)\s*[:=]",
            text,
            re.IGNORECASE,
        )
    )
    return text


def envelope(
    target: c.Target,
    producer: UUID,
    inputs: tuple[Input, ...],
    start: int,
    end: int | None,
    retention: c.Retention,
    source_digest: str | None,
    version: str,
) -> c.Envelope:
    if len(inputs) != 1:
        raise Fault("UNSUPPORTED")
    entry = inputs[0]
    c.require(type(entry) is Input and type(entry.file) is bool)
    raw = entry.data
    c.require(type(raw) is bytes)
    if len(raw) > LIMIT:
        raise Fault("LIMIT")
    if entry.media not in ("text/plain", "text/markdown") or raw.startswith(
        (b"PK\x03\x04", b"%PDF-", b"ID3", b"RIFF")
    ):
        raise Fault("UNSUPPORTED")
    text = screen(raw)
    if len(text) > 65536:
        raise Fault("LIMIT")
    if re.match(
        r'^(?:\{|\[\s*(?:[{"\[\]0-9-]|null|true|false|NaN))',
        text.lstrip("\ufeff \t\r\n"),
    ) or re.fullmatch(r"(?i)\s*(?:https?|file)://\S+\s*", text):
        raise Fault("UNSUPPORTED")
    stop = len(raw) if end is None else end
    selected = raw[start:stop]
    screen(selected)
    if len(selected) > 65536:
        raise Fault("LIMIT")
    item = c.Item(
        external_id="manual",
        source_version=version,
        kind="document",
        role="user",
        reported_actor=None,
        observed_at="unknown",
        conversation="local",
        branch="main",
        order=0,
        parent=None,
        content=text,
        size=len(raw),
        digest=digest(raw),
        locator=c.Locator(start=start, end=stop, digest=digest(selected)),
        origin="original"
        if retention == "original"
        else "derived"
        if retention == "redacted"
        else "report",
        source_digest=source_digest,
        source_locator="whole" if source_digest else None,
        missing_attachment=False,
    )
    return c.Envelope(
        version="collector.v1",
        format="txt" if entry.media == "text/plain" else "markdown",
        format_version="1",
        media_type=entry.media,
        product="local-manual",
        source_instance=producer,
        adapter="manual",
        adapter_version="1",
        channel="selected-file" if entry.file else "paste",
        target=target,
        task_ref=None,
        items=(item,),
    )


def selection(e: c.Envelope) -> tuple[c.Locator, bytes]:
    item = e.items[0]
    if not isinstance(item.locator, c.Locator):
        raise Fault("INVALID")
    loc = item.locator
    return loc, item.content.encode()[loc.start : loc.end]
