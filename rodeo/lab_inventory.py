"""The lab's lever inventory: ``~/.rodeo/state/<plan>.inventory.json``.

Lever phase 2 (docs/design/lever-plan.md, "Two inventories"): ``rodeo up`` writes, beside the lab
state, the lever v0.2 inventory of the lab as libvirt holds it. Nothing reads it
yet. Each lab gets a stack id, kept in its state file, so later phases have a
stable identity for it.

What goes in, per lab VM that libvirt knows: the domain, its UUID, readiness
(``powered_on`` when running, else ``defined``; ``ssh_ok`` is not observed here)
and one entry per NIC with its MAC, its network (libvirt network or host bridge)
and the definition's IP on the NIC that carries it. A NIC is named after the
definition's interface role with the same MAC, else ``nic<N>``.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import tempfile
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable

from .paths import rodeo_state_dir
from .state import load_state, save_state

SUFFIX = ".inventory.json"
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def inventory_path(plan_name: str) -> Path:
    return rodeo_state_dir() / f"{plan_name}{SUFFIX}"


def known_stack_id(plan_name: str) -> str | None:
    """The lab's stack id when its state holds one. Never creates one."""
    current = str((load_state(plan_name).get("lever") or {}).get("stack_id") or "")
    return current if _UUID_RE.match(current) else None


def stack_id(plan_name: str) -> str:
    """The lab's stack id: read from its state, created (random UUID v4) on first use."""
    state = load_state(plan_name)
    current = str((state.get("lever") or {}).get("stack_id") or "")
    if _UUID_RE.match(current):
        return current
    new = str(uuid.uuid4())
    state.setdefault("lever", {})
    if not isinstance(state["lever"], dict):
        state["lever"] = {}
    state["lever"]["stack_id"] = new
    save_state(state, plan_name)
    return new


def lab_vms(cfg: dict) -> list[tuple[str, str, dict]]:
    """(vm name, libvirt domain, definition node) per lab VM, in definition order."""
    from .engine.libvirt import domain_name
    from .inventory import build_inventory

    try:
        nodes = build_inventory(cfg).get("vm_nodes") or []
    except Exception:
        nodes = []
    if not nodes:
        nodes = [{"name": name} for name in (cfg.get("vms") or {})]
    return [(n["name"], domain_name(cfg, n["name"]), n) for n in nodes if n.get("name")]


def _ip_of(cfg: dict, name: str, node: dict) -> str:
    ip = str(((cfg.get("vms") or {}).get(name) or {}).get("ip") or node.get("ip") or "")
    try:
        return str(ipaddress.IPv4Address(ip))
    except ValueError:
        return ""


def _roles_by_mac(node: dict) -> dict[str, str]:
    out = {}
    for iface in node.get("interfaces") or []:
        mac = str(iface.get("mac") or "").lower()
        if mac and iface.get("role"):
            out[mac] = str(iface["role"])
    return out


def vm_entry(cfg: dict, name: str, domain: str, node: dict, xml: str, running: bool) -> dict:
    """One inventory VM from its domain XML."""
    root = ET.fromstring(xml)
    vm_uuid = (root.findtext("uuid") or "").strip().lower()
    roles = _roles_by_mac(node)
    ip = _ip_of(cfg, name, node)
    nics = []
    for i, iface in enumerate(root.findall("./devices/interface")):
        mac_el = iface.find("mac")
        mac = (mac_el.get("address") if mac_el is not None else "") or ""
        src = iface.find("source")
        network = ""
        if src is not None:
            network = src.get("network") or src.get("bridge") or ""
        nic = {"name": roles.get(mac.lower()) or f"nic{i}", "network": network or "unknown",
               "mac": mac.lower()}
        nics.append(nic)
    if ip and nics:
        target = next((n for n in nics if n["name"] == "mgmt"), nics[0])
        target["ip"] = ip
    seen: dict[str, int] = {}
    for nic in nics:
        count = seen.get(nic["name"], 0)
        seen[nic["name"]] = count + 1
        if count:
            nic["name"] = f"{nic['name']}-{count + 1}"
    return {"name": name, "domain": domain, "uuid": vm_uuid,
            "readiness": "powered_on" if running else "defined", "nics": nics}


def build(cfg: dict, domain_xml: Callable[[str], str], is_running: Callable[[str], bool],
          host: str | None = None) -> dict:
    """The v0.2 inventory of the lab; VMs libvirt does not hold are left out."""
    plan_name = cfg.get("name", "default")
    vms = []
    for name, domain, node in lab_vms(cfg):
        xml = domain_xml(domain)
        if not xml:
            continue
        vms.append(vm_entry(cfg, name, domain, node, xml, is_running(domain)))
    return {
        "v": "0.2",
        "stack": {"id": stack_id(plan_name), "name": plan_name},
        "host": host or socket.gethostname() or "localhost",
        "vms": vms,
    }


def write(doc: dict, plan_name: str) -> Path:
    """Write *doc* atomically to the lab's inventory path, mode 0644 (no secrets in it)."""
    path = inventory_path(plan_name)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".inventory-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(doc, f, indent=2, sort_keys=True)
            f.write("\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return path


def write_from_libvirt(cfg: dict) -> Path:
    """Observe the lab's domains on its libvirt URI and write the inventory."""
    from .engine.libvirt import LibvirtDriver

    uri = (cfg.get("libvirt") or {}).get("uri") or "qemu:///system"
    with LibvirtDriver(uri) as lv:
        doc = build(cfg, lv.domain_xml, lv.is_running)
    return write(doc, cfg.get("name", "default"))


def remove(plan_name: str | None = None) -> list[Path]:
    """Delete the inventory of *plan_name*, or every lab's when None."""
    state_dir = rodeo_state_dir()
    paths = [inventory_path(plan_name)] if plan_name else sorted(state_dir.glob(f"*{SUFFIX}"))
    removed = []
    for path in paths:
        if path.exists():
            path.unlink()
            removed.append(path)
    return removed
