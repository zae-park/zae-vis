"""Confirm installed packages can serve the bundled Architecture page."""

import sys
from pathlib import Path
from zipfile import ZipFile


def check_wheel(directory: Path) -> None:
    wheels = tuple(directory.glob("zaevis_core-*.whl"))
    if len(wheels) != 1:
        raise ValueError("expected one zaevis wheel")
    with ZipFile(wheels[0]) as wheel:
        paths = set(wheel.namelist())
    expected = {"index.html", "style.css", "model.js", "explorer.js", "taxonomy.json"}
    missing = {name for name in expected if f"zaevis/interfaces/architecture_ui/{name}" not in paths}
    if missing:
        raise ValueError(f"wheel missing Architecture assets: {sorted(missing)}")
    print("All five Architecture assets are in the wheel.")


if __name__ == "__main__":
    check_wheel(Path(sys.argv[1]))
