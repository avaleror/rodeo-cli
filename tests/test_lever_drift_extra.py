"""Lever drift cases the acceptance test does not pin: create and vCPU rows stay."""
from __future__ import annotations

from rodeo.drift import collect_drift
from tests.test_lever_drift import STOCK_DEFAULT, actual, cfg


def test_lever_lab_still_sees_missing_vm():
    c = cfg("lever")
    a = actual(c, STOCK_DEFAULT)
    del a["vms"]["k3s"]
    report = collect_drift(c, actual=a)
    assert {(ch.name, ch.kind) for ch in report.vm_changes} == {("k3s", "create")}


def test_lever_lab_still_sees_vcpu_drift():
    c = cfg("lever")
    a = actual(c, STOCK_DEFAULT)
    a["vms"]["rke2"].vcpus += 1
    report = collect_drift(c, actual=a)
    assert {(ch.name, ch.kind) for ch in report.vm_changes} == {("rke2", "vcpu")}
    assert "vms" in report.phases_affected
