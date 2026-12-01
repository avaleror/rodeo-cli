"""Issue #288: `rodeo start` and `rodeo stop` exit non-zero when the work failed,
and still try every VM before they exit."""
from __future__ import annotations

import subprocess

import pytest
from click.testing import CliRunner

import rodeo.commands._cloud_vms as cloud_mod
import rodeo.commands.start_cmd as start_mod
import rodeo.commands.stop_cmd as stop_mod

VMS = ["harvester1", "rancher"]


class NoLibvirt:
    """libvirt unreachable: both commands fall back to virsh."""

    def __init__(self, uri):
        raise RuntimeError("libvirt not available")


@pytest.fixture(params=[(start_mod, "start_cmd", "start"), (stop_mod, "stop_cmd", "shutdown")],
                ids=["start", "stop"])
def cmd(request, monkeypatch):
    mod, name, verb = request.param
    monkeypatch.setattr(mod, "is_root", lambda: True)
    monkeypatch.setattr(mod, "LibvirtDriver", NoLibvirt)
    monkeypatch.setattr(mod, "discover_rodeo_vm_names", lambda uri: list(VMS))
    monkeypatch.setattr(mod, "_load_topology", lambda *a, **k: {})
    return getattr(mod, name), verb


def _virsh(monkeypatch, failing):
    seen = []
    real = subprocess.run

    def run(argv, *a, **kw):
        if argv and argv[0] == "virsh":
            seen.append(argv[-1])
            rc = 1 if any(argv[-1].endswith(f) for f in failing) else 0
            return subprocess.CompletedProcess(argv, rc, "", "error: domain failed" if rc else "")
        return real(argv, *a, **kw)

    monkeypatch.setattr(subprocess, "run", run)
    return seen


def test_a_failed_vm_makes_the_command_fail_after_trying_the_rest(cmd, monkeypatch):
    command, verb = cmd
    seen = _virsh(monkeypatch, failing=["harvester1"])
    result = CliRunner().invoke(command, ["--yes", "--all"])
    assert result.exit_code != 0, result.output
    assert len(seen) == len(VMS), "it must still try every VM"
    assert "harvester1" in result.output


def test_success_still_exits_0(cmd, monkeypatch):
    command, verb = cmd
    _virsh(monkeypatch, failing=[])
    result = CliRunner().invoke(command, ["--yes", "--all"])
    assert result.exit_code == 0, result.output


@pytest.mark.parametrize("mod,name", [(start_mod, "start_cmd"), (stop_mod, "stop_cmd")])
def test_a_failed_cloud_power_call_fails_the_command(mod, name, monkeypatch, tmp_path):
    monkeypatch.setattr(mod, "is_root", lambda: True)
    monkeypatch.setattr(mod, "load_config", lambda *a, **k: {
        "type": "suse-virt", "name": "lab", "vms": {v: {} for v in VMS},
        "libvirt": {"uri": "qemu:///system"}})
    monkeypatch.setattr(mod, "_load_topology", lambda *a, **k: {})
    monkeypatch.setattr(cloud_mod, "is_cloud_lab", lambda cfg: True)
    monkeypatch.setattr(cloud_mod, "power", lambda cfg, action, names, console: False)
    result = CliRunner().invoke(getattr(mod, name), ["--yes", "--config", str(tmp_path / "lab.yaml")])
    assert result.exit_code != 0, result.output
