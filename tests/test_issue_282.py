"""Issue #282: a host whose `rodeo up` failed is not ready for students and is not skipped by deploy."""
from __future__ import annotations

import json

import pytest

from rodeo.fleet import deploy as fdeploy
from rodeo.fleet import status as fstatus
from rodeo.fleet import student_access as sa
from rodeo.fleet.ssh_exec import RemoteResult
from tests.test_fleet_deploy_exit import DONE, _inv


def _fake_remote(up_exit, calls):
    """A host whose phases all look complete. The deploy exit code shows only to a
    command that reads ~/.rodeo/logs/fleet-up.exit, as on a real host."""

    def run(inventory, host, argv, **kw):
        cmd = " ".join(argv)
        calls.append(cmd)
        if argv[:2] == ["python3", "-c"]:
            # The password check: strong, so only the failed rodeo up can make the host not ready.
            return RemoteResult(host.id, 0, "admin=strong\n", "")
        out = json.dumps({"name": "lab", "phases": DONE, "phases_complete": True})
        if "fleet-up.exit" in cmd:
            out += f"\nRODEO_FLEET_UP:{up_exit}:0\n"
        return RemoteResult(host.id, 0, out, "")

    return run


@pytest.fixture
def remote(monkeypatch):
    def install(up_exit):
        calls = []
        fake = _fake_remote(up_exit, calls)
        for mod in (fdeploy, fstatus, sa):
            if hasattr(mod, "run_remote"):
                monkeypatch.setattr(mod, "run_remote", fake)
        return calls
    return install


def test_failed_up_is_not_ready_for_students(tmp_path, remote):
    remote(1)
    inv = _inv(tmp_path)
    r = sa._check_host(inv, inv.hosts[0], ["admin"], timeout=5)
    assert r.ready is False
    assert "up" in (r.reason or "")


def test_finished_lab_is_still_ready(tmp_path, remote):
    remote(0)
    inv = _inv(tmp_path)
    assert sa._check_host(inv, inv.hosts[0], ["admin"], timeout=5).ready is True


def test_deploy_does_not_skip_a_failed_up(tmp_path, remote):
    remote(1)
    inv = _inv(tmp_path)
    assert fdeploy._maybe_skip_complete(inv, inv.hosts[0], timeout=5) is None


def test_deploy_still_skips_a_finished_lab(tmp_path, remote):
    remote(0)
    inv = _inv(tmp_path)
    skip = fdeploy._maybe_skip_complete(inv, inv.hosts[0], timeout=5)
    assert skip is not None and skip.state == "skipped"
