"""Apply and destroy one stack on one host (docs/16 phase 3).

apply runs plan first and acts on its rows:

- conflict anywhere: nothing is touched, LeverError names every holder;
- create: define, stamp the mark (generation 1 and the spec-hash), then start;
- update or drift: redefine the inactive config and stamp generation + 1. A running
  domain is never restarted: it is reported in `reboot_needed`. A running network is
  never restarted either (that would cut every VM on it): `restart_needed`;
- ok: make sure it runs and has the autostart the stack asks for;
- a vm with `start: false` (v0.4) is defined, updated and marked the same way, but apply
  never starts it and never waits for it. If it already runs, it is left running;
- delete: remove what carries this stack's mark and is no longer in the stack.

Storage: one `lever` dir pool per host (D6). A disk is a qcow2 volume
`<short id>-<vm>-<disk>.qcow2`, created once and never resized (an existing volume
of another size than `size_gib` stops apply before any define); with an image it uses
the verified local copy as backing store. A volume in the pool that starts with this
stack's short id and is no longer wanted is deleted, after the domains that went.

destroy removes every domain and network whose mark carries this stack's id, the
stack's volumes and its seeds directory. Unmarked objects and other stacks' objects
are never touched.

Protection: a mark with <protect>true</protect> (set_protect) makes destroy refuse the
whole stack, and apply refuse to delete that object, before anything changes. apply
keeps the flag when it re-stamps a mark.
"""
from __future__ import annotations

import shutil
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .backend import Backend
from .errors import LeverError
from .identity import resolve, short_id
from .marks import read_mark
from .media import _download, ensure_image, image_format, place_seed, virtual_size
from .plan import plan
from .render import IMAGES, POOL, SEEDS, render, spec_hash
from .writer import mark_element

GIB = 1 << 30
POOL_PATH = "/var/lib/lever/pool"


@dataclass
class Paths:
    images: Path = Path(IMAGES)
    seeds: Path = Path(SEEDS)
    pool: str = POOL_PATH


@dataclass
class Report:
    actions: list[dict] = field(default_factory=list)
    reboot_needed: list[str] = field(default_factory=list)
    restart_needed: list[str] = field(default_factory=list)

    def did(self, kind: str, name: str, action: str, detail: str = "") -> None:
        row = {"kind": kind, "name": name, "action": action}
        if detail:
            row["detail"] = detail
        self.actions.append(row)

    def as_dict(self) -> dict:
        return {"actions": self.actions, "reboot_needed": self.reboot_needed,
                "restart_needed": self.restart_needed}


def _generation(xml: str) -> int:
    mark = read_mark(xml)
    return int(mark.get("generation", 0)) if mark else 0


def _keep_uuid(xml: str, current: str) -> str:
    """*xml* with the UUID libvirt already holds for the object, when *xml* has none.

    Rendered networks carry no UUID, and libvirt refuses a redefine whose generated
    UUID differs from the one it keeps (seen on libvirt 11.4, 2026-12-10)."""
    if not current or "<uuid>" in xml:
        return xml
    held = (ET.fromstring(current).findtext("uuid") or "").strip()
    if not held:
        return xml
    head, sep, tail = xml.partition("</name>")
    return f"{head}{sep}\n  <uuid>{held}</uuid>{tail}" if sep else xml


def _rendered(stack: dict) -> dict[tuple[str, str], bytes]:
    out = {}
    for path, data in render(stack).items():
        kind, name = Path(path).stem.split("-", 1)
        out[(kind, name)] = data
    return out


def apply(stack: dict, backend: Backend, writer, paths: Paths | None = None,
          base_dir: Path | None = None, fetch: Callable[[str, Path], None] = _download,
          wait_s: float = 30.0) -> dict:
    """Bring the host to the stack. Returns the report plus the observed inventory."""
    paths = paths or Paths()
    rows = plan(stack, backend)["rows"]
    conflicts = [r for r in rows if r["state"] == "conflict"]
    if conflicts:
        raise LeverError("conflict, nothing changed: " + "; ".join(map(_conflict, conflicts)))
    keep = [f"{r['kind']} {r['name']}" for r in rows
            if r["state"] == "delete" and _protected(backend, r["kind"], r["name"])]
    if keep:
        raise LeverError("protected, nothing changed: apply would delete " + ", ".join(keep)
                         + " (unprotect the stack first)")
    writer.ensure_pool(POOL, paths.pool)
    _check_sizes(stack, writer)

    data = _rendered(stack)
    report = Report()
    by_kind = {"network": [], "domain": []}
    for r in rows:
        by_kind[r["kind"]].append(r)

    # Networks first: domains reference them.
    for r in by_kind["network"]:
        name, state = r["name"], r["state"]
        if state == "delete":
            continue
        if state in ("create", "update", "drift"):
            current = backend.network_xml(name, True)
            gen = _generation(current) + 1
            writer.define_network(_keep_uuid(data[("network", name)].decode(), current))
            writer.mark_network(name, mark_element(stack, spec_hash(data[("network", name)]), gen,
                                                   _was_protected(current)))
            report.did("network", name, state, f"generation {gen}")
            if state != "create" and writer.network_active(name):
                report.restart_needed.append(name)
        if not writer.network_active(name):
            writer.start_network(name)
            report.did("network", name, "start")

    wanted = _storage(stack, writer, paths, base_dir, fetch, report)

    desired = {resolve(stack)[vm["name"]]["domain"]: vm for vm in stack["vms"]}
    for r in by_kind["domain"]:
        name, state = r["name"], r["state"]
        if state == "delete":
            continue
        vm = desired[name]
        if state != "create" and vm.get("reconcile") == "create":
            # Created once: other tools own this domain now (v 0.5).
            if state in ("update", "drift"):
                report.did("domain", name, "keep", "reconcile create")
            continue
        if state in ("create", "update", "drift"):
            current = backend.domain_xml(name, True)
            gen = _generation(current) + 1
            writer.define_domain(data[("domain", name)].decode())
            writer.mark_domain(name, mark_element(stack, spec_hash(data[("domain", name)]), gen,
                                                  _was_protected(current)))
            report.did("domain", name, state, f"generation {gen}")
            if state != "create" and writer.domain_active(name):
                report.reboot_needed.append(name)
        writer.set_domain_autostart(name, bool(vm.get("autostart", False)))
        if vm.get("start", True) and not writer.domain_active(name):
            writer.start_domain(name)
            report.did("domain", name, "start")

    # Leftovers of this stack, domains before networks.
    for kind in ("domain", "network"):
        for r in by_kind[kind]:
            if r["state"] == "delete":
                (writer.remove_domain if kind == "domain" else writer.remove_network)(r["name"])
                report.did(kind, r["name"], "delete")
    _drop_volumes(stack, writer, wanted, report)

    held = {r["name"] for r in by_kind["domain"]
            if r["state"] != "create" and desired.get(r["name"], {}).get("reconcile") == "create"}
    _wait_running(writer, [d for d, vm in desired.items()
                           if vm.get("start", True) and d not in held], wait_s)
    out = report.as_dict()
    out["inventory"] = inventory(stack, backend)
    return out


def _conflict(r: dict) -> str:
    holder = r.get("holder", "?")
    out = f"{r['kind']} {r['name']} is held by {holder}" + "".join(
        f" ({line})" for line in r["diff"])
    if holder == "unmarked" and r["kind"] == "domain":
        out += (f". The name {r['name']} belongs to a lab built without lever, run "
                "`rodeo clean` on that lab before using provisioner lever")
    return out


def _check_sizes(stack: dict, writer) -> None:
    """Refuse a volume of this stack that exists with another size. lever never resizes."""
    sid = short_id(stack["id"])
    have = set(writer.volume_names(POOL))
    for vm in stack["vms"]:
        if vm.get("reconcile") == "create":
            continue  # its volumes are other tools' to change once created
        for disk in vm["disks"]:
            vol = f"{sid}-{vm['name']}-{disk['name']}.qcow2"
            if vol not in have:
                continue
            size = writer.volume_capacity(POOL, vol)
            if size != disk["size_gib"] * GIB:
                raise LeverError(
                    f"vm {vm['name']} disk {disk['name']}: volume {vol} is {size / GIB:g} GiB, "
                    f"the stack wants {disk['size_gib']} GiB; lever never resizes, nothing "
                    "changed")


def _storage(stack: dict, writer, paths: Paths, base_dir: Path | None,
             fetch: Callable[[str, Path], None], report: Report) -> set[str]:
    sid = short_id(stack["id"])
    have = set(writer.volume_names(POOL))
    wanted = set()
    for vm in stack["vms"]:
        if "cdrom" in vm:
            ensure_image(paths.images, vm["cdrom"]["url"], vm["cdrom"]["sha256"], ".iso", fetch)
        if "user_data" in vm:
            src = Path(vm["user_data"])
            if not src.is_absolute() and base_dir is not None:
                src = base_dir / src
            if place_seed(src, paths.seeds / stack["id"] / f"{vm['name']}.iso"):
                report.did("seed", vm["name"], "write")
        for disk in vm["disks"]:
            vol = f"{sid}-{vm['name']}-{disk['name']}.qcow2"
            wanted.add(vol)
            if vol in have:
                continue
            backing, fmt = None, "qcow2"
            if "image" in disk:
                img = ensure_image(paths.images, disk["image"]["url"], disk["image"]["sha256"],
                                   ".img", fetch)
                if virtual_size(img) > disk["size_gib"] * GIB:
                    raise LeverError(f"vm {vm['name']} disk {disk['name']}: image is larger "
                                     f"than size_gib {disk['size_gib']}")
                backing, fmt = str(img), image_format(img)
            writer.create_volume(POOL, vol, disk["size_gib"], backing, fmt)
            report.did("volume", vol, "create")
    return wanted


def _drop_volumes(stack: dict, writer, wanted: set[str], report: Report) -> None:
    """Delete this stack's volumes that no wanted disk uses (after their domains went)."""
    sid = short_id(stack["id"])
    for vol in writer.volume_names(POOL):
        if vol.startswith(f"{sid}-") and vol not in wanted:
            writer.delete_volume(POOL, vol)
            report.did("volume", vol, "delete")


def _wait_running(writer, domains: list[str], wait_s: float) -> None:
    deadline = time.monotonic() + wait_s
    while True:
        down = [d for d in domains if not writer.domain_active(d)]
        if not down:
            return
        if time.monotonic() >= deadline:
            raise LeverError(f"not running after {wait_s:.0f}s: {', '.join(down)}")
        time.sleep(1)


def inventory(stack: dict, backend: Backend, host: str | None = None) -> dict:
    """The v0.2 inventory of the stack as libvirt holds it."""
    from .schema import validate

    res = resolve(stack)
    vms = []
    for vm in stack["vms"]:
        r = res[vm["name"]]
        live = backend.domain_xml(r["domain"], False)
        if not live:
            continue
        root = ET.fromstring(live)
        ips = {n["name"]: n["ip"] for n in vm["nics"] if "ip" in n}
        by_mac = {n["mac"]: n for n in r["nics"]}
        nics = []
        for iface in root.findall("./devices/interface"):
            mac_el = iface.find("mac")
            mac = (mac_el.get("address") if mac_el is not None else "").lower()
            want = by_mac.get(mac)
            src = iface.find("source")
            net = (src.get("network") or src.get("bridge") or "") if src is not None else ""
            nic = {"name": want["name"] if want else mac, "network": net or "unknown", "mac": mac}
            if want and want["name"] in ips:
                nic["ip"] = ips[want["name"]]
            nics.append(nic)
        running = root.get("id") not in (None, "-1")
        vms.append({"name": vm["name"], "domain": r["domain"],
                    "uuid": (root.findtext("uuid") or "").strip(),
                    "readiness": "powered_on" if running else "defined", "nics": nics})
    return validate("inventory", {"v": "0.2", "stack": {"id": stack["id"], "name": stack["name"]},
                                  "host": host or stack["host"], "vms": vms})


def _was_protected(xml: str) -> bool:
    return bool((read_mark(xml) or {}).get("protect")) if xml else False


def _protected(backend: Backend, kind: str, name: str) -> bool:
    get = backend.domain_xml if kind == "domain" else backend.network_xml
    return _was_protected(get(name, True))


def _marked(stack_id: str, backend: Backend) -> list[tuple[str, str, dict]]:
    """(kind, name, mark) of every domain and network carrying this stack's mark."""
    out = []
    for kind, names, get in (("domain", backend.domain_names(), backend.domain_xml),
                             ("network", backend.network_names(), backend.network_xml)):
        for name in names:
            mark = read_mark(get(name, True))
            if mark and mark["id"] == stack_id:
                out.append((kind, name, mark))
    return out


def protected(stack_id: str, backend: Backend) -> list[str]:
    """``kind name`` of each object of this stack whose mark says protect."""
    return [f"{kind} {name}" for kind, name, mark in _marked(stack_id, backend)
            if mark.get("protect")]


def set_protect(stack_id: str, backend: Backend, writer, on: bool) -> list[str]:
    """Stamp (or clear) protect on every object of this stack. Only the mark changes:
    no redefine, no restart. Returns ``kind name`` of the objects whose flag changed."""
    changed = []
    for kind, name, mark in _marked(stack_id, backend):
        if bool(mark.get("protect")) == on:
            continue
        element = mark_element(mark, mark.get("spec_hash", ""), mark.get("generation", 0), on)
        (writer.mark_domain if kind == "domain" else writer.mark_network)(name, element)
        changed.append(f"{kind} {name}")
    return changed


def destroy(stack: dict, backend: Backend, writer, paths: Paths | None = None) -> dict:
    """Remove everything that carries this stack's mark, its volumes and its seeds.
    A protected stack is refused before anything is removed."""
    paths = paths or Paths()
    sid = stack["id"]
    if held := protected(sid, backend):
        raise LeverError("protected, nothing removed: " + ", ".join(held)
                         + " (unprotect the stack first)")
    report = Report()
    for kind, names, get, remove in (
            ("domain", backend.domain_names(), backend.domain_xml, writer.remove_domain),
            ("network", backend.network_names(), backend.network_xml, writer.remove_network)):
        for name in names:
            mark = read_mark(get(name, True))
            if mark and mark["id"] == sid:
                remove(name)
                report.did(kind, name, "delete")
    try:
        vols = writer.volume_names(POOL)
    except LeverError:
        vols = []
    for vol in vols:
        if vol.startswith(f"{short_id(sid)}-"):
            writer.delete_volume(POOL, vol)
            report.did("volume", vol, "delete")
    seeds = paths.seeds / sid
    if seeds.is_dir():
        shutil.rmtree(seeds)
        report.did("seed", sid, "delete")
    return report.as_dict()
