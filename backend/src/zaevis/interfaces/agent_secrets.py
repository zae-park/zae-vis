"""Owner-only local storage for managed agent credentials."""

import os
import stat
import sys
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID


class IdentityDenied(Exception):
    """Safe to report without including the input or underlying storage errors."""


def check(condition: bool) -> None:
    if not condition:
        raise IdentityDenied()


@dataclass(frozen=True, slots=True)
class Secret:
    value: str = field(repr=False)


def private_file(info: os.stat_result) -> None:
    if sys.platform == "win32":
        raise IdentityDenied()
    check(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.geteuid()
        and info.st_nlink == 1
        and not info.st_mode & 0o7177
    )


@contextmanager
def directory(path: Path) -> Generator[int]:
    # SQLite also opens sidecars by pathname. Require a trusted path all the way
    # down, including ownership of the child of a sticky temp directory.
    check(os.name == "posix" and path.is_absolute() and ".." not in path.parts)
    if sys.platform == "win32":
        raise IdentityDenied()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            check(info.st_uid in (0, os.geteuid()))
            check(not info.st_mode & 0o022 or bool(info.st_mode & stat.S_ISVTX))
        info = os.fstat(fd)
        check(info.st_uid == os.geteuid() and not info.st_mode & 0o077)
        yield fd
    finally:
        os.close(fd)


class ClientSecrets:
    """One dedicated directory per registry. No lookup by user-supplied path."""

    def __init__(self, root: Path) -> None:
        self.root = root

    @staticmethod
    def _name(profile: UUID, generation: int) -> str:
        check(type(profile) is UUID and type(generation) is int and generation > 0)
        return f"{profile.hex}.{generation}"

    def read(self, profile: UUID, generation: int) -> Secret:
        if sys.platform == "win32":
            raise IdentityDenied()
        try:
            with directory(self.root) as parent:
                name = self._name(profile, generation)
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
                with os.fdopen(fd, "rb") as stream:
                    private_file(os.fstat(fd))
                    value = stream.read(513)
                    check(32 <= len(value) <= 512 and value.isascii())
                    return Secret(value.decode("ascii"))
        except OSError:
            pass
        raise IdentityDenied()

    def save(self, profile: UUID, generation: int, secret: Secret) -> None:
        if sys.platform == "win32":
            raise IdentityDenied()
        with directory(self.root) as parent:
            name = self._name(profile, generation)
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
            with os.fdopen(fd, "wb") as stream:
                private_file(os.fstat(fd))
                stream.write(secret.value.encode("ascii"))
                stream.flush()
                os.fsync(fd)
            os.fsync(parent)

    def discard(self, profile: UUID, generation: int) -> None:
        with directory(self.root) as parent:
            name = self._name(profile, generation)
            try:
                private_file(os.stat(name, dir_fd=parent, follow_symlinks=False))
                os.unlink(name, dir_fd=parent)
                os.fsync(parent)
            except FileNotFoundError:
                return
