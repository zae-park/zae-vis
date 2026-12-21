"""Trusted local selection and model-specific accounting for the reference caller."""

import os
import sys
from collections.abc import Callable
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from zaevis.domain.core import Scope
from zaevis.interfaces.agent_secrets import IdentityDenied, directory, private_file


class Selection(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    profile_id: UUID
    generation: int = Field(ge=1)
    scope: Scope
    task_revision: int | None = Field(ge=1)


class Window(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    total: int = Field(ge=1)
    conversation: int = Field(ge=0)
    system: int = Field(ge=0)
    tools: int = Field(ge=0)
    reserve: int = Field(ge=0)
    count: Callable[[str], int]

    @property
    def remaining(self) -> int:
        return self.total - self.conversation - self.system - self.tools - self.reserve


class SelectionStore:
    """One user-selected, private POSIX directory per client."""

    name = "context-selection.json"

    def __init__(self, root: Path):
        self.root = root

    def read(self) -> Selection:
        if sys.platform == "win32":
            raise IdentityDenied()
        with directory(self.root) as parent:
            fd = os.open(
                self.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent
            )
            with os.fdopen(fd, "rb") as file:
                private_file(os.fstat(fd))
                raw = file.read(1025)
                if len(raw) > 1024:
                    raise ValueError
                return Selection.model_validate_json(raw)

    def save(self, selection: Selection) -> None:
        if sys.platform == "win32":
            raise IdentityDenied()
        with directory(self.root) as parent:
            temp = uuid4().hex
            fd = os.open(
                temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=parent
            )
            try:
                with os.fdopen(fd, "wb") as file:
                    file.write(selection.model_dump_json().encode())
                os.replace(temp, self.name, src_dir_fd=parent, dst_dir_fd=parent)
            except BaseException:
                os.unlink(temp, dir_fd=parent)
                raise

    def forget(self) -> None:
        if sys.platform == "win32":
            raise IdentityDenied()
        with directory(self.root) as parent:
            try:
                os.unlink(self.name, dir_fd=parent)
            except FileNotFoundError:
                pass
