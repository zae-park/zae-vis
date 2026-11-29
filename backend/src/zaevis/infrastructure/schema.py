"""JSON Schema adapter. External references are not supported in the MVP."""
import json
from typing import Protocol, cast

from jsonschema import Draft202012Validator


def _parse(raw: str) -> object:
    def invalid_constant(value: str) -> object:
        raise ValueError(f"invalid JSON constant: {value}")

    return cast(object, json.loads(raw, parse_constant=invalid_constant))


def _check_refs(value: object) -> None:
    if isinstance(value, dict):
        mapping = cast(dict[str, object], value)
        for key, child in mapping.items():
            if key in {"$ref", "$dynamicRef", "$recursiveRef"}:
                raise ValueError("schema references are not supported")
            _check_refs(child)
    elif isinstance(value, list):
        for child in cast(list[object], value):
            _check_refs(child)


class _PayloadValidator(Protocol):
    def validate(self, instance: object) -> None: ...


class JsonSchemaValidator:
    def check_schema(self, schema_json: str) -> None:
        schema = _parse(schema_json)
        if not isinstance(schema, dict):
            raise TypeError("object schema required")
        _check_refs(cast(dict[str, object], schema))
        Draft202012Validator.check_schema(cast(dict[str, object], schema))

    def validate(self, schema_json: str, payload_json: str) -> None:
        self.check_schema(schema_json)
        schema = cast(dict[str, object], _parse(schema_json))
        validator = cast(_PayloadValidator, Draft202012Validator(schema))
        validator.validate(_parse(payload_json))
