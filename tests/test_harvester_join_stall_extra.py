"""harvester-join-stall: what the acceptance test does not pin."""
from __future__ import annotations

import pytest

import json
import subprocess

from rodeo.engine import cluster as cluster_mod
from rodeo.engine.cluster import ClusterPhase

from .conftest import drain


@pytest.fixture(autouse=True)
def _no_real_commands(monkeypatch):
    # the stall saves evidence with ssh and kubectl; these tests never reach a real host
    monkeypatch.setattr(ClusterPhase, "_save_stall_evidence", lambda self: iter(()))


def _phase(monkeypatch, counts, machines, target=None):
    cfg = {"network": {"vip": "10.0.0.10"},
           "vms": {"harvester1": {"ip": "10.0.0.11"}, "harvester2": {"ip": "10.0.0.12"},
                   "harvester3": {"ip": "10.0.0.13"}}}
    if target:
        cfg["deployment_target"] = target
    p = ClusterPhase(cfg)
    p.ready_count = 3
    p.harvester_nodes = ["harvester1", "harvester2", "harvester3"]
    clock = [0.0]
    calls = []
    monkeypatch.setattr(cluster_mod.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(p, "_count_ready_nodes", lambda: counts(clock[0] / 60))

    def _machines():
        calls.append(clock[0])
        return machines(clock[0] / 60)

    monkeypatch.setattr(p, "_capi_machines", _machines)
    monkeypatch.setattr(p, "_vm_states_snapshot", lambda *a, **k: iter(()))

    def _sleep(seconds):
        clock[0] += seconds
        return False

    monkeypatch.setattr(p, "_sleep", _sleep)
    return p, clock, calls


def test_stall_error_names_cause_and_rebuild(monkeypatch):
    p, _, _ = _phase(monkeypatch, lambda m: 1, lambda m: [None, None])
    _, ok = drain(p._wait_nodes_ready())
    assert ok is False
    assert "harvester1" in p.error and "embedded Rancher" in p.error
    assert "rodeo clean" in p.error and "rodeo up" in p.error


def test_a_poll_without_the_signature_resets_the_10_min(monkeypatch):
    # signature from 0, broken at minute 9 (kubectl fails), back from 9.5: fails ~19.5
    p, clock, _ = _phase(monkeypatch, lambda m: 1,
                         lambda m: None if 9 <= m < 9.5 else [None, None])
    _, ok = drain(p._wait_nodes_ready())
    assert ok is False
    assert 19 * 60 <= clock[0] <= 21 * 60, clock[0] / 60


def test_one_slow_node_for_60_min_is_not_failed(monkeypatch):
    # no time-only rule: 2/3 Ready for an hour with harvester1 registered
    p, clock, _ = _phase(monkeypatch, lambda m: 2 if m < 75 else 3,
                         lambda m: ["harvester1", "harvester2", None])
    _, ok = drain(p._wait_nodes_ready())
    assert ok is True
    assert clock[0] >= 75 * 60
    assert p.error == ""


def test_instruqt_never_reads_capi_machines(monkeypatch):
    p, _, calls = _phase(monkeypatch, lambda m: 1 if m < 20 else 3, lambda m: [None],
                         target="instruqt")
    _, ok = drain(p._wait_nodes_ready())
    assert ok is True
    assert calls == []


class _FakeLv:
    def __init__(self, *a):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def net_start(self, *a):
        pass

    def net_set_autostart(self, *a):
        pass


def _ok(*a, **k):
    return True
    yield


def _stalled(p):
    def _wait(drain=None):
        p.error = "first node never registered: rodeo clean, then rodeo up"
        return False
        yield
    return _wait


def test_stream_keeps_the_stall_error(monkeypatch):
    p = ClusterPhase({"network": {"vip": "10.0.0.10"},
                      "vms": {"harvester1": {"ip": "10.0.0.11"}}})
    p.start_order = ["harvester1"]
    monkeypatch.setattr(cluster_mod, "LibvirtDriver", _FakeLv)
    for name in ("_start_vm", "_wait_vip", "_fetch_kubeconfig", "_log_vm_states"):
        monkeypatch.setattr(p, name, _ok)
    monkeypatch.setattr(p, "_wait_nodes_ready", _stalled(p))
    list(p.stream())
    assert p.error == "first node never registered: rodeo clean, then rodeo up"


def test_stream_still_reports_a_plain_timeout(monkeypatch):
    p = ClusterPhase({"network": {"vip": "10.0.0.10"},
                      "vms": {"harvester1": {"ip": "10.0.0.11"}}})
    p.start_order = ["harvester1"]
    monkeypatch.setattr(cluster_mod, "LibvirtDriver", _FakeLv)
    for name in ("_start_vm", "_wait_vip", "_fetch_kubeconfig", "_log_vm_states"):
        monkeypatch.setattr(p, name, _ok)

    def _timeout(drain=None):
        return False
        yield

    monkeypatch.setattr(p, "_wait_nodes_ready", _timeout)
    list(p.stream())
    assert p.error.startswith("Timed out after 90 min")


def _run(stdout="", rc=0, exc=None):
    def run(*a, **k):
        if exc:
            raise exc
        return subprocess.CompletedProcess(a[0], rc, stdout=stdout, stderr="")
    return run


def test_capi_machines_parses_noderefs(monkeypatch):
    p = ClusterPhase({"network": {"vip": "10.0.0.10"}, "vms": {"harvester1": {"ip": "10.0.0.11"}}})
    body = {"items": [{"status": {"nodeRef": {"name": "harvester2"}}},
                      {"status": {}}, {}]}
    monkeypatch.setattr(cluster_mod.subprocess, "run", _run(json.dumps(body)))
    assert p._capi_machines() == ["harvester2", None, None]


def test_capi_machines_none_on_failure(monkeypatch):
    p = ClusterPhase({"network": {"vip": "10.0.0.10"}, "vms": {"harvester1": {"ip": "10.0.0.11"}}})
    monkeypatch.setattr(cluster_mod.subprocess, "run", _run(rc=1))
    assert p._capi_machines() is None
    monkeypatch.setattr(cluster_mod.subprocess, "run", _run("not json"))
    assert p._capi_machines() is None
    monkeypatch.setattr(cluster_mod.subprocess, "run",
                        _run(exc=subprocess.TimeoutExpired("kubectl", 30)))
    assert p._capi_machines() is None
    monkeypatch.setattr(cluster_mod.subprocess, "run", _run(exc=OSError()))
    assert p._capi_machines() is None
