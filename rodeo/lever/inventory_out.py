"""Infra-only inventory projection (no workshop product keys)."""
from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from .schema import validate_document

INVENTORY_SCHEMA_URI = "https://rodeo.dev/schema/inventory-v0.1.json"
PLAN_SCHEMA_URI = "https://rodeo.dev/schema/plan-v0.1.json"
STACK_SCHEMA_URI = "https://rodeo.dev/schema/stack-v0.1.json"

_WORKSHOP_KEYS = frozenset(
    {"harvester", "rancher", "pxe", "downstream_clusters", "k3s", "elemental"}
)


def spec_hash(stack: dict[str, Any]) -> str:
    """Deterministic placeholder hash for P6/P7 (may be empty early; we stamp one)."""
    payload = json.dumps(stack, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def deterministic_uuid(stack_name: str, vm_name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"rodeo.lever.{stack_name}.{vm_name}"))


def build_plan_document(stack: dict[str, Any]) -> dict[str, Any]:
    actions: list[dict[str, str]] = []
    for vm in stack.get("vms") or []:
        name = str(vm["name"])
        actions.append({"op": "define", "target": name, "detail": "libvirt-direct"})
        if vm.get("start", "apply") == "apply":
            actions.append({"op": "start", "target": name})
    for port in stack.get("open_ports") or []:
        actions.append(
            {
                "op": "open_ports",
                "target": str(port.get("port")),
                "detail": str(port.get("proto", "tcp")),
            }
        )
    if not actions:
        actions.append({"op": "noop", "target": stack["name"], "detail": "empty stack"})
    doc = {
        "$schema": PLAN_SCHEMA_URI,
        "v": "0.1",
        "stack": stack["name"],
        "hash": spec_hash(stack),
        "actions": actions,
        "errors": [],
    }
    return validate_document("plan", doc)


def build_inventory_document(
    stack: dict[str, Any],
    vm_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    for key in _WORKSHOP_KEYS:
        if key in stack or any(key in row for row in vm_rows):
            raise ValueError(f"workshop key {key!r} is forbidden in lever inventory")
    networks = []
    for net in stack.get("networks") or []:
        row = {"name": net["name"], "mode": net.get("mode", "bridge")}
        if net.get("bridge"):
            row["bridge"] = net["bridge"]
        networks.append(row)
    doc = {
        "$schema": INVENTORY_SCHEMA_URI,
        "v": "0.1",
        "stack": stack["name"],
        "backend": stack.get("backend", "libvirt-direct"),
        "networks": networks,
        "vms": vm_rows,
    }
    return validate_document("inventory", doc)


def planned_vm_rows(stack: dict[str, Any]) -> list[dict[str, Any]]:
    """Inventory rows for a planned/defined stack without live observation.

    Readiness stays ``defined`` until start succeeds or the hypervisor reports
    the domain running. Do not claim powered_on from the stack file alone.
    """
    h = spec_hash(stack)
    rows = []
    for vm in stack.get("vms") or []:
        name = str(vm["name"])
        rows.append(
            {
                "name": name,
                "uuid": deterministic_uuid(stack["name"], name),
                "readiness": "defined",
                "metadata": {
                    "stack": stack["name"],
                    "owner": "lever",
                    "spec_hash": h,
                },
            }
        )
    return rows
