"""Opaque user-data across the lever / workshop boundary (Q9).

Lever attaches the blob as a cloud-init / seed payload. It must not parse,
rewrite, or treat downstream iptables content as a lever firewall API.
"""
from __future__ import annotations

from typing import Any


def attach_opaque_user_data(vm: dict[str, Any]) -> str | None:
    """Return opaque_user_data unchanged, or None when absent.

    Callers may pass the value to a seed ISO / cloud-init path. Do not
    inspect the contents here.
    """
    raw = vm.get("opaque_user_data")
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise TypeError("opaque_user_data must be a string when present")
    return raw


def seed_payload(vm: dict[str, Any]) -> dict[str, Any]:
    """Build a seed dict that carries opaque user-data without interpreting it."""
    blob = attach_opaque_user_data(vm)
    out: dict[str, Any] = {"name": vm.get("name")}
    if blob is not None:
        out["opaque_user_data"] = blob
    return out
