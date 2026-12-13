"""Read-only plan: rendered XML vs what libvirt reports (docs/13 Spec hash and drift).

E1: drift compares the rendered XML with the INACTIVE XML. Live vs inactive only sets
`reboot_needed`. Both sides go through `managed()`, which keeps the managed fields of
schema 1 in a comparable form and drops everything libvirt adds or owns.
"""
from __future__ import annotations

import ipaddress
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .backend import Backend
from .errors import LeverError
from .identity import collisions, nat_bridge, network_name
from .marks import NS, read_mark
from .render import render, spec_hash

# Memory unit to bytes (libvirt formatdomain "memory": KB is 1000, KiB and k are 1024).
_UNITS = {"b": 1, "bytes": 1, "KB": 10**3, "k": 2**10, "KiB": 2**10, "MB": 10**6,
          "M": 2**20, "MiB": 2**20, "GB": 10**9, "G": 2**30, "GiB": 2**30,
          "TB": 10**12, "T": 2**40, "TiB": 2**40}
# libvirt expands machine aliases: pc-q35-8.2 is q35, pc-i440fx-8.2 is pc.
_MACHINE = re.compile(r"^pc-(q35|i440fx)-.*$")


def _memory(el: ET.Element | None) -> str:
    if el is None:
        return ""
    kib = int(el.text.strip()) * _UNITS.get(el.get("unit", "KiB"), 1024) // 1024
    return f"{kib // 1024} MiB" if kib % 1024 == 0 else f"{kib} KiB"


def _boot(el: ET.Element) -> str:
    b = el.find("boot")
    return f" boot={b.get('order')}" if b is not None else ""


def _mark_fields(root: ET.Element, out: dict) -> None:
    mark = root.find(f"metadata/{{{NS}}}stack")
    for k in ("id", "name", "owner", "host"):
        out[f"mark {k}"] = (mark.findtext(f"{{{NS}}}{k}") or "").strip() \
            if mark is not None else ""


def _domain(root: ET.Element) -> dict[str, str]:
    out = {"name": root.findtext("name", "").strip(), "uuid": root.findtext("uuid", "").strip()}
    out["memory"] = _memory(root.find("memory"))
    out["currentMemory"] = _memory(root.find("currentMemory")) or out["memory"]
    out["vcpu"] = root.findtext("vcpu", "").strip()
    os_ = root.find("os")
    if os_ is not None:
        machine = os_.find("type").get("machine", "") if os_.find("type") is not None else ""
        out["machine"] = _MACHINE.sub(lambda m: "q35" if m[1] == "q35" else "pc", machine)
        loader = os_.find("loader")
        efi = os_.get("firmware") == "efi" or (
            loader is not None and loader.get("type") == "pflash")
        out["firmware"] = "efi" if efi else "bios"
    cpu = root.find("cpu")
    out["cpu mode"] = cpu.get("mode", "") if cpu is not None else ""
    devs = root.find("devices")
    if devs is None:
        devs = ET.Element("devices")
    for disk in devs.findall("disk"):
        target = disk.find("target")
        src = disk.find("source")
        src = src.attrib if src is not None else {}
        where = (f"{src['pool']}/{src.get('volume', '')}" if "pool" in src
                 else src.get("file") or src.get("dev") or "")
        drv = disk.find("driver")
        extra = "".join(f" {k}={drv.get(k)}" for k in ("cache", "io")
                        if drv is not None and drv.get(k))
        ro = " readonly" if disk.find("readonly") is not None else ""
        out[f"disk {target.get('dev') if target is not None else '?'}"] = (
            f"{disk.get('device', 'disk')} bus={target.get('bus', '') if target is not None else ''}"
            f" source={where}{_boot(disk)}{extra}{ro}")
    for nic in devs.findall("interface"):
        mac = nic.find("mac")
        src = nic.find("source")
        src = src.attrib if src is not None else {}
        kind = nic.get("type", "")
        where = src.get("network") if kind == "network" else src.get("bridge", "")
        model = nic.find("model")
        vlan = nic.find("vlan/tag")
        out[f"nic {mac.get('address') if mac is not None else '?'}"] = (
            f"{kind} source={where} model={model.get('type') if model is not None else ''}"
            f"{_boot(nic)}" + (f" vlan={vlan.get('id')}" if vlan is not None else ""))
    out["graphics"] = ",".join(sorted(g.get("type", "") for g in devs.findall("graphics")))
    out["serial"] = ",".join(s.get("type", "") for s in devs.findall("serial"))
    tpm = devs.find("tpm")
    out["tpm"] = tpm.get("model", "") if tpm is not None else ""
    _mark_fields(root, out)
    return out


def _network(root: ET.Element) -> dict[str, str]:
    out = {"name": root.findtext("name", "").strip()}
    fwd = root.find("forward")
    out["forward"] = fwd.get("mode", "nat") if fwd is not None else ""
    br = root.find("bridge")
    out["bridge"] = br.get("name", "") if br is not None else ""
    for ip in root.findall("ip"):
        key = f"ip {ip.get('address')}"
        out[key] = ip.get("netmask") or ip.get("prefix", "")
        for r in ip.findall("dhcp/range"):
            out[f"{key} range"] = f"{r.get('start')}-{r.get('end')}"
        for h in ip.findall("dhcp/host"):
            out[f"dhcp host {h.get('mac')}"] = f"{h.get('name', '')} {h.get('ip', '')}"
    opts = [o.get("value", "") for o in root.iter()
            if o.tag.endswith("}option") and "dnsmasq" in o.tag]
    out["dnsmasq options"] = "; ".join(opts)
    _mark_fields(root, out)
    return out


def managed(xml: str | bytes) -> dict[str, str]:
    """The managed fields of a domain or network XML, normalised for comparison."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise LeverError(f"cannot parse XML from libvirt: {e}") from e
    return _domain(root) if root.tag == "domain" else _network(root)


def diff(have: dict[str, str], want: dict[str, str]) -> list[str]:
    """`field: host value -> rendered value` for every managed field that differs."""
    return [f"{k}: {have.get(k) or '(none)'} -> {want.get(k) or '(none)'}"
            for k in sorted(have.keys() | want.keys()) if have.get(k, "") != want.get(k, "")]


def _row(kind: str, name: str, data: bytes, backend: Backend, stack_id: str) -> dict:
    get = backend.domain_xml if kind == "domain" else backend.network_xml
    inactive = get(name, True)
    if not inactive:
        return {"kind": kind, "name": name, "state": "create", "diff": []}
    mark = read_mark(inactive)
    if not mark or mark["id"] != stack_id:
        return {"kind": kind, "name": name, "state": "conflict", "diff": [],
                "holder": mark["id"] if mark else "unmarked"}
    have = managed(inactive)
    changes = diff(have, managed(data))
    want_hash = spec_hash(data)
    if mark.get("spec_hash") != want_hash:
        state = "update"
        changes = changes or [f"spec-hash: {mark.get('spec_hash') or '(none)'} -> {want_hash}"]
    else:
        state = "drift" if changes else "ok"
    row = {"kind": kind, "name": name, "state": state, "diff": changes}
    if kind == "domain":
        live = get(name, False)
        row["reboot_needed"] = bool(live) and managed(live) != have
    return row


def _ipv4(xml: str) -> list[ipaddress.IPv4Network]:
    """The IPv4 ranges of a network XML (`<ip>` with netmask or prefix)."""
    out = []
    for ip in ET.fromstring(xml).findall("ip"):
        mask = ip.get("prefix") or ip.get("netmask")
        if ip.get("family", "ipv4") == "ipv4" and ip.get("address") and mask:
            out.append(ipaddress.ip_network(f"{ip.get('address')}/{mask}", strict=False))
    return out


def _active_ranges(backend: Backend, stack_id: str) -> list[tuple[str, str, list]]:
    """(name, holder, IPv4 ranges) of every active network not marked with *stack_id*."""
    out = []
    for name in backend.network_names():
        if not backend.network_active(name):
            continue
        xml = backend.network_xml(name, False)
        mark = read_mark(xml) if xml else None
        if xml and not (mark and mark["id"] == stack_id):
            out.append((name, mark["id"] if mark else "unmarked", _ipv4(xml)))
    return out


def _overlaps(rows: list[dict], stack: dict, backend: Backend) -> None:
    """Turn a NAT network row into `conflict` when an active foreign network shares its range,
    or when an address on a host interface outside libvirt (Docker, the LAN) does.

    libvirt refuses to start a network whose range overlaps an active one."""
    cidrs = {network_name(stack, n["name"]): ipaddress.ip_network(n["cidr"], strict=False)
             for n in stack.get("networks", []) if n["kind"] == "nat"}
    todo = [r for r in rows if r["kind"] == "network" and r["name"] in cidrs
            and r["state"] != "conflict"]
    if not todo:
        return
    foreign = _active_ranges(backend, stack["id"])
    for r in todo:
        cidr = cidrs[r["name"]]
        clash = [(name, holder, net) for name, holder, nets in foreign
                 for net in nets if net.overlaps(cidr)]
        if clash:
            r.update(state="conflict", holder=clash[0][1], diff=[
                f"cidr {cidr} overlaps network {name} ({net}, active)"
                for name, _, net in clash])
    todo = [r for r in todo if r["state"] != "conflict"]
    read = getattr(backend, "host_addresses", None)
    if not todo or read is None:
        return
    bridges = {nat_bridge(stack["id"], n["name"]) for n in stack.get("networks", [])
               if n["kind"] == "nat"}
    for name in backend.network_names():
        xml = backend.network_xml(name, False)
        if not xml:
            continue
        root = ET.fromstring(xml)
        fwd = root.find("forward")
        # bridge mode (or no <ip>) means an existing host bridge such as br0: still a host interface
        if root.find("ip") is not None and (fwd is None or fwd.get("mode") != "bridge"):
            bridges.update(b.get("name") for b in root.findall("bridge"))
    host = [(ifname, addr) for ifname, addr in read() if ifname not in bridges]
    for r in todo:
        cidr = cidrs[r["name"]]
        clash = [(ifname, addr) for ifname, addr in host
                 if ipaddress.ip_interface(addr).network.overlaps(cidr)]
        if clash:
            r.update(state="conflict", holder="host", diff=[
                f"cidr {cidr} overlaps host interface {ifname} ({addr})"
                for ifname, addr in clash])


def plan(stack: dict, backend: Backend) -> dict:
    """One row per rendered domain and NAT network, plus `delete` rows for our leftovers."""
    if problems := collisions(stack):
        raise LeverError("; ".join(problems))
    sid = stack["id"]
    rows, wanted = [], {"domain": set(), "network": set()}
    for path, data in render(stack).items():
        kind, name = Path(path).stem.split("-", 1)
        wanted[kind].add(name)
        rows.append(_row(kind, name, data, backend, sid))
    _overlaps(rows, stack, backend)
    for kind, names, get in (("domain", backend.domain_names(), backend.domain_xml),
                             ("network", backend.network_names(), backend.network_xml)):
        for name in names:
            if name in wanted[kind]:
                continue
            mark = read_mark(get(name, True))
            if mark and mark["id"] == sid:
                rows.append({"kind": kind, "name": name, "state": "delete", "diff": []})
    from .schema import validate

    return validate("plan", {"v": "0.2", "stack": {"id": sid, "name": stack["name"]},
                             "rows": rows})
