"""Per-plan state persistence.

Note: global PHASES removed; callers must supply profile.phases to reset_from (strict).
"""
from __future__ import annotations

import stat

from rodeo import state


def test_mark_done_and_query():
    state.mark_phase_done("kvm_host", "plan-a")
    assert state.is_phase_done("kvm_host", "plan-a")
    assert not state.is_phase_done("vms", "plan-a")


def test_plans_are_isolated():
    state.mark_phase_done("kvm_host", "plan-a")
    assert not state.is_phase_done("kvm_host", "plan-b")


def test_mark_failed_records_error():
    state.mark_phase_failed("cluster", "vip timeout", "plan-a")
    assert not state.is_phase_done("cluster", "plan-a")
    s = state.load_state("plan-a")
    assert s["phases"]["cluster"]["last_error"] == "vip timeout"


def test_reset_from_clears_subsequent_only():
    phases = ["kvm_host", "vms", "pxe_server", "cluster", "rancher", "finalise"]
    for p in phases:
        state.mark_phase_done(p, "plan-a")
    state.reset_from("cluster", "plan-a", phases)
    assert state.is_phase_done("kvm_host", "plan-a")
    assert state.is_phase_done("vms", "plan-a")
    assert state.is_phase_done("pxe_server", "plan-a")
    for p in ("cluster", "rancher", "finalise"):
        assert not state.is_phase_done(p, "plan-a")


def test_reset_from_custom_phase_list():
    for p in ("alpha", "beta", "gamma"):
        state.mark_phase_done(p, "plan-x")
    state.reset_from("beta", "plan-x", ["alpha", "beta", "gamma"])
    assert state.is_phase_done("alpha", "plan-x")
    assert not state.is_phase_done("beta", "plan-x")
    assert not state.is_phase_done("gamma", "plan-x")


def test_state_file_is_private():
    state.mark_phase_done("kvm_host", "plan-a")
    mode = stat.S_IMODE(state._state_path("plan-a").stat().st_mode)
    assert mode == 0o600


def test_save_yaml_keeps_the_old_mode_unless_given_one(tmp_path):
    import stat

    from rodeo.fleet.yamlfile import save_yaml

    p = tmp_path / "inv.yaml"
    p.write_text("a: 1\n")
    p.chmod(0o644)
    save_yaml(p, {"a": 2})
    assert stat.S_IMODE(p.stat().st_mode) == 0o644
    save_yaml(p, {"a": 3}, mode=0o600)
    assert stat.S_IMODE(p.stat().st_mode) == 0o600
