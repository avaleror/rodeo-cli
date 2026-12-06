"""Transitional Ansible path is described, not hardened as destination."""
from __future__ import annotations

from pathlib import Path

from rodeo.lever.libvirt_direct import TRANSITIONAL_VMS_TASKS, LibvirtDirectBackend
from rodeo.lever.stack import load_stack_file

FIXTURES = Path(__file__).parent / "fixtures" / "lever"


def test_transitional_plan_skips_nat_and_dns():
    stack = load_stack_file(FIXTURES / "minimal-bridge.stack.yaml")
    be = LibvirtDirectBackend(run_ansible=False)
    plan = be.transitional_ansible_plan(stack)
    assert plan["vms_task_files"] == list(TRANSITIONAL_VMS_TASKS)
    assert "network_setup.yml" in plan["skipped"]
    assert "dns.yml" in plan["skipped"]
    assert "vms/main.yml" in plan["skipped"]
    assert "P6-P8" in plan["note"]
