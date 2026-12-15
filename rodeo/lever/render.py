"""Render a stack into byte-stable libvirt XML (docs/13 Deterministic rendering rules).

Pure function of the stack: no host queries, no clock. Fixed order, two-space
indent, LF, trailing newline, header with the schema version only. No <address>,
no <emulator>, no loader or nvram paths (docs/16 E5).
"""
from __future__ import annotations

import hashlib
import ipaddress
from pathlib import Path
from xml.sax.saxutils import escape

from .errors import LeverError
from .identity import nat_bridge, network_name, resolve, short_id
from .marks import NS

HEADER = "<!-- lever schema 1 -->"
POOL = "lever"
IMAGES = "/var/lib/lever/images"
SEEDS = "/var/lib/lever/seeds"
DNSMASQ = "http://libvirt.org/schemas/network/dnsmasq/1.0"


def _a(value) -> str:
    """Single-quoted XML attribute value."""
    return "'" + escape(str(value), {"'": "&apos;", '"': "&quot;"}) + "'"


def _t(value) -> str:
    return escape(str(value))


def _bytes(lines: list[str]) -> bytes:
    return ("\n".join([HEADER, *lines]) + "\n").encode()


def _mark(stack: dict, indent: str) -> list[str]:
    lines = [f"{indent}<metadata>", f"{indent}  <lever:stack xmlns:lever={_a(NS)}>"]
    lines += [f"{indent}    <lever:{k}>{_t(stack[k])}</lever:{k}>"
              for k in ("id", "name", "owner", "host")]
    return lines + [f"{indent}  </lever:stack>", f"{indent}</metadata>"]


def _dev(prefix: str, i: int) -> str:
    if i >= 26:
        raise LeverError(f"too many {prefix} devices (max 26)")
    return prefix + "abcdefghijklmnopqrstuvwxyz"[i]


DIRECT_CACHE = ("none", "directsync")


def _disk_driver(disk: dict, v3: bool, iothread: bool) -> str:
    if not v3:
        return "      <driver name='qemu' type='qcow2'/>"
    extra = " iothread='1'" if iothread else ""
    cache = disk.get("cache", "none")
    return (f"      <driver name='qemu' type='qcow2' cache={_a(cache)}"
            f" io={_a(disk.get('io', default_io(cache)))}{extra}/>")


def default_io(cache: str) -> str:
    """QEMU takes io='native' only with a cache that bypasses the host page cache."""
    return "native" if cache in DIRECT_CACHE else "threads"


def _domain(stack: dict, vm: dict, res: dict, nets: dict) -> bytes:
    efi = vm.get("firmware") == "efi"
    # v 0.2 renders byte for byte as before. v 0.3 adds its fields, with tuned defaults.
    v3 = stack["v"] != "0.2"
    iothread = v3 and vm.get("iothread", True)
    lines = [
        "<domain type='kvm'>",
        f"  <name>{_t(res['domain'])}</name>",
        f"  <uuid>{res['uuid']}</uuid>",
    ]
    if v3 and "description" in vm:
        lines.append(f"  <description>{_t(vm['description'])}</description>")
    lines += [
        *_mark(stack, "  "),
        f"  <memory unit='MiB'>{vm['memory_mib']}</memory>",
        f"  <vcpu placement='static'>{vm['vcpus']}</vcpu>",
    ]
    if iothread:
        lines.append("  <iothreads>1</iothreads>")
    lines += [
        "  <os firmware='efi'>" if efi else "  <os>",
        "    <type arch='x86_64' machine='q35'>hvm</type>",
    ]
    if efi and stack["v"] not in ("0.2", "0.3", "0.4"):
        # v 0.5: ask for flash firmware with its own NVRAM. Left to itself libvirt may pick
        # a stateless ROM (the SEV build on openSUSE), which forgets EFI boot entries.
        lines.append("    <loader type='pflash'/>")
    if efi:
        lines += [
            "    <firmware>",
            "      <feature enabled='no' name='secure-boot'/>",
            "      <feature enabled='no' name='enrolled-keys'/>",
            "    </firmware>",
        ]
    lines += [
        "  </os>",
        "  <features>",
        "    <acpi/>",
        "    <apic/>",
        "  </features>",
        "  <cpu mode='host-passthrough' check='none' migratable='on'/>",
    ]
    if v3 and vm.get("clock", "tuned") == "tuned":
        lines += [
            "  <clock offset='utc'>",
            "    <timer name='rtc' tickpolicy='catchup'/>",
            "    <timer name='pit' tickpolicy='delay'/>",
            "    <timer name='hpet' present='no'/>",
            "  </clock>",
        ]
    else:
        lines.append("  <clock offset='utc'/>")
    lines += [
        "  <on_poweroff>destroy</on_poweroff>",
        "  <on_reboot>restart</on_reboot>",
        "  <on_crash>destroy</on_crash>",
        "  <devices>",
    ]
    # libvirt boots strictly from devices with a boot order, so the first disk and the
    # image CD-ROM always get one: the lowest numbers no NIC `boot:` uses, disk first.
    used = {nic["boot"] for nic in vm["nics"] if "boot" in nic}
    free = (n for n in range(1, len(used) + 3) if n not in used)
    disk_boot = next(free) if vm["disks"] else None
    cdrom_boot = next(free) if "cdrom" in vm else None
    sid = short_id(stack["id"])
    for i, disk in enumerate(vm["disks"]):
        vol = f"{sid}-{vm['name']}-{disk['name']}.qcow2"
        lines += [
            "    <disk type='volume' device='disk'>",
            _disk_driver(disk, v3, iothread),
            f"      <source pool={_a(POOL)} volume={_a(vol)}/>",
            f"      <target dev={_a(_dev('vd', i))} bus='virtio'/>",
        ]
        if i == 0:
            lines.append(f"      <boot order='{disk_boot}'/>")
        lines.append("    </disk>")
    media = []
    if "cdrom" in vm:
        media.append(f"{IMAGES}/{vm['cdrom']['sha256']}.iso")
    if "user_data" in vm:
        media.append(f"{SEEDS}/{stack['id']}/{vm['name']}.iso")
    for i, path in enumerate(media):
        lines += [
            "    <disk type='file' device='cdrom'>",
            "      <driver name='qemu' type='raw'/>",
            f"      <source file={_a(path)}/>",
            f"      <target dev={_a(_dev('sd', i))} bus='sata'/>",
            "      <readonly/>",
        ]
        if i == 0 and cdrom_boot:
            lines.append(f"      <boot order='{cdrom_boot}'/>")
        lines.append("    </disk>")
    for nic, r in zip(vm["nics"], res["nics"]):
        net = nets[nic["network"]]
        if net["kind"] == "nat":
            kind, source = "network", f"network={_a(network_name(stack, net['name']))}"
        elif net["kind"] == "bridge":
            kind, source = "bridge", f"bridge={_a(net['bridge'])}"
        else:
            kind, source = "bridge", f"bridge={_a('brv' + str(net['tag']))}"
        lines += [
            f"    <interface type='{kind}'>",
            f"      <mac address={_a(r['mac'])}/>",
            f"      <source {source}/>",
            f"      <model type={_a(nic.get('model', 'virtio'))}/>",
        ]
        if "boot" in nic:
            lines.append(f"      <boot order='{nic['boot']}'/>")
        lines.append("    </interface>")
    if vm.get("tpm"):
        lines += [
            "    <tpm model='tpm-crb'>",
            "      <backend type='emulator' version='2.0'/>",
            "    </tpm>",
        ]
    lines += [
        "    <serial type='pty'>",
        "      <target port='0'/>",
        "    </serial>",
        "    <console type='pty'>",
        "      <target type='serial' port='0'/>",
        "    </console>",
    ]
    if "serial_log" in vm:
        lines += [
            "    <serial type='file'>",
            f"      <source path={_a(vm['serial_log'])} append='on'/>",
            "      <target port='1'/>",
            "    </serial>",
        ]
    lines += [
        "    <graphics type='vnc' autoport='yes' listen='127.0.0.1'/>",
        "    <rng model='virtio'>",
        "      <backend model='random'>/dev/urandom</backend>",
        "    </rng>",
        "  </devices>",
        "</domain>",
    ]
    return _bytes(lines)


def _dns(stack: dict, net: dict) -> list[str]:
    """v 0.3: the local domain, a name per VM with a fixed ip here, then dns_hosts.
    libvirt takes one <host> per ip, so names for the same ip share it."""
    if stack["v"] == "0.2" or "domain" not in net:
        return []
    domain = net["domain"]
    names: dict[str, list[str]] = {}
    pairs = [(nic["ip"], f"{vm['name']}.{domain}") for vm in stack["vms"]
             for nic in vm["nics"] if nic["network"] == net["name"] and "ip" in nic]
    pairs += [(h["ip"], h["hostname"]) for h in net.get("dns_hosts", [])]
    for ip, name in pairs:
        if name not in names.setdefault(ip, []):
            names[ip].append(name)
    lines = [f"  <domain name={_a(domain)} localOnly='yes'/>", "  <dns>"]
    for ip, hostnames in names.items():
        lines.append(f"    <host ip='{ip}'>")
        lines += [f"      <hostname>{_t(n)}</hostname>" for n in hostnames]
        lines.append("    </host>")
    lines.append("  </dns>")
    return lines


def _network(stack: dict, net: dict, resolved: dict) -> bytes:
    cidr = ipaddress.ip_network(net["cidr"], strict=False)
    if cidr.prefixlen > 30:
        raise LeverError(f"network {net['name']}: cidr {net['cidr']} is too small")
    gateway = cidr.network_address + 1
    pxe = net.get("pxe")
    lines = [
        f"<network xmlns:dnsmasq={_a(DNSMASQ)}>" if pxe else "<network>",
        f"  <name>{_t(network_name(stack, net['name']))}</name>",
        *_mark(stack, "  "),
        "  <forward mode='nat'/>",
        f"  <bridge name={_a(nat_bridge(stack['id'], net['name']))} stp='on' delay='0'/>",
        *_dns(stack, net),
        f"  <ip address='{gateway}' netmask='{cidr.netmask}'>",
        "    <dhcp>",
        f"      <range start='{cidr.network_address + cidr.num_addresses // 2}'"
        f" end='{cidr.broadcast_address - 1}'/>",
    ]
    for vm in stack["vms"]:
        for nic, r in zip(vm["nics"], resolved[vm["name"]]["nics"]):
            if nic["network"] != net["name"] or "ip" not in nic:
                continue
            ip = ipaddress.ip_address(nic["ip"])
            if ip not in cidr or ip == gateway:
                raise LeverError(f"vm {vm['name']} nic {nic['name']}: ip {ip} not usable "
                                 f"in {net['cidr']} (gateway {gateway})")
            lines.append(f"      <host mac={_a(r['mac'])} name={_a(vm['name'])} ip='{ip}'/>")
    lines += ["    </dhcp>", "  </ip>"]
    if pxe:
        opts = ["enable-tftp", f"tftp-root={pxe['tftp_root']}"]
        if "script_url" in pxe:
            opts += ["dhcp-userclass=set:ipxe,iPXE",
                     f"dhcp-boot=tag:!ipxe,{pxe['boot_file']}",
                     f"dhcp-boot=tag:ipxe,{pxe['script_url']}"]
        else:
            opts.append(f"dhcp-boot={pxe['boot_file']}")
        lines += ["  <dnsmasq:options>",
                  *[f"    <dnsmasq:option value={_a(o)}/>" for o in opts],
                  "  </dnsmasq:options>"]
    lines.append("</network>")
    return _bytes(lines)


def render(stack: dict) -> dict[str, bytes]:
    """Relative path under rendered/<host>/ to file bytes, for every domain and NAT network."""
    resolved = resolve(stack)
    nets = {n["name"]: n for n in stack["networks"]}
    base = f"rendered/{stack['host']}"
    out = {}
    for vm in stack["vms"]:
        res = resolved[vm["name"]]
        out[f"{base}/domain-{res['domain']}.xml"] = _domain(stack, vm, res, nets)
    for net in stack["networks"]:
        if net["kind"] == "nat":
            out[f"{base}/network-{network_name(stack, net['name'])}.xml"] = \
                _network(stack, net, resolved)
    return out


def spec_hash(xml_bytes: bytes) -> str:
    return "sha256:" + hashlib.sha256(xml_bytes).hexdigest()


def check(stack: dict, root: str | Path) -> list[str]:
    """Paths under root/rendered/<host>/ that differ from render(stack), are missing or extra."""
    root = Path(root)
    want = render(stack)
    host_dir = root / "rendered" / stack["host"]
    have = {p.relative_to(root).as_posix() for p in host_dir.glob("*.xml")} \
        if host_dir.is_dir() else set()
    bad = [p for p, b in want.items()
           if p not in have or (root / p).read_bytes() != b]
    return sorted(bad + sorted(have - want.keys()))
