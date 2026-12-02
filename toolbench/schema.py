"""A small JSON Schema validator for tool arguments.

Covers the keywords tool definitions use in practice: type, enum, const,
properties, required, additionalProperties, items, minItems, maxItems,
uniqueItems, minimum, maximum, minLength, maxLength, pattern, format (date,
email) and anyOf. Returns every violation with a JSON-pointer-like path, so a
report can say which argument was wrong and why.
"""
from __future__ import annotations

import datetime
import re

_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def _is(value, t: str) -> bool:
    if t == "null":
        return value is None
    if t == "boolean":
        return isinstance(value, bool)
    if t == "string":
        return isinstance(value, str)
    if t == "array":
        return isinstance(value, list)
    if t == "object":
        return isinstance(value, dict)
    if isinstance(value, bool):                 # True is not a number in JSON Schema
        return False
    if t == "number":
        return isinstance(value, (int, float)) and value == value and abs(value) != float("inf")
    if t == "integer":
        return isinstance(value, int) or (isinstance(value, float) and value.is_integer())
    raise ValueError(f"unknown schema type {t!r}")


def validate(value, schema: dict, path: str = "") -> list:
    """All violations of ``schema`` by ``value``. An empty list means valid."""
    here = path or "/"
    errors = []
    if "anyOf" in schema:
        if not any(not validate(value, s, path) for s in schema["anyOf"]):
            errors.append(f"{here}: matches none of the allowed alternatives")
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is(value, t) for t in types):
            got = "null" if value is None else type(value).__name__
            return errors + [f"{here}: expected {' or '.join(types)}, got {got}"]
    if "enum" in schema and not any(value == e and type(value) is type(e) for e in schema["enum"]):
        errors.append(f"{here}: {value!r} is not one of {schema['enum']}")
    if "const" in schema and value != schema["const"]:
        errors.append(f"{here}: must be {schema['const']!r}")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{here}: shorter than {schema['minLength']} characters")
        if len(value) > schema.get("maxLength", float("inf")):
            errors.append(f"{here}: longer than {schema['maxLength']} characters")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{here}: does not match pattern {schema['pattern']}")
        if schema.get("format") == "date":
            try:
                datetime.date.fromisoformat(value)
            except ValueError:
                errors.append(f"{here}: not a YYYY-MM-DD date")
        if schema.get("format") == "email" and not _EMAIL.fullmatch(value):
            errors.append(f"{here}: not an email address")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{here}: less than {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{here}: greater than {schema['maximum']}")
    elif isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{here}: fewer than {schema['minItems']} items")
        if len(value) > schema.get("maxItems", float("inf")):
            errors.append(f"{here}: more than {schema['maxItems']} items")
        if schema.get("uniqueItems") and any(a == b for i, a in enumerate(value)
                                             for b in value[:i]):
            errors.append(f"{here}: items are not unique")
        if "items" in schema:
            for i, item in enumerate(value):
                errors += validate(item, schema["items"], f"{path}/{i}")
    elif isinstance(value, dict):
        props = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                errors.append(f"{path}/{name}: required argument is missing")
        for name, item in value.items():
            if name in props:
                errors += validate(item, props[name], f"{path}/{name}")
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}/{name}: unknown argument")
    return errors
