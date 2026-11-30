"""Explicitly separate v2 from legacy worklog storage."""
from pathlib import Path


def data_directory(home: Path | None = None) -> Path:
    """Resolve the v2 path without creating or modifying any directories."""
    return (home if home is not None else Path.home()) / ".zaevis-v2"


RESTORE_MARKER = "restore-isolated.json"


def require_runtime_directory(path: Path) -> None:
    marker = path / RESTORE_MARKER
    if marker.exists() or marker.is_symlink():
        raise PermissionError("isolated restore cannot run command or delivery services")
