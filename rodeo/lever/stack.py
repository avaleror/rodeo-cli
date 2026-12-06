"""Load and gate stack files (bridge-only Q7)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from .errors import LeverNetworkError, LeverSchemaError
from .schema import validate_document

# Shared workshop NAT identifiers that lever must never redefine (Q7).
_FORBIDDEN_NAT_HINTS = frozenset({"default", "virbr0", "nat"})


def load_stack_file(path: str | Path) -> dict[str, Any]:
    """Load YAML or JSON stack file and validate against stack.schema.json."""
    p = Path(path)
    if not p.is_file():
        raise LeverSchemaError(f"stack file not found: {p}")
    text = p.read_text(encoding="utf-8")
    try:
        if p.suffix.lower() == ".json":
            import json

            data = json.loads(text)
        else:
            data = yaml.safe_load(text)
    except Exception as exc:
        raise LeverSchemaError(f"cannot parse stack file {p}: {exc}") from exc
    if not isinstance(data, dict):
        raise LeverSchemaError("stack file must be a mapping")
    doc = validate_document("stack", data)
    refuse_shared_nat(doc)
    return doc


def refuse_shared_nat(stack: dict[str, Any]) -> None:
    """Refuse stacks that ask for shared NAT / default network rewrite (Q7).

    The frozen schema only allows mode=bridge. This extra check catches
    accidental bridge names that collide with the workshop default network
    and any future schema drift that reintroduces NAT.
    """
    networks = stack.get("networks") or []
    for net in networks:
        if not isinstance(net, dict):
            continue
        mode = str(net.get("mode") or "").lower()
        name = str(net.get("name") or "").lower()
        bridge = str(net.get("bridge") or "").lower()
        if mode == "nat" or mode in _FORBIDDEN_NAT_HINTS:
            raise LeverNetworkError(
                "lever apply is bridge-only (Q7): refusing shared NAT / mode="
                f"{mode!r}. Per-stack NAT needs a lever-only template later; "
                "do not redefine the workshop default network."
            )
        if name in ("default",) or bridge in ("virbr0",):
            raise LeverNetworkError(
                "lever apply refuses the shared default/virbr0 network (Q7). "
                f"Got network name={net.get('name')!r} bridge={net.get('bridge')!r}. "
                "Use a dedicated host bridge."
            )


def stack_vm_names(stack: dict[str, Any]) -> list[str]:
    return [str(vm["name"]) for vm in (stack.get("vms") or []) if isinstance(vm, dict) and vm.get("name")]
