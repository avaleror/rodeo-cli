"""Extra cases for the host interface overlap check in lever plan."""
from __future__ import annotations

import subprocess

from rodeo.lever import backend as backend_mod
from rodeo.lever.plan import plan

from tests.test_lever_host_overlap import HostWithIfaces, row
from tests.test_lever_net_overlap import STACK, net_xml


def test_a_libvirt_clash_wins_and_host_lines_stay_out():
    host = HostWithIfaces([("docker0", "192.168.122.1/24")],
                          default=(net_xml("default", "192.168.122.1", prefix="24"), True))
    r = row(host)
    assert r["holder"] == "unmarked"
    assert not any("docker0" in line for line in r["diff"])


def test_one_line_per_clashing_interface():
    r = row(HostWithIfaces([("docker0", "192.168.122.5/24"), ("br-x", "192.168.0.1/16"),
                            ("eth0", "10.1.1.1/24")]))
    assert r["diff"] == ["cidr 192.168.122.0/24 overlaps host interface docker0 (192.168.122.5/24)",
                         "cidr 192.168.122.0/24 overlaps host interface br-x (192.168.0.1/16)"]


def test_bridge_of_an_inactive_libvirt_network_is_not_a_host_interface():
    xml = net_xml("default", "192.168.122.1", prefix="24").replace(
        "<forward mode='nat'/>", "<forward mode='nat'/><bridge name='virbr0'/>")
    assert row(HostWithIfaces([("virbr0", "192.168.122.1/24")], default=(xml, False)))["state"] == "create"


def test_host_addresses_read_once_per_plan():
    calls = []

    class Counting(HostWithIfaces):
        def host_addresses(self):
            calls.append(1)
            return []

    stack = dict(STACK, networks=STACK["networks"] + [
        {"name": "lab2", "kind": "nat", "cidr": "192.168.200.0/24"}])
    plan(stack, Counting([]))
    assert len(calls) == 1


def _ip(monkeypatch, code, stdout):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a[0], code, stdout=stdout, stderr=""))
    return backend_mod.LibvirtBackend("qemu:///system").host_addresses()


def test_ip_failure_or_bad_json_reads_nothing(monkeypatch):
    assert _ip(monkeypatch, 1, "[]") == []
    assert _ip(monkeypatch, 0, "not json") == []
    assert _ip(monkeypatch, 0, '[{"addr_info": [{"family": "inet"}]}]') == []


def test_remote_uri_never_runs_ip(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("ran ip for a remote host")
    monkeypatch.setattr(subprocess, "run", boom)
    for uri in ("qemu+ssh://root@kvm01/system", "qemu+tcp://kvm01/system"):
        assert backend_mod.LibvirtBackend(uri).host_addresses() == []


def test_bridge_mode_network_on_br0_is_still_a_host_interface():
    xml = "<network><name>lan</name><forward mode='bridge'/><bridge name='br0'/></network>"
    r = row(HostWithIfaces([("br0", "192.168.122.5/24")], lan=(xml, True)))
    assert (r["state"], r["holder"]) == ("conflict", "host")
    assert r["diff"] == ["cidr 192.168.122.0/24 overlaps host interface br0 (192.168.122.5/24)"]
