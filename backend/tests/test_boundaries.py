import ast
from pathlib import Path

from zaevis.infrastructure.settings import data_directory
from zaevis.interfaces.http import create_app


def test_data_directory_isolated(tmp_path: Path) -> None:
    legacy = tmp_path / ".zaevis"
    legacy.mkdir()
    marker = legacy / "marker"
    marker.write_text("synthetic", encoding="utf-8")
    assert data_directory(tmp_path) == tmp_path / ".zaevis-v2"
    assert not data_directory(tmp_path).exists()
    assert marker.read_text(encoding="utf-8") == "synthetic"


def test_domain_does_not_import_outer_layers() -> None:
    root = Path(__file__).resolve().parents[1] / "src" / "zaevis" / "domain"
    allowed = {"zaevis.domain", "zaevis"}
    import sys

    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                modules = [node.module or ""]
            elif isinstance(node, ast.ImportFrom) and node.level > 1:
                assert False, f"outward relative import in {path}"
            for module in modules:
                assert (
                    module.split(".")[0] in sys.stdlib_module_names
                    or module in allowed - {"zaevis"}
                    or module.startswith("zaevis.domain.")
                ), f"forbidden domain import: {module}"


def test_http_composition() -> None:
    app = create_app()
    assert "/health" in app.openapi()["paths"]
