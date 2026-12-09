"""Acceptance test for G9: evaluate the role tasks per deployment target. Do not edit the copy."""
from __future__ import annotations

from pathlib import Path

import jinja2
import pytest
import yaml

ROLES = Path(__file__).resolve().parents[1] / "rodeo/data/ansible/roles"
ENV = jinja2.Environment(undefined=jinja2.ChainableUndefined)
ENV.filters["bool"] = lambda v: v if isinstance(v, bool) else str(v).strip().lower() in ("true", "yes", "1")
BASE = {"network_mode": "nat", "_net_needs_redefine": True, "_pxe_net_needs_redefine": True,
        "running_domains": {"rc": 0, "stdout": ""},
        "_pxe_running_domains": {"rc": 0, "stdout": ""}}


def _true(expr, target):
    if isinstance(expr, bool):
        return expr
    exprs = expr if isinstance(expr, list) else [expr]
    ctx = dict(BASE)
    if target is not None:
        ctx["deployment_target"] = target
    return all(ENV.from_string("{% if " + str(e) + " %}1{% endif %}").render(ctx) == "1"
               for e in exprs)


def _walk(tasks, target, active=True):
    for t in tasks or []:
        on = active and ("when" not in t or _true(t["when"], target))
        if "block" in t:
            yield from _walk(t["block"], target, on)
        else:
            yield t, on


def _value(v, target):
    if isinstance(v, bool):
        return v
    ctx = dict(BASE)
    if target is not None:
        ctx["deployment_target"] = target
    return ENV.from_string(str(v)).render(ctx).strip().lower() in ("true", "yes", "1")


TARGETS = ["instruqt", "baremetal", "aws", "gcp", None]


def _net_autostart(path, target):
    data = yaml.safe_load((ROLES / path).read_text())
    vals = [_value(t["community.libvirt.virt_net"]["autostart"], target)
            for t, on in _walk(data, target)
            if on and "autostart" in (t.get("community.libvirt.virt_net") or {})]
    assert vals, f"no active virt_net autostart task in {path} for {target}"
    return vals


@pytest.mark.parametrize("path", ["vms/tasks/network_setup.yml", "pxe_server/tasks/network.yml"])
@pytest.mark.parametrize("target", TARGETS)
def test_network_autostart(path, target):
    vals = _net_autostart(path, target)
    if target == "instruqt":
        assert vals == [False] * len(vals)
    else:
        assert all(vals)


def _guests_disabled(target):
    data = yaml.safe_load((ROLES / "kvm_host/tasks/libvirt.yml").read_text())
    for t, on in _walk(data, target):
        unit = t.get("ansible.builtin.systemd") or t.get("systemd") or {}
        if on and unit.get("name") == "libvirt-guests" and unit.get("enabled") is False:
            return True
    return False


@pytest.mark.parametrize("target", TARGETS)
def test_libvirt_guests(target):
    assert _guests_disabled(target) is (target == "instruqt")


@pytest.mark.parametrize("target", TARGETS)
def test_firewalld_mask_everywhere(target):
    data = yaml.safe_load((ROLES / "kvm_host/tasks/firewall.yml").read_text())
    masked = [t for t, on in _walk(data, target)
              if on and (t.get("ansible.builtin.systemd") or {}).get("name") == "firewalld"
              and (t.get("ansible.builtin.systemd") or {}).get("masked") is True]
    assert masked
