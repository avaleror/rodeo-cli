"""Acceptance test for lever phase 1 PR 3: read-only plan.

Copied into tests/ by the slow sensor. Do not edit the copy.
The fake backend returns XML shaped the way libvirt reports it: comments dropped,
units in KiB, addresses, aliases, emulator, auto controllers, expanded machine type,
firmware loader and nvram filled in, live-only metadata fields.
"""
from __future__ import annotations

import copy
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

STACK_ID = "5b0c1a2f-3d4e-4f60-8a71-92b3c4d5e6f7"
OTHER_ID = "0f0e0d0c-0b0a-4909-8807-060504030201"
NS = "https://lever.example/ns/stack/1"
SHA = "a" * 64

STACK = {
    "v": "0.2", "id": STACK_ID, "name": "demo", "owner": "team-a", "host": "kvm01",
    "networks": [
        {"name": "lab", "kind": "nat", "cidr": "192.168.140.0/24"},
        {"name": "lan", "kind": "bridge", "bridge": "br0"},
    ],
    "vms": [
        {"name": "node1", "memory_mib": 4096, "vcpus": 2, "firmware": "efi",
         "disks": [{"name": "root", "size_gib": 40,
                    "image": {"url": "https://example.org/x.qcow2", "sha256": SHA}}],
         "nics": [{"name": "mgmt", "network": "lab", "ip": "192.168.140.10"},
                  {"name": "data", "network": "lan"}]},
        {"name": "node2", "memory_mib": 2048, "vcpus": 1, "firmware": "bios",
         "disks": [{"name": "root", "size_gib": 20}],
         "nics": [{"name": "mgmt", "network": "lab"}]},
    ],
}

ET.register_namespace("lever", NS)


def _rendered():
    from rodeo.lever.render import render, spec_hash
    out = {}
    for path, data in render(copy.deepcopy(STACK)).items():
        out[Path(path).name] = (data, spec_hash(data))
    return out


def libvirtify(data: bytes, spec_hash: str | None, *, live=False, generation=3) -> str:
    """Turn rendered bytes into what libvirt would hand back."""
    text = re.sub(r"<!--.*?-->\s*", "", data.decode(), flags=re.S)
    root = ET.fromstring(text)
    if root.tag == "domain":
        if live:
            root.set("id", "7")
        mem = root.find("memory")
        unit = mem.get("unit", "KiB")
        kib = int(mem.text) * {"KiB": 1, "MiB": 1024, "GiB": 1024 * 1024}[unit]
        mem.set("unit", "KiB")
        mem.text = str(kib)
        if root.find("currentMemory") is None:
            cm = ET.Element("currentMemory", unit="KiB")
            cm.text = str(kib)
            root.insert(list(root).index(mem) + 1, cm)
        os_ = root.find("os")
        t = os_.find("type")
        t.set("machine", "pc-q35-8.2")
        if os_.get("firmware") == "efi":
            ET.SubElement(os_, "loader", readonly="yes", type="pflash").text = \
                "/usr/share/qemu/ovmf-x86_64-ms-code.bin"
            ET.SubElement(os_, "nvram",
                          template="/usr/share/qemu/ovmf-x86_64-ms-vars.bin").text = \
                f"/var/lib/libvirt/qemu/nvram/{root.findtext('name')}_VARS.fd"
        devs = root.find("devices")
        emu = ET.Element("emulator")
        emu.text = "/usr/bin/qemu-system-x86_64"
        devs.insert(0, emu)
        for i, el in enumerate(devs.findall("interface")):
            ET.SubElement(el, "address", type="pci", domain="0x0000", bus=f"0x0{i + 1}",
                          slot="0x00", function="0x0")
            if live:
                ET.SubElement(el, "target", dev=f"vnet{i}")
                ET.SubElement(el, "alias", name=f"net{i}")
        for i, el in enumerate(devs.findall("disk")):
            ET.SubElement(el, "address", type="drive", controller="0", bus="0",
                          target="0", unit=str(i))
        ET.SubElement(devs, "controller", type="usb", index="0", model="qemu-xhci")
        ET.SubElement(devs, "controller", type="pci", index="0", model="pcie-root")
        if live:
            ET.SubElement(root, "seclabel", type="dynamic", model="selinux", relabel="yes")
    else:
        ET.SubElement(root, "uuid").text = "0d1e2f30-4152-6374-8596-a7b8c9d0e1f2"
        br = root.find("bridge")
        br.set("stp", "on")
        br.set("delay", "0")
        ET.SubElement(root, "mac", address="52:54:00:aa:bb:cc")
        if live:
            root.set("connections", "2")
    mark = root.find(f"metadata/{{{NS}}}stack")
    if mark is not None and spec_hash is not None:
        ET.SubElement(mark, f"{{{NS}}}generation").text = str(generation)
        ET.SubElement(mark, f"{{{NS}}}spec-hash").text = spec_hash
    return ET.tostring(root, encoding="unicode")


class Fake:
    """Read-only backend. Any write method would be an AttributeError."""

    def __init__(self, domains=None, networks=None):
        self.domains = domains or {}
        self.networks = networks or {}

    def domain_names(self):
        return list(self.domains)

    def domain_xml(self, name, inactive):
        d = self.domains.get(name)
        if d is None:
            return ""
        return d[0] if inactive else d[1]

    def network_names(self):
        return list(self.networks)

    def network_xml(self, name, inactive):
        n = self.networks.get(name)
        if n is None:
            return ""
        return n[0] if inactive else n[1]

    def network_active(self, name):
        return name in self.networks


def _applied():
    """A host where apply ran: every object present, marked, hash stamped."""
    r = _rendered()
    doms, nets = {}, {}
    for fname, (data, h) in r.items():
        name = fname.split("-", 1)[1][:-4]
        both = (libvirtify(data, h), libvirtify(data, h, live=True))
        (doms if fname.startswith("domain-") else nets)[name] = both
    return doms, nets


def _plan(backend):
    from rodeo.lever.plan import plan
    from rodeo.lever.schema import validate
    doc = plan(copy.deepcopy(STACK), backend)
    validate("plan", doc)
    return {(r["kind"], r["name"]): r for r in doc["rows"]}


def test_empty_host_all_create():
    rows = _plan(Fake())
    assert {k: r["state"] for k, r in rows.items()} == {
        ("domain", "demo-node1"): "create",
        ("domain", "demo-node2"): "create",
        ("network", "demo-lab"): "create",
    }


def test_applied_host_is_ok_despite_libvirt_noise():
    doms, nets = _applied()
    rows = _plan(Fake(doms, nets))
    bad = {k: (r["state"], r["diff"]) for k, r in rows.items() if r["state"] != "ok"}
    assert not bad, bad
    assert not any(r.get("reboot_needed") for r in rows.values())


def test_hash_change_is_update():
    doms, nets = _applied()
    inactive, live = doms["demo-node1"]
    doms["demo-node1"] = (re.sub(r"sha256:[0-9a-f]+", "sha256:" + "0" * 64, inactive), live)
    rows = _plan(Fake(doms, nets))
    assert rows[("domain", "demo-node1")]["state"] == "update"


def test_hand_edit_of_inactive_xml_is_drift():
    doms, nets = _applied()
    inactive, live = doms["demo-node1"]
    edited = inactive.replace(">4194304<", ">8388608<")
    assert edited != inactive
    doms["demo-node1"] = (edited, edited.replace("<domain ", "<domain id='7' ", 1))
    rows = _plan(Fake(doms, nets))
    row = rows[("domain", "demo-node1")]
    assert row["state"] == "drift"
    assert any("memory" in d for d in row["diff"]), row["diff"]


def test_live_only_difference_is_ok_with_reboot_needed():
    doms, nets = _applied()
    inactive, live = doms["demo-node1"]
    doms["demo-node1"] = (inactive, live.replace(">4194304<", ">2097152<"))
    rows = _plan(Fake(doms, nets))
    row = rows[("domain", "demo-node1")]
    assert row["state"] == "ok"
    assert row["reboot_needed"] is True


def test_conflicts_name_the_holder():
    doms, nets = _applied()
    inactive, live = doms["demo-node1"]
    doms["demo-node1"] = tuple(
        re.sub(r"<metadata>.*</metadata>", "", x, flags=re.S) for x in (inactive, live))
    inactive2, live2 = doms["demo-node2"]
    doms["demo-node2"] = tuple(x.replace(STACK_ID, OTHER_ID) for x in (inactive2, live2))
    rows = _plan(Fake(doms, nets))
    assert rows[("domain", "demo-node1")]["state"] == "conflict"
    assert rows[("domain", "demo-node1")]["holder"] == "unmarked"
    assert rows[("domain", "demo-node2")]["state"] == "conflict"
    assert rows[("domain", "demo-node2")]["holder"] == OTHER_ID


def test_ours_but_gone_from_stack_is_delete_and_foreign_is_ignored():
    doms, nets = _applied()
    doms["demo-old"] = doms["demo-node2"]
    doms["someone-else"] = ("<domain type='kvm'><name>someone-else</name></domain>",) * 2
    rows = _plan(Fake(doms, nets))
    assert rows[("domain", "demo-old")]["state"] == "delete"
    assert ("domain", "someone-else") not in rows


def test_plan_has_no_write_path():
    src = "".join(p.read_text() for p in
                  (Path(__file__).resolve().parents[1] / "rodeo" / "lever").rglob("*.py")
                  if p.name in ("plan.py", "backend.py"))
    assert "openReadOnly" in src
    for word in ("defineXML", "undefine", ".create(", ".destroy(", "setMetadata",
                 "networkDefineXML"):
        assert word not in src, word


def test_module_entry(tmp_path, capsys):
    import yaml
    from rodeo.lever.__main__ import main
    p = tmp_path / "stack.yaml"
    p.write_text(yaml.safe_dump(STACK))
    assert main(["plan", str(p)], backend=Fake()) == 2
    doc = json.loads(capsys.readouterr().out)
    assert doc["v"] == "0.2" and len(doc["rows"]) == 3
    doms, nets = _applied()
    assert main(["plan", str(p)], backend=Fake(doms, nets)) == 0
    bad = tmp_path / "bad.yaml"
    bad.write_text("v: '0.2'\nname: demo\n")
    assert main(["plan", str(bad)], backend=Fake()) == 1


def test_libvirt_import_error_is_clear(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "libvirt", None)
    from rodeo.lever.backend import LibvirtBackend
    with pytest.raises(Exception) as exc:
        LibvirtBackend("test:///default").domain_names()
    assert "libvirt-python" in str(exc.value)
