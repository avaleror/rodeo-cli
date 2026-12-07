"""Acceptance test for lever phase 1 PR 2: identity and renderer.

Copied into tests/ by the slow sensor. Do not edit the copy.
"""
from __future__ import annotations

import copy
import hashlib
import ipaddress
import uuid
import xml.etree.ElementTree as ET

import pytest

STACK_ID = "5b0c1a2f-3d4e-4f60-8a71-92b3c4d5e6f7"
NS = "https://lever.example/ns/stack/1"
LEVER_NS = uuid.UUID("8263e936-68fc-48ee-b7d4-88d8bed161b7")
SHA = "a" * 64
DNSMASQ = "http://libvirt.org/schemas/network/dnsmasq/1.0"

STACK = {
    "v": "0.2",
    "id": STACK_ID,
    "name": "demo",
    "owner": "team-a",
    "host": "kvm01",
    "networks": [
        {"name": "lab", "kind": "nat", "cidr": "192.168.140.0/24",
         "pxe": {"tftp_root": "/srv/tftp", "boot_file": "ipxe.efi",
                 "script_url": "http://192.168.140.1:8080/boot.ipxe"}},
        {"name": "lan", "kind": "bridge", "bridge": "br0"},
        {"name": "v100", "kind": "vlan", "parent": "br0", "tag": 100},
    ],
    "vms": [
        {
            "name": "node1", "memory_mib": 4096, "vcpus": 2, "firmware": "efi",
            "disks": [
                {"name": "root", "size_gib": 40,
                 "image": {"url": "https://example.org/sles.qcow2", "sha256": SHA}},
                {"name": "data", "size_gib": 100},
            ],
            "cdrom": {"url": "https://example.org/boot.iso", "sha256": SHA},
            "nics": [
                {"name": "mgmt", "network": "lab", "ip": "192.168.140.10", "boot": 1},
                {"name": "data", "network": "lan", "mac": "0e:00:00:00:00:01"},
                {"name": "tagged", "network": "v100"},
            ],
            "user_data": "seeds/node1.yaml",
        },
        {"name": "node2", "memory_mib": 2048, "vcpus": 1, "firmware": "bios",
         "uuid": "11111111-2222-4333-8444-555555555555", "domain": "custom-node2",
         "disks": [{"name": "root", "size_gib": 20}],
         "nics": [{"name": "mgmt", "network": "lab"}]},
    ],
}


def mac(vm, nic):
    h = hashlib.sha256(f"{STACK_ID}/{vm}/{nic}".encode()).digest()[:5]
    return "0e:" + ":".join(f"{b:02x}" for b in h)


def test_identity_formulas():
    from rodeo.lever import identity as i
    assert i.LEVER_NS == LEVER_NS
    assert i.vm_uuid(STACK_ID, "node1") == str(uuid.uuid5(LEVER_NS, f"{STACK_ID}/node1"))
    assert i.nic_mac(STACK_ID, "node1", "mgmt") == mac("node1", "mgmt")
    br = i.nat_bridge(STACK_ID, "lab")
    assert br == "lv" + hashlib.sha256(f"{STACK_ID}/lab".encode()).hexdigest()[:10]
    assert len(br) <= 15
    a, b = i.new_stack_id(), i.new_stack_id()
    assert a != b and uuid.UUID(a).version == 4


def test_resolve_applies_overrides():
    from rodeo.lever.identity import resolve
    r = resolve(copy.deepcopy(STACK))
    n1, n2 = r["node1"], r["node2"]
    assert n1["domain"] == "demo-node1"
    assert n1["uuid"] == str(uuid.uuid5(LEVER_NS, f"{STACK_ID}/node1"))
    macs = {n["name"]: n["mac"] for n in n1["nics"]}
    assert macs == {"mgmt": mac("node1", "mgmt"), "data": "0e:00:00:00:00:01",
                    "tagged": mac("node1", "tagged")}
    assert n2["domain"] == "custom-node2"
    assert n2["uuid"] == "11111111-2222-4333-8444-555555555555"


def test_same_name_other_id_gives_other_identity():
    from rodeo.lever.identity import resolve
    other = copy.deepcopy(STACK)
    other["id"] = "0f0e0d0c-0b0a-4909-8807-060504030201"
    a, b = resolve(copy.deepcopy(STACK))["node1"], resolve(other)["node1"]
    assert a["uuid"] != b["uuid"]
    assert a["nics"][0]["mac"] != b["nics"][0]["mac"]


def test_collisions():
    from rodeo.lever.identity import collisions
    assert collisions(copy.deepcopy(STACK)) == []
    s = copy.deepcopy(STACK)
    s["vms"][1]["nics"][0]["mac"] = "0e:00:00:00:00:01"
    s["vms"][1]["uuid"] = str(uuid.uuid5(LEVER_NS, f"{STACK_ID}/node1"))
    msgs = " ".join(collisions(s))
    assert "0e:00:00:00:00:01" in msgs
    assert str(uuid.uuid5(LEVER_NS, f"{STACK_ID}/node1")) in msgs


def test_long_names_fail():
    from rodeo.lever.identity import resolve
    s = copy.deepcopy(STACK)
    s["vms"][0]["domain"] = "x" * 65
    with pytest.raises(Exception):
        resolve(s)


@pytest.fixture(scope="module")
def tree():
    from rodeo.lever.render import render
    return render(copy.deepcopy(STACK))


def _parse(b: bytes):
    return ET.fromstring(b.decode())


def test_tree_paths(tree):
    assert set(tree) == {
        "rendered/kvm01/domain-demo-node1.xml",
        "rendered/kvm01/domain-custom-node2.xml",
        "rendered/kvm01/network-demo-lab.xml",
    }


def test_bytes_are_stable(tree):
    from rodeo.lever.render import render
    assert render(copy.deepcopy(STACK)) == tree
    for b in tree.values():
        assert b.startswith(b"<!-- lever schema 1 -->\n")
        assert b.endswith(b"\n") and b"\r" not in b and b"\t" not in b
        assert b"passwd" not in b and b"<emulator" not in b and b"<address" not in b
        assert b"rodeo.dev" not in b


def _mem_mib(el):
    unit = el.get("unit", "KiB")
    factor = {"KiB": 1 / 1024, "MiB": 1, "GiB": 1024}[unit]
    return int(int(el.text) * factor)


def _mark(root):
    m = root.find(f"metadata/{{{NS}}}stack")
    assert m is not None
    return {c.tag.split("}")[1]: c.text for c in m}


def test_domain_node1(tree):
    d = _parse(tree["rendered/kvm01/domain-demo-node1.xml"])
    assert d.tag == "domain" and d.get("type") == "kvm"
    assert d.findtext("name") == "demo-node1"
    assert d.findtext("uuid") == str(uuid.uuid5(LEVER_NS, f"{STACK_ID}/node1"))
    assert _mem_mib(d.find("memory")) == 4096
    assert d.findtext("vcpu").strip() == "2"
    os_ = d.find("os")
    assert os_.get("firmware") == "efi"
    assert os_.find("type").get("machine") == "q35"
    assert os_.find("loader") is None and os_.find("nvram") is None
    assert _mark(d) == {"id": STACK_ID, "name": "demo", "owner": "team-a", "host": "kvm01"}

    nics = d.findall("devices/interface")
    assert len(nics) == 3
    by_mac = {n.find("mac").get("address"): n for n in nics}
    mg = by_mac[mac("node1", "mgmt")]
    assert mg.get("type") == "network" and mg.find("source").get("network") == "demo-lab"
    assert mg.find("model").get("type") == "virtio"
    assert mg.find("boot").get("order") == "1"
    da = by_mac["0e:00:00:00:00:01"]
    assert da.get("type") == "bridge" and da.find("source").get("bridge") == "br0"
    tg = by_mac[mac("node1", "tagged")]
    assert tg.get("type") == "bridge" and tg.find("source").get("bridge") == "brv100"

    disks = d.findall("devices/disk")
    vols = [x for x in disks if x.get("device") == "disk"]
    assert [(x.get("type"), x.find("source").get("pool"), x.find("source").get("volume"))
            for x in vols] == [("volume", "lever", "5b0c1a2f-node1-root.qcow2"),
                               ("volume", "lever", "5b0c1a2f-node1-data.qcow2")]
    cds = [x for x in disks if x.get("device") == "cdrom"]
    srcs = sorted(x.find("source").get("file") for x in cds)
    assert srcs == sorted([f"/var/lib/lever/images/{SHA}.iso",
                           f"/var/lib/lever/seeds/{STACK_ID}/node1.iso"])
    assert all(x.find("readonly") is not None for x in cds)


def test_domain_node2_bios(tree):
    d = _parse(tree["rendered/kvm01/domain-custom-node2.xml"])
    assert d.findtext("uuid") == "11111111-2222-4333-8444-555555555555"
    assert d.find("os").get("firmware") is None
    assert not [x for x in d.findall("devices/disk") if x.get("device") == "cdrom"]


def test_nat_network(tree):
    from rodeo.lever.identity import nat_bridge
    n = _parse(tree["rendered/kvm01/network-demo-lab.xml"])
    assert n.findtext("name") == "demo-lab"
    assert n.find("bridge").get("name") == nat_bridge(STACK_ID, "lab")
    assert n.find("forward").get("mode") == "nat"
    ip = n.find("ip")
    net = ipaddress.ip_network(f"{ip.get('address')}/{ip.get('netmask') or ip.get('prefix')}",
                               strict=False)
    assert str(net) == "192.168.140.0/24" and ip.get("address") == "192.168.140.1"
    hosts = {h.get("mac"): h.get("ip") for h in ip.findall("dhcp/host")}
    assert hosts[mac("node1", "mgmt")] == "192.168.140.10"
    opts = [o.get("value") for o in n.iter(f"{{{DNSMASQ}}}option")]
    assert "tftp-root=/srv/tftp" in opts
    assert any("dhcp-boot=tag:ipxe,http://192.168.140.1:8080/boot.ipxe" == o for o in opts)
    assert any(o.startswith("dhcp-boot=tag:!ipxe,ipxe.efi") for o in opts)
    assert _mark(n)["id"] == STACK_ID


def test_nat_without_pxe_has_no_dnsmasq(tree):
    from rodeo.lever.render import render
    s = copy.deepcopy(STACK)
    s["networks"][0].pop("pxe")
    b = render(s)["rendered/kvm01/network-demo-lab.xml"]
    assert b"dnsmasq" not in b


def test_spec_hash_and_check(tree, tmp_path):
    from rodeo.lever.render import check, spec_hash
    b = tree["rendered/kvm01/domain-demo-node1.xml"]
    assert spec_hash(b) == "sha256:" + hashlib.sha256(b).hexdigest()
    for rel, data in tree.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    assert check(copy.deepcopy(STACK), tmp_path) == []
    (tmp_path / "rendered/kvm01/domain-demo-node1.xml").write_bytes(b + b" ")
    (tmp_path / "rendered/kvm01/domain-stale.xml").write_bytes(b"x")
    (tmp_path / "rendered/kvm01/network-demo-lab.xml").unlink()
    assert sorted(check(copy.deepcopy(STACK), tmp_path)) == sorted([
        "rendered/kvm01/domain-demo-node1.xml",
        "rendered/kvm01/domain-stale.xml",
        "rendered/kvm01/network-demo-lab.xml",
    ])


def test_duplicate_nic_boot_order_refused(tmp_path):
    import yaml
    from rodeo.lever.errors import LeverSchemaError
    from rodeo.lever.schema import load_stack
    s = copy.deepcopy(STACK)
    s["vms"][0]["nics"][1]["boot"] = 1
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(s))
    with pytest.raises(LeverSchemaError):
        load_stack(p)


@pytest.mark.parametrize("bad", ["../x", "a/b", "..", "x y"])
def test_domain_override_cannot_escape_the_tree(bad):
    from rodeo.lever.errors import LeverSchemaError
    from rodeo.lever.schema import validate
    s = copy.deepcopy(STACK)
    s["vms"][1]["domain"] = bad
    with pytest.raises(LeverSchemaError):
        validate("stack", s)
