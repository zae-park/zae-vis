"""Explicitly separate v2 from legacy worklog storage."""
from pathlib import Path


def data_directory(home: Path | None = None) -> Path:
    """Resolve the v2 path without creating or modifying any directories."""
    return (home if home is not None else Path.home()) / ".zaevis-v2"
