"""Issue #287 (part 1): the K3s installer is skipped when K3s already runs the wanted
version, so a rerun after `up --reconcile` does not restart K3s and Rancher."""
from __future__ import annotations

import os
import subprocess
from types import SimpleNamespace

import pytest

from rodeo.engine.rancher.cluster_setup import ClusterSetupMixin

WANTED = "v1.33.1+k3s1"


class Setup(ClusterSetupMixin):
    KUBECONFIG = "/etc/rancher/k3s/k3s.yaml"

    def __init__(self):
        self.tls_source = "rancher"
        self.k3s_version = WANTED
        self.error = None
        self.scripts = []

    def _ssh_script(self, script, timeout=0, **kw):
        self.scripts.append(script)
        return SimpleNamespace(returncode=0, stdout="", stderr="")


def _install_script():
    s = Setup()
    gen = s._install_k3s()
    try:
        while True:
            next(gen)
    except StopIteration as stop:
        assert stop.value is True
    assert len(s.scripts) == 1
    return s.scripts[0]


def _run_on_fake_host(tmp_path, *, active, version):
    """Run the installer script with systemctl, k3s and curl replaced by stubs."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "installer.log"
    stubs = {
        "systemctl": f'[ "$1" = is-active ] && exit {0 if active else 3}; exit 0',
        "k3s": f'echo "k3s version {version} (abc123)"; echo "go version go1.24"',
        "curl": f'echo "echo INSTALLER-RAN >> {log}"',
    }
    for name, body in stubs.items():
        p = bin_dir / name
        p.write_text("#!/bin/bash\n" + body + "\n")
        p.chmod(0o755)
    if not active and version is None:
        (bin_dir / "k3s").unlink()
    env = {**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin"}
    r = subprocess.run(["bash", "-c", _install_script()], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return log.exists()


def test_running_k3s_on_the_wanted_version_is_left_alone(tmp_path):
    assert _run_on_fake_host(tmp_path, active=True, version=WANTED) is False


def test_a_fresh_host_gets_k3s(tmp_path):
    assert _run_on_fake_host(tmp_path, active=False, version=None) is True


def test_a_stopped_k3s_is_installed_again(tmp_path):
    assert _run_on_fake_host(tmp_path, active=False, version=WANTED) is True


@pytest.mark.parametrize("other", ["v1.32.5+k3s1", "v1.33.1+k3s2"])
def test_a_running_k3s_on_another_version_is_upgraded(tmp_path, other):
    assert _run_on_fake_host(tmp_path, active=True, version=other) is True
