"""DeployRunner event flow, state integration, guard, and vars file."""
from __future__ import annotations

import stat

import pytest

from rodeo import state
from rodeo.config import ConfigError
from rodeo.engine.runner import (
    _HARVESTER_ISO_CHECKSUMS,
    DeployComplete,
    DeployRunner,
    LogLine,
    PhaseDone,
    PhaseFailed,
    PhaseSkipped,
    load_vars_file,
)


@pytest.fixture(autouse=True)
def _stub_inventory_for_fake_runner_tests(monkeypatch):
    """The fake test profile has no definition.yaml; stub inventory for runner tests."""
    from rodeo import inventory as inv_mod

    real_build = inv_mod.build_inventory

    def _build(cfg):
        if cfg.get("type") == "fake":
            return {}
        return real_build(cfg)

    monkeypatch.setattr(inv_mod, "build_inventory", _build)


def _events(runner):
    return list(runner.run())


def _of_type(events, typ):
    return [e for e in events if isinstance(e, typ)]


def test_happy_path_runs_all_phases(fake_profile, fake_cfg, tmp_path):
    runner = DeployRunner(fake_cfg, tmp_path)
    events = _events(runner)

    assert fake_profile.ran == ["alpha", "beta", "gamma"]
    assert [e.phase for e in _of_type(events, PhaseDone)] == ["alpha", "beta", "gamma"]
    assert isinstance(events[-1], DeployComplete)
    for phase in fake_profile.phases:
        assert state.is_phase_done(phase, "test-plan")


def test_failure_stops_pipeline_and_marks_state(fake_profile, fake_cfg, tmp_path):
    fake_profile.results["beta"] = 2
    runner = DeployRunner(fake_cfg, tmp_path)
    events = _events(runner)

    assert fake_profile.ran == ["alpha", "beta"]  # gamma never ran
    failed = _of_type(events, PhaseFailed)
    assert len(failed) == 1 and failed[0].phase == "beta" and failed[0].rc == 2
    assert not _of_type(events, DeployComplete)
    assert state.is_phase_done("alpha", "test-plan")
    assert not state.is_phase_done("beta", "test-plan")
    assert state.load_state("test-plan")["phases"]["beta"]["last_error"]


def test_phase_exception_becomes_phase_failed(fake_profile, fake_cfg, tmp_path):
    """Regression for F1: exceptions must not escape the runner."""
    fake_profile.raises.add("beta")
    runner = DeployRunner(fake_cfg, tmp_path)
    events = _events(runner)  # must not raise

    failed = _of_type(events, PhaseFailed)
    assert len(failed) == 1 and failed[0].phase == "beta"
    assert any("boom in beta" in e.line for e in _of_type(events, LogLine))


def test_done_phases_skipped_unless_forced(fake_profile, fake_cfg, tmp_path):
    state.mark_phase_done("alpha", "test-plan")
    events = _events(DeployRunner(fake_cfg, tmp_path))
    skipped = [e for e in _of_type(events, PhaseSkipped) if e.reason == "done"]
    assert [e.phase for e in skipped] == ["alpha"]
    assert fake_profile.ran == ["beta", "gamma"]

    fake_profile.ran.clear()
    _events(DeployRunner(fake_cfg, tmp_path, force=True))
    assert fake_profile.ran == ["alpha", "beta", "gamma"]


def test_done_phase_reruns_when_its_key_changes(fake_profile, fake_cfg, tmp_path, monkeypatch):
    keys = {"alpha": "v1"}
    monkeypatch.setattr(fake_profile, "phase_key", lambda phase, cfg: keys.get(phase), raising=False)
    _events(DeployRunner(fake_cfg, tmp_path))
    assert state.load_state("test-plan")["phases"]["alpha"]["key"] == "v1"
    assert "key" not in state.load_state("test-plan")["phases"]["beta"]

    fake_profile.ran.clear()
    _events(DeployRunner(fake_cfg, tmp_path))
    assert fake_profile.ran == []

    keys["alpha"] = "v2"
    _events(DeployRunner(fake_cfg, tmp_path))
    assert fake_profile.ran == ["alpha"]
    assert state.load_state("test-plan")["phases"]["alpha"]["key"] == "v2"


def test_from_phase_resets_and_skips_earlier(fake_profile, fake_cfg, tmp_path):
    for p in fake_profile.phases:
        state.mark_phase_done(p, "test-plan")
    events = _events(DeployRunner(fake_cfg, tmp_path, from_phase="beta"))

    before = [e for e in _of_type(events, PhaseSkipped) if e.reason == "before_start"]
    assert [e.phase for e in before] == ["alpha"]
    assert fake_profile.ran == ["beta", "gamma"]
    assert state.is_phase_done("alpha", "test-plan")


def test_instruqt_guard_skips_guarded_phase(fake_profile, fake_cfg, tmp_path):
    fake_cfg["deployment_target"] = "instruqt"
    events = _events(DeployRunner(fake_cfg, tmp_path))

    assert fake_profile.ran == ["alpha", "beta"]  # gamma guarded
    guarded = [e for e in _of_type(events, PhaseSkipped) if e.reason == "instruqt"]
    assert [e.phase for e in guarded] == ["gamma"]
    assert not state.is_phase_done("gamma", "test-plan")
    assert isinstance(events[-1], DeployComplete)


def test_instruqt_guard_bypassed_with_include_guarded(fake_profile, fake_cfg, tmp_path):
    fake_cfg["deployment_target"] = "instruqt"
    _events(DeployRunner(fake_cfg, tmp_path, include_guarded=True))
    assert fake_profile.ran == ["alpha", "beta", "gamma"]


def test_stop_before_phase_cancels(fake_profile, fake_cfg, tmp_path):
    runner = DeployRunner(fake_cfg, tmp_path)
    runner.stop.set()
    events = _events(runner)

    assert fake_profile.ran == []
    failed = _of_type(events, PhaseFailed)
    assert len(failed) == 1 and failed[0].rc == 130


def test_vars_file_wires_plan_and_is_private(fake_profile, fake_cfg, tmp_path):
    fake_cfg["resources"] = {"harvester": {"memory_mib": 4096, "vcpu": 2, "disk_gb": 100}}
    fake_cfg["versions"] = {"harvester": "1.8.1"}
    runner = DeployRunner(fake_cfg, tmp_path)
    vars_file = runner._write_vars_file()

    assert stat.S_IMODE(vars_file.stat().st_mode) == 0o600
    data = load_vars_file(vars_file)
    assert data["harvester_os_password"] == "Secret123"
    # Nested structure: this is what roles/vms actually reads.
    assert data["libvirt_flavors"]["harvester"]["memory_mib"] == 4096
    assert data["libvirt_flavors"]["harvester"]["vcpu"] == 2
    assert data["libvirt_flavors"]["rancher"]["memory_mib"] == 8192  # default kept
    assert data["lab_dns_domain"] == "rodeo.lab"
    assert data["harvester_version"] == "1.8.1"
    assert data["harvester_iso_checksum"].startswith("sha512:")
    assert data["libvirt_network_gateway"] == "192.168.122.1"
    # No hardcoded role-default fallback exists anymore — the token must come
    # from credentials (secrets.yaml), verbatim.
    assert data["harvester_token"] == "test-token-123"
    # Flat per-flavor keys are not consumed by Ansible — must not reappear.
    assert "harvester_memory_mb" not in data
    assert "dns_domain" not in data


def test_vars_file_unknown_version_refuses_unverified_iso(fake_profile, fake_cfg, tmp_path):
    fake_cfg["versions"] = {"harvester": "9.9.9"}
    with pytest.raises(RuntimeError, match="No pinned sha512 checksum"):
        DeployRunner(fake_cfg, tmp_path)._write_vars_file()


def test_vars_file_plan_checksum_overrides_unknown_version(fake_profile, fake_cfg, tmp_path):
    fake_cfg["versions"] = {
        "harvester": "9.9.9",
        "harvester_iso_checksum": "sha512:" + "ab" * 64,
    }
    data = load_vars_file(DeployRunner(fake_cfg, tmp_path)._write_vars_file())
    assert data["harvester_iso_checksum"] == "sha512:" + "ab" * 64
    assert data["rodeo_plan_name"] == "test-plan"


def test_vars_file_rancher_only_skips_iso_checksum(fake_profile, fake_cfg, tmp_path):
    fake_cfg["versions"] = {"harvester": "9.9.9"}
    fake_cfg["vms"] = {"rancher": {"ip": "10.0.0.9", "user": "root"}}
    fake_cfg["harvester_node_names"] = []
    data = load_vars_file(DeployRunner(fake_cfg, tmp_path)._write_vars_file())
    assert data["harvester_iso_checksum"] == ""


def test_harvester_1_8_2_checksum_registered():
    """2026-09-16 bump: the ISO's sha512 was computed from a live download
    (releases.rancher.com publishes no checksum sidecar for this file),
    verified as a valid bootable ISO9660 image before pinning."""
    assert _HARVESTER_ISO_CHECKSUMS["1.8.2"] == (
        "sha512:3f53f3a38b6496b86e8f23912999bb32ac7d93caba5b1245598390145dae369"
        "fd1dd54fff0fbc8839b13ebae8be295695bbf33356920a979b684ea75e5d18625"
    )


def test_vars_file_default_harvester_version_is_1_8_2(fake_profile, fake_cfg, tmp_path):
    """No versions.harvester in the plan at all -> falls back to the new
    default, with its checksum threaded through, not the old 1.8.1 one."""
    fake_cfg.pop("versions", None)
    vars_file = DeployRunner(fake_cfg, tmp_path)._write_vars_file()
    data = load_vars_file(vars_file)
    assert data["harvester_version"] == "1.8.2"
    assert data["harvester_iso_checksum"] == _HARVESTER_ISO_CHECKSUMS["1.8.2"]


def test_vars_file_passes_token_when_set(fake_profile, fake_cfg, tmp_path):
    fake_cfg["network"]["gateway"] = "10.0.0.1"
    fake_cfg["credentials"]["harvester_token"] = "tok-abc123"
    vars_file = DeployRunner(fake_cfg, tmp_path)._write_vars_file()
    data = load_vars_file(vars_file)
    assert data["harvester_token"] == "tok-abc123"
    assert data["libvirt_network_gateway"] == "10.0.0.1"


def test_stale_vars_files_are_swept(fake_profile, fake_cfg, tmp_path):
    rodeo_dir = tmp_path / ".rodeo"
    rodeo_dir.mkdir()
    stale = rodeo_dir / "rodeo-vars-stale.yaml"
    stale.write_text("old: true\n")
    DeployRunner(fake_cfg, tmp_path)._write_vars_file()
    assert not stale.exists()


def test_reconcile_reruns_vms_on_memory_drift(fake_profile, fake_cfg, tmp_path, monkeypatch):
    """Default reconcile + VM memory drift clears vms cache; later phases stay done (#287)."""
    from rodeo.drift import DriftReport, VmChange

    fake_profile.phases = ["alpha", "vms", "gamma"]
    for p in fake_profile.phases:
        state.mark_phase_done(p, "test-plan")

    monkeypatch.setattr(
        "rodeo.drift.collect_drift",
        lambda cfg, actual=None: DriftReport(
            reachable=True,
            vm_changes=[
                VmChange(
                    name="vm1",
                    kind="memory",
                    desired="16384 MiB / 8 vcpu",
                    from_value=8192,
                    to_value=16384,
                )
            ],
        ),
    )

    events = _events(DeployRunner(fake_cfg, tmp_path, reconcile=True))
    assert "vms" in fake_profile.ran
    # memory drift resets only vms (#287): alpha and gamma stay done and are skipped
    assert "gamma" not in fake_profile.ran
    skipped_done = [e for e in _of_type(events, PhaseSkipped) if e.reason == "done"]
    assert [e.phase for e in skipped_done] == ["alpha", "gamma"]
    assert any("drift:" in e.line for e in _of_type(events, LogLine))
    assert any("--reconcile" in e.line for e in _of_type(events, LogLine))


def test_default_reconcile_consults_drift(fake_profile, fake_cfg, tmp_path, monkeypatch):
    """DeployRunner defaults reconcile=True so drift is checked without an opt-in flag."""
    from rodeo.drift import DriftReport, VmChange

    fake_profile.phases = ["vms"]
    state.mark_phase_done("vms", "test-plan")
    called = {"n": 0}

    def drift(cfg, actual=None):
        called["n"] += 1
        return DriftReport(
            reachable=True,
            vm_changes=[
                VmChange(name="vm1", kind="memory", desired="x", from_value=1, to_value=2)
            ],
        )

    monkeypatch.setattr("rodeo.drift.collect_drift", drift)
    _events(DeployRunner(fake_cfg, tmp_path))
    assert called["n"] == 1
    assert "vms" in fake_profile.ran


def test_without_reconcile_skips_despite_drift(fake_profile, fake_cfg, tmp_path, monkeypatch):
    """--no-reconcile keeps phase-cache-only behaviour even when live memory drifts."""
    from rodeo.drift import DriftReport, VmChange

    fake_profile.phases = ["alpha", "vms", "gamma"]
    for p in fake_profile.phases:
        state.mark_phase_done(p, "test-plan")

    called = {"n": 0}

    def boom(cfg, actual=None):
        called["n"] += 1
        return DriftReport(
            reachable=True,
            vm_changes=[
                VmChange(name="vm1", kind="memory", desired="x", from_value=1, to_value=2)
            ],
        )

    monkeypatch.setattr("rodeo.drift.collect_drift", boom)

    events = _events(DeployRunner(fake_cfg, tmp_path, reconcile=False))
    assert called["n"] == 0  # drift not consulted with reconcile=False
    assert fake_profile.ran == []
    skipped = [e for e in _of_type(events, PhaseSkipped) if e.reason == "done"]
    assert [e.phase for e in skipped] == ["alpha", "vms", "gamma"]


def test_write_vars_file_raises_on_config_error(fake_profile, fake_cfg, tmp_path, monkeypatch):
    def _raise(_cfg):
        raise ConfigError("bad topology")

    monkeypatch.setattr("rodeo.inventory.build_inventory", _raise)
    with pytest.raises(ConfigError, match="bad topology"):
        DeployRunner(fake_cfg, tmp_path)._write_vars_file()


def test_write_vars_file_fails_loud_on_missing_harvester_os_password(fake_profile, fake_cfg, tmp_path):
    """No hardcoded role-default password exists anymore — a plan missing this
    credential must fail the deploy, not silently fall back to a committed secret."""
    del fake_cfg["credentials"]["harvester_os_password"]
    with pytest.raises(RuntimeError, match="harvester_os_password"):
        DeployRunner(fake_cfg, tmp_path)._write_vars_file()


def test_write_vars_file_fails_loud_on_missing_harvester_token(fake_profile, fake_cfg, tmp_path):
    del fake_cfg["credentials"]["harvester_token"]
    with pytest.raises(RuntimeError, match="harvester_token"):
        DeployRunner(fake_cfg, tmp_path)._write_vars_file()


def test_write_vars_file_fails_loud_on_missing_rancher_vm_password(fake_profile, fake_cfg, tmp_path):
    """rancher_vm_password falls back to harvester_os_password when unset — but a
    profile with a rancher/eib VM and neither key present must still fail loud."""
    fake_cfg["vms"] = {"rancher": {"ip": "10.0.0.9", "user": "root"}}
    del fake_cfg["credentials"]["harvester_os_password"]
    fake_cfg["credentials"]["harvester_token"] = ""  # not needed — no harvester nodes
    with pytest.raises(RuntimeError, match="rancher_vm_password"):
        DeployRunner(fake_cfg, tmp_path)._write_vars_file()


def test_write_vars_file_uses_rancher_vm_password_when_set_directly(fake_profile, fake_cfg, tmp_path):
    """suse-edge sets rancher_vm_password without harvester_os_password — the real
    value must flow through, not get discarded in favor of harvester_os_password."""
    fake_cfg["vms"] = {"rancher": {"ip": "10.0.0.9", "user": "root"}, "eib": {"ip": "10.0.0.20", "user": "root"}}
    fake_cfg["credentials"] = {"rancher_vm_password": "EdgeSecret123", "rancher_admin_password": "Secret123"}
    data = load_vars_file(DeployRunner(fake_cfg, tmp_path)._write_vars_file())
    assert data["rancher_vm_password"] == "EdgeSecret123"


def test_write_vars_file_fails_on_unexpected_inventory_error(
    fake_profile, fake_cfg, tmp_path, monkeypatch,
):
    # G8: a broken definition stops the deploy instead of using role defaults.
    def _raise(_cfg):
        raise RuntimeError("transient render failure")

    monkeypatch.setattr("rodeo.inventory.build_inventory", _raise)
    with pytest.raises(ConfigError, match="transient render failure"):
        DeployRunner(fake_cfg, tmp_path)._write_vars_file()


def test_disk_driver_defaults_baremetal(fake_profile, fake_cfg, tmp_path):
    fake_cfg["deployment_target"] = "baremetal"
    data = load_vars_file(DeployRunner(fake_cfg, tmp_path)._write_vars_file())
    assert data["libvirt_disk_cache"] == "none"
    assert data["libvirt_disk_io"] == "native"


def test_disk_driver_defaults_instruqt(fake_profile, fake_cfg, tmp_path):
    fake_cfg["deployment_target"] = "instruqt"
    data = load_vars_file(DeployRunner(fake_cfg, tmp_path)._write_vars_file())
    assert data["libvirt_disk_cache"] == "writeback"
    assert data["libvirt_disk_io"] == "threads"


def test_disk_driver_plan_override(fake_profile, fake_cfg, tmp_path):
    fake_cfg["deployment_target"] = "instruqt"
    fake_cfg["libvirt"] = {
        "uri": "qemu:///system",
        "disk_cache": "none",
        "disk_io": "native",
    }
    data = load_vars_file(DeployRunner(fake_cfg, tmp_path)._write_vars_file())
    assert data["libvirt_disk_cache"] == "none"
    assert data["libvirt_disk_io"] == "native"


def test_deploy_keeps_the_lab_trusted(fake_profile, fake_cfg, tmp_path):
    """A deploy run in a trusted lab writes only state rodeo excludes from the hash."""
    from rodeo.config import is_lab_trusted, trust_lab

    lab = tmp_path / "lab"
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text("type: fake\nname: test-plan\n")
    trust_lab(lab)
    cfg = {**fake_cfg, "plan_dir": str(lab), "config_dir": str(lab)}
    runner = DeployRunner(cfg, tmp_path)
    events = _events(runner)
    assert isinstance(events[-1], DeployComplete)
    assert is_lab_trusted(lab)


def test_lever_reconcile_falls_back_when_plan_has_a_note(fake_profile, fake_cfg, tmp_path, monkeypatch):
    """#446: lever's plan unreadable (note set) means no reset on a guess."""
    from rodeo import state
    from rodeo.drift import DriftReport

    fake_cfg["provisioner"] = "lever"
    fake_profile.phases = ["alpha", "vms", "gamma"]
    for p in fake_profile.phases:
        state.mark_phase_done(p, "test-plan", "lever" if p == "vms" else None)
    monkeypatch.setattr("rodeo.drift.collect_drift",
                        lambda cfg, actual=None: DriftReport(reachable=False))
    rows = [{"op": "+", "kind": "domain", "name": "vm0", "state": "create", "diff": []}]
    monkeypatch.setattr("rodeo.commands.plan_cmd.diff_rows",
                        lambda cfg, profile: (rows, "libvirt not reachable (x): planned VMs only."))
    list(DeployRunner(fake_cfg, tmp_path).run())
    assert fake_profile.ran == []
