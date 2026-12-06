"""Public lever verbs: plan, apply, destroy, start, stop."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .backend import LeverBackend
from .errors import LeverOwnershipError
from .inventory_out import build_inventory_document, build_plan_document
from .libvirt_direct import LibvirtDirectBackend
from .markers import names_safe_to_clean_lever
from .opaque import seed_payload
from .stack import load_stack_file, stack_vm_names


def _backend(backend: LeverBackend | None) -> LeverBackend:
    return backend if backend is not None else LibvirtDirectBackend()


def plan(
    stack_path: str | Path,
    *,
    backend: LeverBackend | None = None,
) -> dict[str, Any]:
    """Validate stack and return a plan document (schema-valid)."""
    _ = backend  # plan is pure; backend reserved for live-diff later (P6)
    stack = load_stack_file(stack_path)
    return build_plan_document(stack)


def apply(
    stack_path: str | Path,
    *,
    inventory_path: str | Path | None = None,
    backend: LeverBackend | None = None,
) -> dict[str, Any]:
    """Apply stack via backend; write inventory JSON; return inventory doc."""
    stack = load_stack_file(stack_path)
    be = _backend(backend)
    seeds = [seed_payload(vm) for vm in (stack.get("vms") or [])]
    vm_rows = be.apply_define(stack, seeds=seeds)
    # Start VMs marked start=apply when the backend can.
    for vm in stack.get("vms") or []:
        if vm.get("start", "apply") != "apply":
            continue
        name = str(vm["name"])
        try:
            be.start_vm(name)
            for row in vm_rows:
                if row["name"] == name:
                    row["readiness"] = "powered_on"
        except Exception:
            # Domain may not exist yet on dry/transitional hosts.
            pass
    inv = build_inventory_document(stack, vm_rows)
    if inventory_path is not None:
        Path(inventory_path).write_text(json.dumps(inv, indent=2) + "\n", encoding="utf-8")
    return inv


def destroy(
    stack_path: str | Path,
    *,
    backend: LeverBackend | None = None,
) -> dict[str, Any]:
    """Destroy domains owned by this stack. Refuse unmarked/foreign (Q4).

    Success requires observed absence for each targeted domain.
    """
    stack = load_stack_file(stack_path)
    be = _backend(backend)
    be.ensure_live()
    names = stack_vm_names(stack)
    xml_by_name = {n: be.observe_domain_xml(n) for n in names}
    # Missing domains (empty XML) are already gone — treat as success, not unmarked.
    present = {n: xml for n, xml in xml_by_name.items() if xml}
    safe, foreign = names_safe_to_clean_lever(list(present), present, stack["name"])
    if foreign:
        detail = ", ".join(f"{n}({owner})" for n, owner in foreign)
        raise LeverOwnershipError(
            f"lever destroy refused unmarked/foreign domains (Q4): {detail}"
        )
    destroyed: list[str] = []
    for name in safe:
        be.destroy_vm(name)
        if not be.domain_absent(name):
            raise LeverOwnershipError(
                f"destroy reported for {name} but domain still present "
                "(success requires observed gone)"
            )
        destroyed.append(name)
    already_gone = [n for n in names if n not in present]
    return {
        "stack": stack["name"],
        "destroyed": destroyed,
        "already_gone": already_gone,
        "refused": [],
    }


def start(
    stack_path: str | Path,
    vm_name: str,
    *,
    backend: LeverBackend | None = None,
) -> None:
    stack = load_stack_file(stack_path)
    if vm_name not in stack_vm_names(stack):
        raise LeverOwnershipError(f"VM {vm_name!r} is not in stack {stack['name']!r}")
    be = _backend(backend)
    be.ensure_live()
    be.start_vm(vm_name)


def stop(
    stack_path: str | Path,
    vm_name: str,
    *,
    backend: LeverBackend | None = None,
) -> None:
    stack = load_stack_file(stack_path)
    if vm_name not in stack_vm_names(stack):
        raise LeverOwnershipError(f"VM {vm_name!r} is not in stack {stack['name']!r}")
    be = _backend(backend)
    be.ensure_live()
    be.stop_vm(vm_name)
