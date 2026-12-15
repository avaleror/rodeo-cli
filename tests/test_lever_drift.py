"""Acceptance test for slow task lever-drift.

On a lever lab the lab network is lever's (`<stack>-lab`), and libvirt's `default`
network is stopped or absent. The --reconcile drift check must not read the lab's
DHCP hosts from `default`, or every `rodeo up` resets from `vms` onwards and redoes
Rancher and the downstream clusters. Memory and vCPU drift still count on lever.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from rodeo.config import load_config
from rodeo.drift import collect_drift
from rodeo.engine.libvirt import VMInfo

EXAMPLES = Path(__file__).resolve().parent.parent / "rodeo/data/examples"
# libvirt's stock default network: no DHCP hosts for the lab's nodes.
STOCK_DEFAULT = ("<network><name>default</name><forward mode='nat'/>"
                 "<ip address='192.168.122.1' netmask='255.255.255.0'><dhcp>"
                 "<range start='192.168.122.2' end='192.168.122.254'/></dhcp></ip></network>")


def cfg(prov: str | None) -> dict:
    c = load_config("rodeo-plan.yaml", config_dir=str(EXAMPLES / "rancher-test"))
    c.pop("provisioner", None)  # None: a plan without the key, which means ansible
    if prov:
        c["provisioner"] = prov
    return c


def actual(c: dict, net_xml, mem_delta: int = 0) -> dict:
    vms = {}
    for name, res in (("rancher", "rancher"), ("k3s", "k3s-node"), ("rke2", "rke2-node")):
        r = c["resources"][res]
        vms[name] = VMInfo(name=name, state="running", memory_mib=r["memory_mib"] + mem_delta,
                           vcpus=r["vcpu"])
    return {"vms": vms, "net_active": False, "net_xml": net_xml}


@pytest.mark.parametrize("net_xml", [STOCK_DEFAULT, None])
def test_lever_lab_has_no_dhcp_drift_from_default(net_xml):
    c = cfg("lever")
    report = collect_drift(c, actual=actual(c, net_xml))
    assert [ch for ch in report.vm_changes if ch.kind == "dhcp"] == []
    assert "vms" not in report.phases_affected


def test_ansible_lab_still_sees_dhcp_drift():
    for prov in (None, "ansible"):
        c = cfg(prov)
        report = collect_drift(c, actual=actual(c, STOCK_DEFAULT))
        assert {ch.kind for ch in report.vm_changes} == {"dhcp"}
        assert "vms" in report.phases_affected


def test_lever_lab_still_sees_memory_drift():
    c = cfg("lever")
    report = collect_drift(c, actual=actual(c, STOCK_DEFAULT, mem_delta=512))
    assert {ch.kind for ch in report.vm_changes} == {"memory"}
    assert "vms" in report.phases_affected
