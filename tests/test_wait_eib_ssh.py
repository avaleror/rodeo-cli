"""The Hauler step waits for the eib VM's SSH before it runs its script."""
from __future__ import annotations

import subprocess

from rodeo.engine.rancher import RancherPhase

from .conftest import drain


def _phase(rcs):
    p = RancherPhase({"network": {"vip": "10.0.0.10", "rancher_ip": "10.0.0.9", "gateway": "10.0.0.1",
                                  "dns_domain": "lab.example"},
                      "credentials": {"harvester_admin_password": "x", "rancher_admin_password": "x",
                                      "gitea_admin_password": "gitea-x"},
                      "vms": {"rancher": {}}})
    calls = []

    def run(cmd, timeout=None, input=None):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, rcs.pop(0) if rcs else 0, "", "")

    p._run = run
    p._sleep = lambda s: False
    return p, calls


def test_eib_ssh_is_retried_until_root_can_log_in():
    p, calls = _phase([255, 255, 0])
    assert drain(p._wait_eib_ssh())[1] is True
    assert len(calls) == 3 and calls[-1][-1] == "true"


def test_eib_ssh_gives_up_after_the_ssh_timeout(monkeypatch):
    p, calls = _phase([255] * 1000)
    p.SSH_TIMEOUT = 0
    assert drain(p._wait_eib_ssh())[1] is False
