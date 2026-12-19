"""#453: the apply phase finds kubectl on a K3s node (K3s puts it in /usr/local/bin,
which sudo's secure_path leaves out on openSUSE Leap 16), and a manifest that fails
fails the phase, as a failing custom script does."""
from __future__ import annotations

import re
import subprocess

from rodeo.engine.runner import DeployRunner, LogLine


def _lab(tmp_path):
    host_dir = tmp_path / "rancher"
    host_dir.mkdir()
    (host_dir / "namespace.yaml").write_text("apiVersion: v1\nkind: Namespace\nmetadata:\n  name: demo\n")
    return {"type": "rancher-test", "name": "t", "config_dir": str(tmp_path),
            "vms": {"rancher": {"ip": "192.168.122.9", "user": "root"}},
            "ssh": {"identity_file": "/root/.ssh/id_ed25519"}}


def _run(tmp_path, monkeypatch, rc):
    seen = {}

    def fake_run(argv, **kwargs):
        seen["remote"] = argv[-1]
        return subprocess.CompletedProcess(argv, rc, stdout="", stderr="" if rc == 0 else "boom")

    monkeypatch.setattr(subprocess, "run", fake_run)
    runner = DeployRunner(_lab(tmp_path), tmp_path)
    events = list(runner.stream_apply())
    return runner, events, seen["remote"]


def test_kubectl_from_usr_local_bin_is_on_the_path(tmp_path, monkeypatch):
    _, _, remote = _run(tmp_path, monkeypatch, 0)
    path = re.search(r'export PATH="([^"]*)"', remote)
    assert path and "/usr/local/bin" in path.group(1).split(":"), remote


def test_a_failed_manifest_fails_the_phase(tmp_path, monkeypatch):
    runner, events, _ = _run(tmp_path, monkeypatch, 127)
    assert runner._last_rc != 0
    assert any(isinstance(e, LogLine) and "namespace.yaml" in e.line and "✗" in e.line for e in events)


def test_an_applied_manifest_passes(tmp_path, monkeypatch):
    runner, _, _ = _run(tmp_path, monkeypatch, 0)
    assert runner._last_rc == 0
