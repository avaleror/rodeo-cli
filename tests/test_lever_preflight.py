"""Acceptance test for slow task lever-preflight.

`provisioner: lever` needs jsonschema on the host. Preflight must say so before
any phase runs, instead of `lever apply` failing after the Ansible payload.
"""
from __future__ import annotations

import inspect

from rodeo import preflight


def names(checks):
    return [c[0] for c in checks]


def test_lever_lab_checks_jsonschema(monkeypatch):
    monkeypatch.setattr(preflight, "_module_present", lambda m: m != "jsonschema")
    checks = preflight.lever_checks({"provisioner": "lever"})
    (check,) = [c for c in checks if c[0] == "python: jsonschema"]
    _, ok, detail, soft = check
    assert ok is False and soft is False
    assert "rodeo-cli[lever]" in detail


def test_lever_check_passes_when_present(monkeypatch):
    monkeypatch.setattr(preflight, "_module_present", lambda m: True)
    assert all(c[1] for c in preflight.lever_checks({"provisioner": "lever"}))


def test_ansible_lab_has_no_lever_checks():
    assert preflight.lever_checks({}) == []
    assert preflight.lever_checks({"provisioner": "ansible"}) == []


def test_run_preflight_uses_lever_checks():
    assert "lever_checks(cfg)" in inspect.getsource(preflight.run_preflight)
