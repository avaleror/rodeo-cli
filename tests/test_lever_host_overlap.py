"""Network roadmap step 2, second half: plan also reports a NAT range that overlaps an
address on a host interface outside libvirt (a Docker bridge, the LAN) as a conflict."""
from __future__ import annotations

import json
import subprocess

from rodeo.lever import backend as backend_mod
from rodeo.lever.plan import plan
from rodeo.lever.render import nat_bridge

from tests.test_lever_net_overlap import OURS, SID, STACK, Host, net_xml


class HostWithIfaces(Host):
    def __init__(self, ifaces, **networks):
        super().__init__(**networks)
        self.ifaces = ifaces

    def host_addresses(self):
        return self.ifaces


def row(host):
    (r,) = [r for r in plan(STACK, host)["rows"] if r["name"] == OURS]
    return r


def test_a_docker_bridge_on_the_range_is_a_conflict():
    r = row(HostWithIfaces([("docker0", "192.168.122.1/24"), ("eth0", "10.0.0.5/24")]))
    assert r["state"] == "conflict"
    assert r["holder"] == "host"
    assert any("docker0" in line and "192.168.122.1/24" in line for line in r["diff"])


def test_the_lan_on_another_range_is_fine():
    assert row(HostWithIfaces([("eth0", "192.168.1.10/24")]))["state"] == "create"


def test_bridges_of_libvirt_networks_are_not_host_interfaces():
    ours = nat_bridge(SID, "lab")
    xml = net_xml("default", "192.168.122.1", netmask="255.255.255.0").replace(
        "<forward mode='nat'/>", "<forward mode='nat'/><bridge name='virbr0'/>")
    host = HostWithIfaces([(ours, "192.168.122.1/24"), ("virbr0", "192.168.122.1/24")],
                          default=(xml, False))
    assert row(host)["state"] == "create"


def test_a_backend_without_the_read_changes_nothing():
    assert row(Host())["state"] == "create"


def test_libvirt_backend_reads_ip_json(monkeypatch):
    out = [{"ifname": "lo", "addr_info": [{"family": "inet", "local": "127.0.0.1", "prefixlen": 8}]},
           {"ifname": "docker0", "addr_info": [{"family": "inet", "local": "172.17.0.1", "prefixlen": 16},
                                               {"family": "inet6", "local": "fe80::1", "prefixlen": 64}]}]
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a[0], 0, stdout=json.dumps(out), stderr=""))
    got = backend_mod.LibvirtBackend("qemu:///system").host_addresses()
    assert ("docker0", "172.17.0.1/16") in got
    assert all(not a.startswith("fe80") for _, a in got)


def test_libvirt_backend_without_ip_reads_nothing(monkeypatch):
    def boom(*a, **k):
        raise FileNotFoundError("ip")
    monkeypatch.setattr(subprocess, "run", boom)
    assert backend_mod.LibvirtBackend("qemu:///system").host_addresses() == []
