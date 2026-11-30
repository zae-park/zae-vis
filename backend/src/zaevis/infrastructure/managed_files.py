"""Content-addressed files beneath a trusted private data root."""

import hashlib
import os
import stat
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from tempfile import mkstemp
from typing import BinaryIO

from zaevis.domain.evidence import require_digest

MANAGED_PREFIX = "managed:sha256:"
DATABASE_FILE = "canonical.sqlite3"


def relative_parts(value: str) -> tuple[str, ...]:
    parts = tuple(value.split("/"))
    if any(part in {"", ".", ".."} or any(char in part for char in "\\:\0") for part in parts):
        raise ValueError("unsafe relative path")
    if PurePosixPath(value).is_absolute():
        raise ValueError("unsafe relative path")
    return parts


def checked_path(root: Path, relative: str) -> Path:
    """Reject links, junctions and special files before using an existing path."""
    current = checked_root(root)
    parts = relative_parts(relative)
    for index, part in enumerate(parts):
        current /= part
        mode = current.lstat().st_mode
        if stat.S_ISLNK(mode) or current.is_junction():
            raise ValueError("linked paths are not supported")
        expected = stat.S_ISREG if index == len(parts) - 1 else stat.S_ISDIR
        if not expected(mode):
            raise ValueError("unexpected file type")
    return current


def checked_root(root: Path) -> Path:
    root = root.absolute()
    if ".." in root.parts or root.resolve(strict=True) != root:
        raise ValueError("linked or noncanonical directory path")
    if not root.is_dir() or root.is_symlink() or root.is_junction():
        raise ValueError("directory required")
    return root


def disjoint(left: Path, right: Path) -> None:
    a, b = left.resolve(), right.resolve()
    if a.is_relative_to(b) or b.is_relative_to(a):
        raise ValueError("data directories must be disjoint")


@contextmanager
def open_relative(root: Path, relative: str) -> Generator[BinaryIO]:
    root = checked_root(root)
    parts = relative_parts(relative)
    if os.name != "posix":
        path = checked_path(root, relative)
        with path.open("rb") as stream:
            yield stream
        return
    directory = os.open(root.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in (*root.parts[1:], *parts[:-1]):
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError("regular file required")
            yield stream
    finally:
        os.close(directory)


def sync_directory(path: Path) -> None:
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def measure(
    stream: BinaryIO, destination: BinaryIO | None = None, *, limit: int | None = None,
) -> tuple[int, str]:
    size = 0
    digest = hashlib.sha256()
    while data := stream.read(1024 * 1024):
        size += len(data)
        if limit is not None and size > limit:
            raise ValueError("file exceeds declared size")
        digest.update(data)
        if destination is not None:
            destination.write(data)
    return size, digest.hexdigest()


def managed_path(digest: str) -> str:
    require_digest(digest)
    return f"objects/{digest[:2]}/{digest}"


def _directory(parent: Path, name: str) -> Path:
    directory = parent / name
    try:
        directory.mkdir(mode=0o700)
    except FileExistsError:
        pass
    checked_root(directory)
    sync_directory(parent)
    return directory


class ManagedFiles:
    def __init__(self, root: Path) -> None:
        self.root = checked_root(root)

    def publish(self, stream: BinaryIO, expected_digest: str, *, expected_size: int | None = None) -> str:
        relative = managed_path(expected_digest)
        bucket = _directory(_directory(self.root, "objects"), expected_digest[:2])
        destination = self.root / relative
        fd, name = mkstemp(dir=bucket, prefix=".staging-")
        temporary = Path(name)
        try:
            with os.fdopen(fd, "wb") as tmp:
                size, digest = measure(stream, tmp, limit=expected_size)
                if digest != expected_digest or (expected_size is not None and size != expected_size):
                    raise ValueError("managed content checksum mismatch")
                tmp.flush()
                os.fsync(tmp.fileno())
            try:
                os.link(temporary, destination)
            except FileExistsError:
                with open_relative(self.root, relative) as current:
                    if measure(current, limit=expected_size) != (size, expected_digest):
                        raise ValueError("existing managed content checksum mismatch") from None
            sync_directory(bucket)
        finally:
            temporary.unlink(missing_ok=True)
        return MANAGED_PREFIX + expected_digest
