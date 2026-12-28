"""Confirm installed packages can serve the bundled browser pages."""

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
    missing.update(name for name in ("index.html", "style.css", "review.js")
                   if f"zaevis/interfaces/review_ui/{name}" not in paths)
    missing.update(name for name in ("index.html", "style.css", "connections.js")
                   if f"zaevis/interfaces/connections_ui/{name}" not in paths)
    missing.update(name for name in ("index.html", "style.css", "tasks.js", "response.js")
                   if f"zaevis/interfaces/tasks_ui/{name}" not in paths)
    if missing:
        raise ValueError(f"wheel missing browser assets: {sorted(missing)}")
    print("Architecture and review assets are in the wheel.")


if __name__ == "__main__":
    check_wheel(Path(sys.argv[1]))
