"""Stack identity: VM UUIDs, MACs, domain, network and bridge names (docs/13 Identity).

Every value is a pure function of the stack id and object names, so two stacks
with the same name but different ids never share a UUID or a MAC.
"""
from __future__ import annotations

import hashlib
import uuid
from collections import defaultdict

from .errors import LeverError

LEVER_NS = uuid.UUID("8263e936-68fc-48ee-b7d4-88d8bed161b7")
NAME_CAP = 64


def vm_uuid(stack_id: str, vm_name: str) -> str:
    return str(uuid.uuid5(LEVER_NS, f"{stack_id}/{vm_name}"))


def nic_mac(stack_id: str, vm_name: str, nic_key: str) -> str:
    """0e (unicast, locally administered) plus 40 bits of sha256."""
    h = hashlib.sha256(f"{stack_id}/{vm_name}/{nic_key}".encode()).digest()[:5]
    return "0e:" + ":".join(f"{b:02x}" for b in h)


def nat_bridge(stack_id: str, net_name: str) -> str:
    """Bridge device of a NAT network: lv + 10 hex, 12 chars (Linux cap is 15)."""
    return "lv" + hashlib.sha256(f"{stack_id}/{net_name}".encode()).hexdigest()[:10]


def new_stack_id() -> str:
    return str(uuid.uuid4())


def short_id(stack_id: str) -> str:
    return stack_id.replace("-", "")[:8]


def _capped(kind: str, name: str) -> str:
    if len(name) > NAME_CAP:
        raise LeverError(f"{kind} name {name!r} is over {NAME_CAP} chars")
    return name


def network_name(stack: dict, net_name: str) -> str:
    return _capped("network", f"{stack['name']}-{net_name}")


def resolve(stack: dict) -> dict:
    """Per VM name: domain, uuid and NICs (name, network, mac), overrides applied."""
    sid = stack["id"]
    out = {}
    for vm in stack["vms"]:
        out[vm["name"]] = {
            "domain": _capped("domain", vm.get("domain") or f"{stack['name']}-{vm['name']}"),
            "uuid": vm.get("uuid") or vm_uuid(sid, vm["name"]),
            "nics": [
                {"name": n["name"], "network": n["network"],
                 "mac": n.get("mac") or nic_mac(sid, vm["name"], n["name"])}
                for n in vm["nics"]
            ],
        }
    return out


def collisions(stack: dict) -> list[str]:
    """Readable messages for UUIDs, MACs or domain names used twice inside the stack."""
    seen: dict[tuple[str, str], list[str]] = defaultdict(list)
    for vm_name, r in resolve(stack).items():
        seen[("uuid", r["uuid"])].append(vm_name)
        seen[("domain", r["domain"])].append(vm_name)
        for nic in r["nics"]:
            seen[("mac", nic["mac"])].append(f"{vm_name}/{nic['name']}")
    return [f"{kind} {value} used by {', '.join(users)}"
            for (kind, value), users in seen.items() if len(users) > 1]
