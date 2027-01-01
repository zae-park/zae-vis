"""Issue #7 C1: published JSON Schemas stay in step with the Pydantic contracts."""

import json
from pathlib import Path
from typing import Protocol, cast

from jsonschema import Draft202012Validator
from test_collector_contract import envelope, message

from zaevis.interfaces.contract_schemas import (
    SCHEMAS,
    collector_envelope,
    drift,
    main,
    render,
)


class _Validator(Protocol):
    def is_valid(self, instance: object) -> bool: ...


DOCS = Path(__file__).resolve().parents[2] / "docs" / "v2" / "schemas"


def test_committed_schemas_match_the_contracts() -> None:
    assert drift(DOCS) == [], "run: python -m zaevis.interfaces.contract_schemas --write docs/v2/schemas"
    assert main(["--check", str(DOCS)]) == 0


def test_schema_is_valid_and_labelled() -> None:
    schema = collector_envelope()
    Draft202012Validator.check_schema(schema)
    assert schema["x-zaevis-stability"] == "stable"
    assert schema["$id"] == "https://github.com/zae-park/zae-vis/blob/dev/docs/v2/schemas/collector.v1.envelope.schema.json"
    assert json.loads(render(collector_envelope)) == schema


def test_a_real_envelope_validates_and_bad_ones_do_not() -> None:
    validator = cast(_Validator, Draft202012Validator(collector_envelope()))
    good: dict[str, object] = json.loads(envelope(message()).model_dump_json())
    assert validator.is_valid(good)
    broken: list[dict[str, object]] = [
        {**good, "unexpected": 1},  # extra fields are refused
        {**good, "version": "collector.v2"},
        {**good, "items": []},
        {**good, "channel": "email"},
        {k: v for k, v in good.items() if k != "target"},
    ]
    for bad in broken:
        assert not validator.is_valid(bad), bad


def test_check_reports_drift(tmp_path: Path) -> None:
    assert main(["--check", str(tmp_path)]) == 1
    assert main(["--write", str(tmp_path)]) == 0 and main(["--check", str(tmp_path)]) == 0
    name = next(iter(SCHEMAS))
    (tmp_path / name).write_text("{}\n", encoding="utf-8")
    assert drift(tmp_path) == [name]
