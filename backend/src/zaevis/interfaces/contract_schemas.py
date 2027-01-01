"""Published JSON Schemas for exchange formats (issue #7 C1). Reference implementation.

Other tools (exporters, agents, the browser) can validate collector.v1 envelopes without
importing zaevis. The schema is generated from the Pydantic contract in ports/collector.py, the
generated file is committed under docs/v2/schemas/, and a test fails when they drift apart, the
same way tests/fixtures/agent-v1.*.schema.json pins the agent contracts.

Each schema carries a stability label (x-zaevis-stability):
- "stable": may only change with a new contract version (collector.v2).
- "proposed": a draft; may still change within the version.

What JSON Schema cannot say is listed in x-zaevis-not-covered: the server still enforces it.

    python -m zaevis.interfaces.contract_schemas --check  docs/v2/schemas
    python -m zaevis.interfaces.contract_schemas --write  docs/v2/schemas
"""

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from zaevis.ports.collector import Envelope

BASE_ID = "https://github.com/zae-park/zae-vis/blob/dev/docs/v2/schemas/"


def collector_envelope() -> dict[str, object]:
    schema = Envelope.model_json_schema(mode="validation")
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": BASE_ID + "collector.v1.envelope.schema.json",
        "x-zaevis-stability": "stable",
        "x-zaevis-not-covered": [
            "secret screening of labels and content (ports/collector.py screened)",
            "item digests and locators matching the bytes they describe",
            "total UTF-8 size of all items (1 MiB) and per-string limits beyond maxLength",
            "duplicate JSON keys and nesting depth (checked by the parser before validation)",
            "producer registration of product and source_instance (server side)",
        ],
        **schema,
    }


SCHEMAS: dict[str, Callable[[], dict[str, object]]] = {
    "collector.v1.envelope.schema.json": collector_envelope,
}


def render(build: Callable[[], dict[str, object]]) -> str:
    return json.dumps(build(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def drift(directory: Path) -> list[str]:
    """File names whose committed content differs from the generated schema."""
    out: list[str] = []
    for name, build in sorted(SCHEMAS.items()):
        path = directory / name
        if not path.is_file() or path.read_text(encoding="utf-8") != render(build):
            out.append(name)
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="contract_schemas")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    parser.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    directory = Path(args.directory)
    if args.write:
        directory.mkdir(parents=True, exist_ok=True)
        for name, build in SCHEMAS.items():
            (directory / name).write_text(render(build), encoding="utf-8")
        return 0
    stale = drift(directory)
    for name in stale:
        sys.stderr.write(f"out of date: {name} (run --write)\n")
    return 1 if stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
