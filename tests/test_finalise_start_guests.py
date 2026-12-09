"""Acceptance test: finalise starts libvirt-guests as well as enabling it. Do not edit the copy."""
from __future__ import annotations

import subprocess

from rodeo.engine import runner as runner_mod
from rodeo.engine.runner import DeployRunner


class _FakeLv:
    def __init__(self, uri):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def set_autostart(self, vm, on):
        pass


def test_finalise_enables_and_starts_libvirt_guests(tmp_path, monkeypatch):
    calls = []

    def fake_run(cmd, *a, **kw):
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr("rodeo.engine.libvirt.LibvirtDriver", _FakeLv)
    monkeypatch.setattr(runner_mod.subprocess, "run", fake_run)
    monkeypatch.setattr(DeployRunner, "_start_firewalld", lambda self: iter(()))
    cfg = {"name": "fin", "vms": {"vm1": {}}, "libvirt": {"uri": "test:///default"}}
    r = DeployRunner(cfg, tmp_path)
    list(r.stream_finalise())
    guests = [c for c in calls if "libvirt-guests" in c]
    assert guests == [["systemctl", "enable", "--now", "libvirt-guests"]], calls
