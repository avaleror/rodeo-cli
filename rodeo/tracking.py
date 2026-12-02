"""The `tracking:` block of a plan or workshop.yaml: kind, event and cost center,
turned into rodeo-kind / rodeo-event / rodeo-cost-center tags (issue #175)."""
from __future__ import annotations

import re
from typing import Any

from .config import ConfigError

KINDS = ("workshop", "demo", "test", "dev")
_SLUG = re.compile(r"^[a-z0-9-]{1,63}$")
_KEYS = {"kind": "rodeo-kind", "event": "rodeo-event", "cost_center": "rodeo-cost-center"}


def parse(raw: Any, *, default_kind: str) -> dict[str, str]:
    """Validate a tracking block; kind defaults to ``default_kind``."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError("tracking: must be a mapping (kind, event, cost_center)")
    unknown = sorted(str(k) for k in raw if k not in _KEYS)
    if unknown:
        raise ConfigError(f"tracking: unknown key(s) {', '.join(unknown)}; use kind, event, cost_center")
    out = {"kind": str(raw.get("kind") or default_kind)}
    if out["kind"] not in KINDS:
        raise ConfigError(f"tracking.kind must be one of {', '.join(KINDS)}, got: {out['kind']}")
    for key in ("event", "cost_center"):
        if raw.get(key) is not None:
            val = str(raw[key])
            if not _SLUG.match(val):
                raise ConfigError(f"tracking.{key} must be 1 to 63 chars of a-z, 0-9 and -, got: {val!r}")
            out[key] = val
    return out


def tags(t: dict[str, str]) -> dict[str, str]:
    """Cloud tags for the keys that are set."""
    return {tag: t[key] for key, tag in _KEYS.items() if t.get(key)}


def for_plan(cfg: dict[str, Any]) -> dict[str, str]:
    return parse(cfg.get("tracking"), default_kind="demo")
