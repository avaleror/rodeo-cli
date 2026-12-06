"""Plan document builder (phase 1). Inventory emit waits for honest observe."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from .schema import validate_document

PLAN_SCHEMA_URI = "https://rodeo.dev/schema/plan-v0.1.json"


def spec_hash_without_seeds(stack: dict[str, Any]) -> str:
    """Hash stack for plan display. Seeds stay out (docs/13: seed change is
    post-first-boot noise). Not written to libvirt in this PR.
    """
    copy = {k: v for k, v in stack.items() if k != "vms"}
    vms = []
    for vm in stack.get("vms") or []:
        if not isinstance(vm, dict):
            continue
        vms.append({k: v for k, v in vm.items() if k != "opaque_user_data"})
    copy["vms"] = vms
    payload = json.dumps(copy, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def build_plan_document(stack: dict[str, Any]) -> dict[str, Any]:
    """Preview actions only. Does not claim domains exist or were defined."""
    actions: list[dict[str, str]] = []
    errors: list[dict[str, object]] = []
    if not stack.get("id"):
        errors.append(
            {
                "class": "identity",
                "message": (
                    "stack has no id; docs/13 requires a persisted random UUID "
                    "(lever init / schema v0.2). Plan is preview-only."
                ),
                "retryable": False,
            }
        )
    for vm in stack.get("vms") or []:
        name = str(vm["name"])
        actions.append(
            {
                "op": "define",
                "target": name,
                "detail": "deferred: reconciler phase 4 (docs/16 D7)",
            }
        )
        if vm.get("start", "apply") == "apply":
            actions.append(
                {
                    "op": "start",
                    "target": name,
                    "detail": "deferred: after define",
                }
            )
    for port in stack.get("open_ports") or []:
        actions.append(
            {
                "op": "open_ports",
                "target": str(port.get("port")),
                "detail": str(port.get("proto", "tcp")),
            }
        )
    if not actions:
        actions.append(
            {"op": "noop", "target": stack["name"], "detail": "empty stack"}
        )
    doc = {
        "$schema": PLAN_SCHEMA_URI,
        "v": "0.1",
        "stack": stack["name"],
        "hash": spec_hash_without_seeds(stack),
        "actions": actions,
        "errors": errors,
    }
    return validate_document("plan", doc)
