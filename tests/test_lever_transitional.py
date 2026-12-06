"""No dishonest Ansible define path in phase 1."""
from __future__ import annotations

from rodeo.lever import libvirt_direct


def test_no_transitional_ansible_define_helpers():
    assert not hasattr(libvirt_direct, "TRANSITIONAL_VMS_TASKS")
    assert not hasattr(libvirt_direct.LibvirtDirectBackend, "apply_define")
    assert not hasattr(libvirt_direct.LibvirtDirectBackend, "transitional_ansible_plan")
