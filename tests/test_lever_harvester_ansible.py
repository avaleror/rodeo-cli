"""Under provisioner lever, a Harvester lab's Ansible roles and cluster phase leave
disks, firmware and the network to lever, and the default network alone."""
from __future__ import annotations

from pathlib import Path

import yaml

from rodeo.engine import cluster as cluster_mod
from rodeo.engine.cluster import ClusterPhase

ROLES = Path(__file__).resolve().parents[1] / "rodeo/data/ansible/roles"


def _task(path: Path, name: str) -> dict:
    tasks = yaml.safe_load(path.read_text())
    return next(t for t in tasks if t.get("name") == name)


def _when(task: dict) -> str:
    w = task.get("when", "")
    return " ".join(w) if isinstance(w, list) else str(w)


def test_harvester_disks_and_ovmf_copies_are_lever_s_job():
    images = ROLES / "vms/tasks/images.yml"
    for name in ("Create Harvester node qcow2 disk images (async)",
                 "Copy OVMF variable store for each Harvester node (async)"):
        assert "lever_provisioned" in _when(_task(images, name)), name


def test_config_isos_are_byte_reproducible_under_lever():
    cmd = str(_task(ROLES / "vms/tasks/images.yml", "Build Harvester config seed ISOs (async)")
              .get("ansible.builtin.command"))
    assert "--modification-date=" in cmd and "lever_provisioned" in cmd


def test_the_pxe_role_leaves_the_network_to_lever():
    when = _when(_task(ROLES / "pxe_server/tasks/main.yml", "Include PXE network tasks"))
    assert "lever" in when and "provisioner" in when


class _Lv:
    def __init__(self):
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def net_start(self, name="default"):
        self.calls.append(("net_start", name))

    def net_set_autostart(self, name="default", enabled=True):
        self.calls.append(("net_set_autostart", name))

    def get_vm(self, name):
        raise RuntimeError("stop here")


def _run(cfg, monkeypatch):
    lv = _Lv()
    monkeypatch.setattr(cluster_mod, "LibvirtDriver", lambda uri: lv)
    p = ClusterPhase(cfg)
    p.start_order = ["vm1"]
    for _ in p.stream():
        pass
    return lv.calls


def _cfg(**kw):
    return {"network": {"vip": "10.0.0.10"}, "vms": {"vm1": {"ip": "10.0.0.1", "user": "root"}}, **kw}


def test_cluster_phase_starts_default_on_the_ansible_path(monkeypatch):
    assert ("net_start", "default") in _run(_cfg(), monkeypatch)


def test_cluster_phase_leaves_default_alone_under_lever(monkeypatch):
    assert not any(c[1] == "default" for c in _run(_cfg(provisioner="lever"), monkeypatch))
