"""Acceptance test for G8. Do not edit the copy."""
from __future__ import annotations

import glob
from pathlib import Path

import pytest
import yaml

from rodeo.config import ConfigError
from rodeo.engine.runner import DeployRunner

ROOT = Path(__file__).resolve().parents[1]
CFG = {
    "name": "g8",
    "credentials": {"harvester_os_password": "Secret123", "harvester_token": "tok"},
    "network": {"vip": "192.168.122.10"},
}


def test_broken_inventory_stops_the_deploy(tmp_path, monkeypatch):
    from rodeo import inventory

    def boom(cfg):
        raise KeyError("interfaces")

    monkeypatch.setattr(inventory, "build_inventory", boom)
    with pytest.raises(ConfigError) as exc:
        DeployRunner(dict(CFG), tmp_path)._write_vars_file()
    msg = str(exc.value)
    assert "g8" in msg and "interfaces" in msg


def test_good_inventory_still_writes_vars(tmp_path):
    path = DeployRunner(dict(CFG), tmp_path)._write_vars_file()
    assert Path(path).exists()


@pytest.mark.parametrize("plan", sorted(glob.glob(str(ROOT / "rodeo/data/examples/*/rodeo-plan.yaml"))))
def test_every_example_plan_builds(plan):
    from rodeo import inventory
    inventory.build_inventory(yaml.safe_load(Path(plan).read_text()))


def test_dead_task_file_removed():
    tasks = ROOT / "rodeo/data/ansible/roles/kvm_host/tasks"
    assert not (tasks / "hosts.yml").exists()
    # storage-network.yml stays: its comments are the only mention of seven vars keys
    # no role reads (host_prep, libvirt_ovmf_*, libvirt_storage_*). Separate finding.
    assert (tasks / "storage-network.yml").exists()
