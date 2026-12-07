"""Golden files and edge cases for rodeo.lever.identity and rodeo.lever.render.

Regenerate a golden tree only on purpose: render(load_stack(stack.yaml)) and write
each path under the stack's fixture dir.
"""
from __future__ import annotations

import copy
from pathlib import Path

import pytest

from rodeo.lever.errors import LeverError
from rodeo.lever.identity import collisions, resolve
from rodeo.lever.render import check, render
from rodeo.lever.schema import load_stack

GOLDEN = Path(__file__).parent / "fixtures" / "lever" / "render"


@pytest.mark.parametrize("name", ["demo", "harvester"])
def test_golden_bytes(name):
    stack = load_stack(GOLDEN / name / "stack.yaml")
    assert check(stack, GOLDEN / name) == []


def test_demo_golden_is_the_acceptance_stack():
    from tests.test_lever_render import STACK

    assert load_stack(GOLDEN / "demo" / "stack.yaml") == STACK


def _harvester():
    return load_stack(GOLDEN / "harvester" / "stack.yaml")


def test_harvester_shape():
    tree = render(_harvester())
    dom = tree["rendered/kvm02/domain-virt-harvester1.xml"].decode()
    assert dom.count("<interface ") == 5 and dom.count("device='disk'") == 3
    assert "brv201" in dom and "brv202" in dom and "source bridge='br1'" in dom
    assert sorted(tree) == [
        "rendered/kvm02/domain-virt-harvester1.xml",
        "rendered/kvm02/network-virt-mgmt.xml",
        "rendered/kvm02/network-virt-storage.xml",
    ]
    net = tree["rendered/kvm02/network-virt-mgmt.xml"].decode()
    assert "dhcp-boot=ipxe.efi" in net and "tag:" not in net
    assert "dnsmasq" not in tree["rendered/kvm02/network-virt-storage.xml"].decode()


def test_domain_name_collision():
    s = _harvester()
    s["vms"].append(copy.deepcopy(s["vms"][0]) | {"name": "harvester2",
                                                  "domain": "virt-harvester1"})
    assert any("domain virt-harvester1" in m for m in collisions(s))


def test_long_network_name_fails():
    s = _harvester()
    s["name"] = "x" * 32
    s["networks"][0]["name"] = "y" * 40
    s["vms"][0]["nics"][0]["network"] = "y" * 40
    with pytest.raises(LeverError):
        render(s)


def test_ip_outside_cidr_fails():
    s = _harvester()
    s["vms"][0]["nics"][0]["ip"] = "10.99.0.5"
    with pytest.raises(LeverError, match="not usable"):
        render(s)


def test_resolve_keeps_stack_order():
    r = resolve(_harvester())["harvester1"]
    assert [n["name"] for n in r["nics"]] == [
        "mgmt", "storage", "migration", "service1", "service2"]


def test_check_without_rendered_dir(tmp_path):
    assert len(check(_harvester(), tmp_path)) == 3


@pytest.mark.parametrize("name", ["demo", "harvester"])
def test_nic_boot_implies_disk_or_cdrom_boot(name):
    # libvirt boots only from devices with a boot order: a NIC-only order would never
    # fall back to the disk or the ISO.
    import xml.etree.ElementTree as ET

    tree = render(load_stack(GOLDEN / name / "stack.yaml"))
    doms = [ET.fromstring(b) for p, b in tree.items() if "/domain-" in p]
    assert doms
    for d in doms:
        if d.find("devices/interface/boot") is None:
            continue
        orders = [b.get("order") for b in d.findall("devices/*/boot")]
        assert len(orders) == len(set(orders)), orders
        assert any(disk.find("boot") is not None for disk in d.findall("devices/disk")), (
            d.findtext("name"))


def test_harvester_boot_order_disk_cdrom_nic():
    dom = render(_harvester())["rendered/kvm02/domain-virt-harvester1.xml"].decode()
    disk, cdrom, nic = (dom.index(f"<boot order='{n}'/>") for n in (1, 2, 3))
    assert disk < dom.index("device='cdrom'") < cdrom < dom.index("<interface ") < nic
