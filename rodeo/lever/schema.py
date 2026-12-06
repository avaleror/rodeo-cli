"""Validate documents against frozen lever schemas (v0.1)."""
from __future__ import annotations

import json
from importlib.resources import files
from typing import Any

from jsonschema import Draft202012Validator

from .errors import LeverSchemaError

_SCHEMA_NAMES = {
    "stack": "stack.schema.json",
    "plan": "plan.schema.json",
    "inventory": "inventory.schema.json",
}

_validators: dict[str, Draft202012Validator] = {}


def schema_path(kind: str):
    name = _SCHEMA_NAMES.get(kind)
    if name is None:
        raise LeverSchemaError(f"unknown schema kind: {kind}")
    return files("rodeo").joinpath("data/schema").joinpath(name)


def load_schema(kind: str) -> dict[str, Any]:
    return json.loads(schema_path(kind).read_text(encoding="utf-8"))


def _validator(kind: str) -> Draft202012Validator:
    if kind not in _validators:
        _validators[kind] = Draft202012Validator(load_schema(kind))
    return _validators[kind]


def validate_document(kind: str, doc: dict[str, Any]) -> dict[str, Any]:
    """Return *doc* if valid; raise LeverSchemaError with a clear message."""
    if not isinstance(doc, dict):
        raise LeverSchemaError(f"{kind} document must be a JSON object")
    errors = sorted(_validator(kind).iter_errors(doc), key=lambda e: list(e.path))
    if not errors:
        return doc
    parts = []
    for err in errors[:8]:
        path = ".".join(str(p) for p in err.path) or "$"
        parts.append(f"{path}: {err.message}")
    extra = f" (+{len(errors) - 8} more)" if len(errors) > 8 else ""
    raise LeverSchemaError(f"{kind} schema validation failed: " + "; ".join(parts) + extra)
