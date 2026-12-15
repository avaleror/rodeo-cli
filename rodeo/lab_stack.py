"""Build a lever stack for a rodeo lab from its plan and inventory: contract v0.3 for
the rancher labs, v0.4 for a lab with Harvester nodes.

The stack keeps the identity the Ansible path gives a lab today (domain names, UUIDs,
MACs, IPs, sizes, disk and clock tuning, rodeo.lab DNS names), so `rodeo ssh`,
`rodeo clean` and start/stop work the same on a lab lever made. The profile brings
the files: one base image for every VM's root disk and one seed per VM. Harvester
nodes instead get an empty root disk, the Harvester ISO and their config ISO from
storage.image_dir, five e1000 NICs and UEFI, and stay defined only, as on Ansible;
the lab network then serves PXE like the pxe_server role.
"""
from __future__ import annotations

import hashlib
import ipaddress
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


NIC_ROLES = ("mgmt", "storage", "migration", "service1", "service2")


def _harvester_vm(node: dict, images: Path, iso: dict) -> dict:
    name = node["name"]
    nics = [{"name": role, "network": "lab", "mac": node[f"{role}_mac"].lower(),
             "model": "e1000"} for role in NIC_ROLES]
    nics[0].update(ip=node["ip"], boot=2)
    return {"firmware": "efi", "start": False,
            "serial_log": f"/var/log/libvirt/qemu/{name}_serial.log",
            "nics": nics, "cdrom": iso,
            "user_data": str(_need(images / f"{node['config_iso_name']}.iso",
                                   f"config ISO for {name}"))}


def lab_stack(cfg: dict, stack_id: str, image: Path | Callable[[str], Path | None],
              seed: Callable[[str], Path | None],
              vm_extra: Callable[[dict], dict] | None = None) -> dict:
    """The stack for *cfg*: one NAT network `lab`, one VM per inventory node.
    *image* backs every non-Harvester root disk (or gives a VM name's base image, None for
    a blank disk), *seed* gives a VM name's cloud-init seed (None for none), *vm_extra* adds
    stack fields to a node's VM (firmware, tpm, start, reconcile)."""
    inv = build_inventory(cfg)
    lnet = inv["libvirt_network"]
    plan = cfg.get("name", "default")
    harvester = any(n["flavor"] == "harvester" for n in inv["vm_nodes"])
    libvirt = cfg.get("libvirt") or {}
    cache = libvirt.get("disk_cache") or "none"
    io = libvirt.get("disk_io") or ("native" if cache in ("none", "directsync") else "threads")
    roots: dict[Path, dict] = {}
    iso = None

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
        vm = {
            "name": name,
            "domain": domain_name(cfg, name),
            "uuid": node["uuid"],
            "memory_mib": res["memory_mib"],
            "vcpus": res["vcpu"],
        }
        size = {"name": "root", "size_gib": res["disk_gb"]}
        tune = {"cache": cache, "io": io}
        if node["flavor"] == "harvester":
            images = Path(cfg["storage"]["image_dir"])
            if iso is None:
                path = images / f"harvester-v{cfg['versions']['harvester']}-amd64.iso"
                _need(path, f"Harvester ISO for {name}")
                iso = {"url": path.as_uri(), "sha256": image_sha256(path)}
            extra = _harvester_vm(node, images, iso)
            vm.update(disks=[{**size, **tune}], **extra)
        else:
            base = image(name) if callable(image) else image
            disk = {**size, **tune}
            if base is not None:
                if base not in roots:
                    _need(base, f"base image for {name}")
                    roots[base] = {"url": base.as_uri(), "sha256": image_sha256(base)}
                disk = {**size, "image": roots[base], **tune}
            nic = {"name": "mgmt", "network": "lab", "mac": node["mgmt_mac"].lower()}
            if node.get("ip"):
                nic["ip"] = node["ip"]
            vm.update(disks=[disk], nics=[nic])
            if (path := seed(name)) is not None:
                vm["user_data"] = str(_need(path, f"seed for {name}"))
            if harvester:
                vm["start"] = False
        if vm_extra:
            vm.update(vm_extra(node))
        vm["description"] = f"rodeo:plan={plan}"
        vms.append(vm)
    if hosts:
        net["dns_hosts"] = hosts
    if harvester:
        pxe = inv["pxe"]
        gw = lnet.get("gateway") or ipaddress.ip_network(lnet["cidr"], strict=False)[1]
        net["pxe"] = {"tftp_root": pxe["tftp_root"], "boot_file": "ipxe.efi",
                      "script_url": f"http://{gw}:{pxe['http_port']}/ipxe/boot.ipxe"}
    v = "0.4" if harvester or any("start" in vm for vm in vms) else "0.3"
    if any({"reconcile", "tpm"} & vm.keys() for vm in vms):
        v = "0.5"
    return {"v": v, "id": stack_id, "name": stack_name(plan),
            "owner": "rodeo", "host": socket.gethostname(), "networks": [net], "vms": vms}
