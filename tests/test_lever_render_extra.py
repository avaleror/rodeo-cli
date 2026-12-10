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


# ---- contract v0.3 ----------------------------------------------------------

V3_STACK = {
    "v": "0.3", "id": "2b4c6d8e-1f30-4a52-8b74-c9d0e1f2a3b4", "name": "v3",
    "owner": "ci", "host": "kvm01",
    "networks": [{"name": "lab", "kind": "nat", "cidr": "192.168.161.0/24"}],
    "vms": [
        {"name": "a", "memory_mib": 1024, "vcpus": 1, "description": "rodeo:plan=x & <y>",
         "disks": [{"name": "root", "size_gib": 10}, {"name": "data", "size_gib": 5,
                                                      "cache": "writeback", "io": "threads"}],
         "nics": [{"name": "mgmt", "network": "lab"}]},
        {"name": "b", "memory_mib": 1024, "vcpus": 1, "clock": "plain", "iothread": False,
         "disks": [{"name": "root", "size_gib": 10}],
         "nics": [{"name": "mgmt", "network": "lab"}]},
    ],
}


def _v3_domains():
    import xml.etree.ElementTree as ET

    from rodeo.lever.render import render

    out = render(V3_STACK)
    return {ET.fromstring(b.split(b"\n", 1)[1]).findtext("name"): ET.fromstring(b.split(b"\n", 1)[1])
            for p, b in out.items() if "/domain-" in p}


def test_v3_defaults_are_tuned():
    a = _v3_domains()["v3-a"]
    assert a.findtext("description") == "rodeo:plan=x & <y>"
    assert a.findtext("iothreads") == "1"
    assert {t.get("name"): dict(t.attrib) for t in a.find("clock")} == {
        "rtc": {"name": "rtc", "tickpolicy": "catchup"},
        "pit": {"name": "pit", "tickpolicy": "delay"},
        "hpet": {"name": "hpet", "present": "no"},
    }
    drivers = [d.find("driver").attrib for d in a.find("devices").findall("disk")]
    assert drivers[0] == {"name": "qemu", "type": "qcow2", "cache": "none", "io": "native", "iothread": "1"}
    assert drivers[1] == {"name": "qemu", "type": "qcow2", "cache": "writeback", "io": "threads",
                          "iothread": "1"}


def test_v3_plain_clock_and_no_iothread():
    b = _v3_domains()["v3-b"]
    assert b.find("description") is None
    assert b.find("iothreads") is None
    assert list(b.find("clock")) == [] and b.find("clock").get("offset") == "utc"
    assert "iothread" not in b.find("devices").find("disk").find("driver").attrib


def test_v3_fields_on_a_v2_stack_are_refused():
    from rodeo.lever.errors import LeverSchemaError
    from rodeo.lever.schema import check_stack

    check_stack(copy.deepcopy(V3_STACK))
    old = copy.deepcopy(V3_STACK)
    old["v"] = "0.2"
    with pytest.raises(LeverSchemaError, match="vm a: cache, description, io need v 0.3"):
        check_stack(old)


def test_v3_bad_values_are_refused():
    from rodeo.lever.errors import LeverSchemaError
    from rodeo.lever.schema import check_stack

    for path, value in ((("vms", 0, "clock"), "fast"), (("vms", 0, "disks", 0, "io"), "aio"),
                        (("vms", 0, "description"), "")):
        bad = copy.deepcopy(V3_STACK)
        target = bad
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        with pytest.raises(LeverSchemaError):
            check_stack(bad)


def test_v3_plan_after_apply_is_ok():
    from rodeo.lever.apply import Paths, apply
    from rodeo.lever.plan import plan
    from tests.test_lever_apply import FakeHost

    host = FakeHost()
    paths = Paths(images=Path("/nonexistent/images"), seeds=Path("/nonexistent/seeds"), pool="/p")
    apply(V3_STACK, host, host, paths=paths, wait_s=0)
    rows = plan(V3_STACK, host)["rows"]
    assert {r["state"] for r in rows} == {"ok"}, rows


def _v3_with_dns():
    stack = copy.deepcopy(V3_STACK)
    stack["vms"][0]["nics"][0]["ip"] = "192.168.161.9"
    stack["networks"][0].update(domain="rodeo.lab", dns_hosts=[
        {"ip": "192.168.161.10", "hostname": "virtualization.rodeo.lab"},
        {"ip": "192.168.161.9", "hostname": "rancher.rodeo.lab"},
        {"ip": "192.168.161.9", "hostname": "a.rodeo.lab"},
    ])
    return stack


def test_v3_nat_dns():
    import xml.etree.ElementTree as ET

    from rodeo.lever.render import render

    out = render(_v3_with_dns())
    xml = next(b for p, b in out.items() if "/network-" in p)
    root = ET.fromstring(xml.split(b"\n", 1)[1])
    assert root.find("domain").attrib == {"name": "rodeo.lab", "localOnly": "yes"}
    hosts = {h.get("ip"): [n.text for n in h.findall("hostname")] for h in root.find("dns")}
    assert hosts == {"192.168.161.9": ["a.rodeo.lab", "rancher.rodeo.lab"],
                     "192.168.161.10": ["virtualization.rodeo.lab"]}
    children = [c.tag for c in root]
    assert children.index("bridge") < children.index("domain") < children.index("dns") < children.index("ip")


def test_v3_dns_rules():
    from rodeo.lever.errors import LeverSchemaError
    from rodeo.lever.render import render
    from rodeo.lever.schema import check_stack

    check_stack(_v3_with_dns())
    no_domain = _v3_with_dns()
    del no_domain["networks"][0]["domain"]
    with pytest.raises(LeverSchemaError, match="dns_hosts needs domain"):
        check_stack(no_domain)
    old = _v3_with_dns()
    old["v"] = "0.2"
    for vm in old["vms"]:
        for k in ("iothread", "clock", "description"):
            vm.pop(k, None)
        for d in vm["disks"]:
            d.pop("cache", None), d.pop("io", None)
    with pytest.raises(LeverSchemaError, match="network lab: dns_hosts, domain need v 0.3"):
        check_stack(old)
    bad = _v3_with_dns()
    bad["networks"][0]["domain"] = "Rodeo_Lab"
    with pytest.raises(LeverSchemaError):
        check_stack(bad)
    plain = copy.deepcopy(V3_STACK)
    xml = next(b for p, b in render(plain).items() if "/network-" in p)
    assert b"<dns>" not in xml and b"<domain" not in xml


def test_v3_dns_plan_after_apply_is_ok():
    from rodeo.lever.apply import Paths, apply
    from rodeo.lever.plan import plan
    from tests.test_lever_apply import FakeHost

    host = FakeHost()
    paths = Paths(images=Path("/nonexistent/images"), seeds=Path("/nonexistent/seeds"), pool="/p")
    stack = _v3_with_dns()
    apply(stack, host, host, paths=paths, wait_s=0)
    assert {r["state"] for r in plan(stack, host)["rows"]} == {"ok"}


def test_v3_io_follows_the_cache():
    import xml.etree.ElementTree as ET

    from rodeo.lever.errors import LeverSchemaError
    from rodeo.lever.render import render
    from rodeo.lever.schema import check_stack

    stack = copy.deepcopy(V3_STACK)
    disks = stack["vms"][0]["disks"]
    disks[0]["cache"] = "writeback"
    del disks[1]["io"]
    disks[1]["cache"] = "directsync"
    check_stack(stack)
    dom = next(b for p, b in render(stack).items() if p.endswith("domain-v3-a.xml"))
    drivers = [d.find("driver") for d in ET.fromstring(dom.split(b"\n", 1)[1]).find("devices").findall("disk")]
    assert [(d.get("cache"), d.get("io")) for d in drivers] == [("writeback", "threads"),
                                                              ("directsync", "native")]
    disks[0]["io"] = "native"
    with pytest.raises(LeverSchemaError, match="disk root: io native needs cache none or directsync"):
        check_stack(stack)


def test_v3_dns_name_on_two_ips_is_refused():
    from rodeo.lever.errors import LeverSchemaError
    from rodeo.lever.schema import check_stack

    stack = _v3_with_dns()
    stack["networks"][0]["dns_hosts"].append({"ip": "192.168.161.30", "hostname": "a.rodeo.lab"})
    with pytest.raises(LeverSchemaError, match="a.rodeo.lab points at 192.168.161.30, 192.168.161.9"):
        check_stack(stack)
