"""Public lever verbs for phase 1: plan only.

apply / destroy / start / stop wait for docs/16 D7 (reconciler phase 4).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .errors import LeverError
from .inventory_out import build_plan_document
from .stack import load_stack_file

_DEFER = (
    "deferred until docs/16 D7: apply/destroy/start/stop ship with the "
    "reconciler (phase 4), not on transitional Ansible. Use: rodeo lever plan"
)


def plan(stack_path: str | Path) -> dict[str, Any]:
    """Validate stack (bridge-only) and return a plan document."""
    stack = load_stack_file(stack_path)
    return build_plan_document(stack)


def apply(*_a, **_k) -> None:
    raise LeverError(_DEFER)


def destroy(*_a, **_k) -> None:
    raise LeverError(_DEFER)


def start(*_a, **_k) -> None:
    raise LeverError(_DEFER)


def stop(*_a, **_k) -> None:
    raise LeverError(_DEFER)
