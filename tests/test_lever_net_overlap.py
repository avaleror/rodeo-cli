"""Acceptance test for slow task lever-net-overlap (network roadmap step 2).

libvirt cannot run two active networks on overlapping ranges. plan reports that as a
`conflict` on the stack's NAT network row before apply touches anything, naming the
other network. An inactive network on the same range is no conflict: the lab layer
stops libvirt's `default` and leaves it defined.
"""
from __future__ import annotations

import pytest

from rodeo.lever.apply import apply
from rodeo.lever.errors import LeverError
from rodeo.lever.marks import NS
from rodeo.lever.plan import plan
from rodeo.lever.render import network_name

SID = "1c3e5a7b-9d0f-4a2c-8e4b-6d8f0a1c3e5b"
OTHER = "2d4f6b8c-0e1a-4b3d-9f5c-7e9a1b2d4f6c"
STACK = {
    "v": "0.3", "id": SID, "name": "ov", "owner": "ci", "host": "kvm01",
    "networks": [{"name": "lab", "kind": "nat", "cidr": "192.168.122.0/24"}],
    "vms": [],
}
OURS = network_name(STACK, "lab")


def net_xml(name: str, ip: str, *, netmask: str | None = None, prefix: str | None = None,
            stack_id: str | None = None) -> str:
    mask = f"netmask='{netmask}'" if netmask else f"prefix='{prefix}'"
    mark = ""
    if stack_id:
        mark = (f"<metadata><lever:stack xmlns:lever='{NS}'><lever:id>{stack_id}</lever:id>"
                "<lever:name>x</lever:name><lever:owner>ci</lever:owner><lever:host>kvm01</lever:host>"
                "</lever:stack></metadata>")
    return (f"<network><name>{name}</name>{mark}<forward mode='nat'/>"
            f"<ip address='{ip}' {mask}/></network>")


class Host:
    """Read-only backend: networks are (xml, active)."""

    def __init__(self, **networks):
        self.networks = networks

    def domain_names(self):
        return []

    def domain_xml(self, name, inactive):
        return ""

    def network_names(self):
        return sorted(self.networks)

    def network_xml(self, name, inactive):
        return self.networks[name][0] if name in self.networks else ""

    def network_active(self, name):
        return self.networks[name][1]


def row(host):
    (r,) = [r for r in plan(STACK, host)["rows"] if r["name"] == OURS]
    return r


def test_active_default_on_the_same_range_is_a_conflict():
    r = row(Host(default=(net_xml("default", "192.168.122.1", netmask="255.255.255.0"), True)))
    assert r["state"] == "conflict"
    assert r["holder"] == "unmarked"
    assert any("default" in line and "192.168.122.0/24" in line for line in r["diff"])


def test_inactive_default_is_no_conflict():
    r = row(Host(default=(net_xml("default", "192.168.122.1", netmask="255.255.255.0"), False)))
    assert r["state"] == "create"


@pytest.mark.parametrize("ip, prefix, clash", [
    ("192.168.122.129", "25", True),    # inside ours
    ("192.168.0.1", "16", True),        # contains ours
    ("192.168.123.1", "24", False),     # next door
    ("10.0.0.1", "8", False),
])
def test_overlap_rule(ip, prefix, clash):
    r = row(Host(other=(net_xml("other", ip, prefix=prefix), True)))
    assert (r["state"] == "conflict") is clash


def test_another_stack_on_the_range_is_named_by_its_id():
    r = row(Host(**{"lv-x-lab": (net_xml("lv-x-lab", "192.168.122.1", prefix="24", stack_id=OTHER), True)}))
    assert r["state"] == "conflict" and r["holder"] == OTHER


def test_our_own_network_never_conflicts_with_itself():
    ours = net_xml(OURS, "192.168.122.1", netmask="255.255.255.0", stack_id=SID)
    r = row(Host(**{OURS: (ours, True)}))
    assert r["state"] != "conflict"


def test_networks_without_ipv4_are_ignored():
    xml = "<network><name>v6</name><ip family='ipv6' address='fd00::1' prefix='64'/></network>"
    bridge = "<network><name>host-br</name><forward mode='bridge'/><bridge name='br0'/></network>"
    r = row(Host(v6=(xml, True), **{"host-br": (bridge, True)}))
    assert r["state"] == "create"


def test_apply_stops_before_any_change_and_says_why():
    class NoWrites:
        def __getattr__(self, name):
            raise AssertionError(f"apply wrote ({name}) despite a conflict")

    host = Host(default=(net_xml("default", "192.168.122.1", netmask="255.255.255.0"), True))
    with pytest.raises(LeverError, match="default"):
        apply(STACK, host, NoWrites())


def test_libvirt_backend_has_network_active():
    from rodeo.lever.backend import Backend, LibvirtBackend

    assert hasattr(Backend, "network_active")
    assert callable(getattr(LibvirtBackend, "network_active"))
