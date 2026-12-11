"""harvester-join-stall: the exact signature of the stall seen on 2026-12-11 fails the
lab early: CAPI machines exist in fleet-local for the joining nodes, but none of them is
the first Harvester node, for 10 minutes in a row. A slow but healthy join (first node's
machine present) waits as long as it needs. Not on the instruqt target."""
from __future__ import annotations

import pytest

from rodeo.engine import cluster as cluster_mod
from rodeo.engine.cluster import ClusterPhase

from .conftest import drain


@pytest.fixture(autouse=True)
def _no_real_commands(monkeypatch):
    # the stall saves evidence with ssh and kubectl; these tests never reach a real host
    monkeypatch.setattr(ClusterPhase, "_save_stall_evidence", lambda self: iter(()))


class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def _phase(monkeypatch, counts, machines, target=None):
    """counts(minute) -> Ready nodes; machines(minute) -> nodeRef names (None = no node
    yet) of the CAPI machines in fleet-local, or None when kubectl fails."""
    cfg = {"network": {"vip": "10.0.0.10"},
           "vms": {"harvester1": {"ip": "10.0.0.11"}, "harvester2": {"ip": "10.0.0.12"},
                   "harvester3": {"ip": "10.0.0.13"}, "rancher": {"ip": "10.0.0.5"}}}
    if target:
        cfg["deployment_target"] = target
    p = ClusterPhase(cfg)
    p.ready_count = 3
    p.harvester_nodes = ["harvester1", "harvester2", "harvester3"]
    clock = _Clock()
    monkeypatch.setattr(cluster_mod.time, "monotonic", clock)
    monkeypatch.setattr(p, "_count_ready_nodes", lambda: counts(clock.t / 60))
    monkeypatch.setattr(p, "_capi_machines", lambda: machines(clock.t / 60))
    monkeypatch.setattr(p, "_vm_states_snapshot", lambda *a, **k: iter(()))

    def _sleep(seconds):
        clock.t += seconds
        return False

    monkeypatch.setattr(p, "_sleep", _sleep)
    return p, clock


def _text(events):
    return "\n".join(e.line for e in events if hasattr(e, "line"))


def test_joiners_registered_without_the_first_node_fails_after_10_min(monkeypatch):
    # student-10: machines for harvester2/3 from minute 3, never one for harvester1
    p, clock = _phase(monkeypatch, lambda m: 1, lambda m: [] if m < 3 else [None, None])
    events, ok = drain(p._wait_nodes_ready())
    assert ok is False
    assert 12 * 60 <= clock.t <= 16 * 60, clock.t / 60
    assert "rodeo clean" in _text(events)
    assert "rodeo clean" in (p.error or "")


def test_a_slow_join_with_the_first_node_registered_waits(monkeypatch):
    # nested KVM: harvester2 still installing at minute 45, done at 70
    p, clock = _phase(monkeypatch, lambda m: 1 if m < 50 else 2 if m < 70 else 3,
                      lambda m: ["harvester1"] if m < 20 else ["harvester1", None, None])
    _, ok = drain(p._wait_nodes_ready())
    assert ok is True
    assert clock.t >= 70 * 60


def test_nothing_registered_yet_is_not_a_stall(monkeypatch):
    p, clock = _phase(monkeypatch, lambda m: 1 if m < 40 else 3, lambda m: [])
    _, ok = drain(p._wait_nodes_ready())
    assert ok is True


def test_kubectl_failing_is_not_a_stall(monkeypatch):
    p, clock = _phase(monkeypatch, lambda m: 1 if m < 40 else 3, lambda m: None)
    _, ok = drain(p._wait_nodes_ready())
    assert ok is True


def test_a_short_gap_does_not_trip_it(monkeypatch):
    # the first node's machine shows up late (minute 8): no stall
    p, clock = _phase(monkeypatch, lambda m: 1 if m < 30 else 3,
                      lambda m: [None, None] if m < 8 else ["harvester1", None, None])
    _, ok = drain(p._wait_nodes_ready())
    assert ok is True


def test_instruqt_keeps_the_full_wait(monkeypatch):
    p, clock = _phase(monkeypatch, lambda m: 1 if m < 60 else 3, lambda m: [None, None],
                      target="instruqt")
    _, ok = drain(p._wait_nodes_ready())
    assert ok is True
    assert clock.t >= 60 * 60
