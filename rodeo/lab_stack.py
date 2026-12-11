"""Build a lever stack (contract v0.3) for a rodeo lab from its plan and inventory.

The stack keeps the identity the Ansible path gives a lab today (domain names, UUIDs,
MACs, IPs, sizes, disk and clock tuning, rodeo.lab DNS names), so `rodeo ssh`,
`rodeo clean` and start/stop work the same on a lab lever made. The profile brings
the files: one base image for every VM's root disk and one seed per VM.
"""
from __future__ import annotations

import hashlib
import re
import socket
from pathlib import Path
from typing import Callable

from .config import ConfigError
from .engine.libvirt import domain_name
from .inventory import build_inventory


def stack_name(plan: str) -> str:
    """The plan name made safe for the stack schema: lowercase, [a-z0-9-], max 32."""
    name = re.sub(r"[^a-z0-9-]", "-", plan.lower()).lstrip("-")[:32]
    return name or "lab"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def image_sha256(path: Path) -> str:
    """The image's sha256, cached in `<path>.sha256` as `<size> <mtime_ns> <hex>` and
    reused while size and mtime match. A missing, unreadable or garbled cache rehashes."""
    st = path.stat()
    key = f"{st.st_size} {st.st_mtime_ns}"
    side = path.with_name(path.name + ".sha256")
    try:
        size, mtime, hexd = side.read_text().split()
        if f"{size} {mtime}" == key and re.fullmatch(r"[0-9a-f]{64}", hexd):
            return hexd
    except (OSError, ValueError):
        pass
    hexd = _sha256(path)
    try:
        side.write_text(f"{key} {hexd}\n")
    except OSError:
        pass  # a read-only image dir only costs a rehash next time
    return hexd


def _need(path: Path, what: str) -> Path:
    if not path.is_file():
        raise ConfigError(f"lever stack: {what} {path} is missing (did the vms role run?)")
    return path


def lab_stack(cfg: dict, stack_id: str, image: Path, seed: Callable[[str], Path]) -> dict:
    """The v0.3 stack for *cfg*: one NAT network `lab`, one VM per inventory node.
    *image* backs every root disk, *seed* gives a VM name's cloud-init seed."""
    inv = build_inventory(cfg)
    lnet = inv["libvirt_network"]
    plan = cfg.get("name", "default")
    root = {"url": _need(image, "base image").as_uri(), "sha256": image_sha256(image)}
    libvirt = cfg.get("libvirt") or {}
    cache = libvirt.get("disk_cache") or "none"
    io = libvirt.get("disk_io") or ("native" if cache in ("none", "directsync") else "threads")

    net: dict = {"name": "lab", "kind": "nat", "cidr": lnet["cidr"], "domain": lnet["domain"]}
    hosts = []
    if vip := (cfg.get("network") or {}).get("vip"):
        hosts.append({"ip": vip, "hostname": f"virtualization.{lnet['domain']}"})
    vms = []
    for node in inv["vm_nodes"]:
        name = node["name"]
        if node.get("hostname", name) != name and node.get("ip"):
            hosts.append({"ip": node["ip"], "hostname": f"{node['hostname']}.{lnet['domain']}"})
        res = cfg["resources"][node["flavor"]]
        nic = {"name": "mgmt", "network": "lab", "mac": node["mgmt_mac"].lower()}
        if node.get("ip"):
            nic["ip"] = node["ip"]
        vms.append({
            "name": name,
            "domain": domain_name(cfg, name),
            "uuid": node["uuid"],
            "memory_mib": res["memory_mib"],
            "vcpus": res["vcpu"],
            "disks": [{"name": "root", "size_gib": res["disk_gb"], "image": root,
                       "cache": cache, "io": io}],
            "nics": [nic],
            "user_data": str(_need(seed(name), f"seed for {name}")),
            "description": f"rodeo:plan={plan}",
        })
    if hosts:
        net["dns_hosts"] = hosts
    return {"v": "0.3", "id": stack_id, "name": stack_name(plan), "owner": "rodeo",
            "host": socket.gethostname(), "networks": [net], "vms": vms}
