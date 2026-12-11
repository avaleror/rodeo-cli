"""Acceptance test for slow task lever-default-autostart.

community.libvirt.virt_net returns right after handling `state`, so a task that
sets `state: inactive` and `autostart: false` together never turns autostart off.
Found on bare metal: after a lever deploy `default` was inactive with autostart on,
so a reboot starts it on the same range as lever's lab network.
"""
from __future__ import annotations

from tests.test_lever_vms_payload import ROLE, runs

import yaml


def tasks():
    return yaml.safe_load((ROLE / "images.yml").read_text())


def virt_net(t):
    return t.get("community.libvirt.virt_net") or {}


def test_no_virt_net_task_mixes_state_and_autostart():
    for t in tasks():
        v = virt_net(t)
        assert not ("state" in v and "autostart" in v), t["name"]


def test_autostart_off_is_its_own_task_after_the_stop():
    ts = tasks()
    stop = next(t for t in ts if virt_net(t).get("state") == "inactive")
    off = [t for t in ts if virt_net(t).get("autostart") is False]
    assert len(off) == 1
    (off,) = off
    assert "state" not in virt_net(off) and "command" not in virt_net(off)
    assert virt_net(off).get("name") == "{{ libvirt_network_name }}"
    assert ts.index(off) > ts.index(stop)
    base = {"lever_provisioned": True, "libvirt_network_name": "default",
            "default_net_domains": {"stdout": ""}}
    assert runs(off, **base, libvirt_nets={"list_nets": ["default"]})
    assert not runs(off, **base, libvirt_nets={"list_nets": ["other"]})
    assert not runs(off, lever_provisioned=False, libvirt_network_name="default",
                    libvirt_nets={"list_nets": ["default"]})
    assert str(off.get("failed_when", "")).lower() not in ("false", "no")
