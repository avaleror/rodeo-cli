"""status-no-vip: a lab with no Harvester node has no cluster VIP to check, so
`rodeo status` neither probes nor prints one (rancher-test said "unreachable")."""
from __future__ import annotations

from types import SimpleNamespace

from rodeo.service.status import status_report


class _LV:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def list_vms(self, names):
        return [SimpleNamespace(name=n, state="running", autostart=True) for n in names]


def _patch(monkeypatch, probed):
    monkeypatch.setattr("rodeo.service.status.load_state", lambda name: {"phases": {}})
    monkeypatch.setattr("rodeo.service.status.vip_reachable",
                        lambda vip: probed.append(vip) or True)
    monkeypatch.setattr("rodeo.engine.libvirt.LibvirtDriver", lambda uri: _LV())


def test_no_harvester_node_means_no_vip(monkeypatch):
    probed: list = []
    _patch(monkeypatch, probed)
    cfg = {"name": "rt", "type": "rancher-test", "harvester_node_names": [],
           "network": {"vip": "192.168.122.10"}, "vms": {"rancher": {}, "k3s": {}, "rke2": {}}}
    report = status_report(cfg)
    assert report["vip"] == ""
    assert report["vip_reachable"] is False
    assert probed == []


def test_harvester_lab_keeps_its_vip(monkeypatch):
    probed: list = []
    _patch(monkeypatch, probed)
    cfg = {"name": "sv", "type": "suse-virt", "network": {"vip": "192.168.122.10"},
           "vms": {"harvester1": {}, "rancher": {}}}
    report = status_report(cfg)
    assert report["vip"] == "192.168.122.10"
    assert report["vip_reachable"] is True
    assert probed == ["192.168.122.10"]


def test_cli_prints_no_vip_line_without_a_vip(monkeypatch):
    from click.testing import CliRunner

    import rodeo.commands.status as st

    probed: list = []
    _patch(monkeypatch, probed)
    cfg = {"name": "rt", "type": "rancher-test", "harvester_node_names": [],
           "network": {"vip": "192.168.122.10"}, "vms": {"rancher": {}, "k3s": {}, "rke2": {}}}
    monkeypatch.setattr(st, "load_config", lambda *a, **k: cfg)
    out = CliRunner().invoke(st.status_cmd, []).output
    assert "rancher" in out
    assert "Cluster VIP" not in out
    assert probed == []
