"""Acceptance test: the cluster and telco phases stop on a broken inventory (G8 follow-up). Do not edit the copy."""
from __future__ import annotations

import pytest

from rodeo.config import ConfigError


def _boom(_cfg):
    raise KeyError("interfaces")


def test_cluster_phase_stops_on_broken_inventory(monkeypatch):
    from rodeo.engine.cluster import ClusterPhase

    monkeypatch.setattr("rodeo.inventory.build_inventory", _boom)
    cfg = {
        "name": "g8c",
        "type": "suse-virt",
        "network": {"vip": "192.168.122.10"},
        "libvirt": {"uri": "test:///default"},
        "vms": {"harvester1": {}, "harvester2": {}},
    }
    with pytest.raises(ConfigError) as exc:
        ClusterPhase(cfg)
    msg = str(exc.value)
    assert "g8c" in msg and "interfaces" in msg


def test_telco_phase_stops_on_broken_inventory(monkeypatch, tmp_path):
    from rodeo.engine.telco import TelcoPhase
    from rodeo.profiles import get_profile

    monkeypatch.setenv("HOME", str(tmp_path))
    cfg = get_profile("suse-telco").default_cfg()
    cfg.update({"type": "suse-telco", "name": "g8t"})
    cfg["credentials"] = {
        "bmc_password": "b",
        "rancher_admin_password": "r",
        "gitea_admin_password": "g",
    }
    monkeypatch.setattr("rodeo.inventory.build_inventory", _boom)
    with pytest.raises(ConfigError) as exc:
        TelcoPhase(cfg)
    msg = str(exc.value)
    assert "g8t" in msg and "interfaces" in msg


def test_cluster_phase_still_reads_a_good_inventory(monkeypatch):
    from rodeo.engine.cluster import ClusterPhase

    monkeypatch.setattr(
        "rodeo.inventory.build_inventory",
        lambda _cfg: {"harvester_node_names": ["n1", "n2"], "harvester_ready_count": 2},
    )
    cp = ClusterPhase({
        "name": "ok",
        "type": "suse-virt",
        "network": {"vip": "192.168.122.10"},
        "libvirt": {"uri": "test:///default"},
        "vms": {"n1": {}, "n2": {}},
    })
    assert cp.harvester_nodes == ["n1", "n2"] and cp.ready_count == 2
