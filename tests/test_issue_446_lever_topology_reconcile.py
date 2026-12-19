"""#446: on a lever lab, `rodeo deploy` follows lever's plan (the one `rodeo plan --diff`
shows). A VM added to or removed from the definition re-runs vms and every later phase,
so the node joins its cluster. A changed VM re-runs vms only, and the hint says the
change takes effect at the VM's next reboot, never `rodeo clean`."""
from __future__ import annotations

import pytest

from rodeo import state
from rodeo.drift import DriftReport
from rodeo.engine.runner import DeployRunner, LogLine
from tests.test_runner import _stub_inventory_for_fake_runner_tests  # noqa: F401 - autouse


def _rows(*states):
    ops = {"create": "+", "update": "~", "delete": "-", "ok": " ", "drift": "~"}
    return [{"op": ops[s], "kind": "domain", "name": f"vm{i}", "state": s, "diff": []}
            for i, s in enumerate(states)]


@pytest.fixture
def lever_lab(fake_profile, fake_cfg, monkeypatch):
    fake_cfg["provisioner"] = "lever"
    fake_profile.phases = ["alpha", "vms", "gamma"]
    for p in fake_profile.phases:
        # The runner keys a lever lab's vms phase "lever".
        state.mark_phase_done(p, "test-plan", "lever" if p == "vms" else None)
    # The memory-only check sees nothing: only lever's plan knows about the change.
    monkeypatch.setattr("rodeo.drift.collect_drift",
                        lambda cfg, actual=None: DriftReport(reachable=True))
    return fake_profile, fake_cfg


def _deploy(cfg, tmp_path, monkeypatch, rows):
    monkeypatch.setattr("rodeo.commands.plan_cmd.diff_rows", lambda cfg, profile: (rows, None))
    return [e.line for e in DeployRunner(cfg, tmp_path).run() if isinstance(e, LogLine)]


@pytest.mark.parametrize("change", ["create", "delete"])
def test_added_or_removed_vm_reruns_vms_onwards(lever_lab, tmp_path, monkeypatch, change):
    profile, cfg = lever_lab
    _deploy(cfg, tmp_path, monkeypatch, _rows("ok", change))
    assert profile.ran == ["vms", "gamma"]


def test_changed_vm_reruns_vms_only_with_reboot_hint(lever_lab, tmp_path, monkeypatch):
    profile, cfg = lever_lab
    lines = _deploy(cfg, tmp_path, monkeypatch, _rows("ok", "update"))
    assert profile.ran == ["vms"]
    text = "\n".join(lines)
    assert "reboot" in text and "rodeo clean" not in text


def test_nothing_to_change_skips_everything(lever_lab, tmp_path, monkeypatch):
    profile, cfg = lever_lab
    _deploy(cfg, tmp_path, monkeypatch, _rows("ok", "ok"))
    assert profile.ran == []


def test_ansible_lab_keeps_the_memory_check(fake_profile, fake_cfg, tmp_path, monkeypatch):
    fake_profile.phases = ["alpha", "vms", "gamma"]
    for p in fake_profile.phases:
        state.mark_phase_done(p, "test-plan")
    monkeypatch.setattr("rodeo.drift.collect_drift",
                        lambda cfg, actual=None: DriftReport(reachable=True))
    called = []
    monkeypatch.setattr("rodeo.commands.plan_cmd.diff_rows",
                        lambda cfg, profile: called.append(1) or (_rows("create"), None))
    list(DeployRunner(fake_cfg, tmp_path).run())
    assert fake_profile.ran == [] and called == []
