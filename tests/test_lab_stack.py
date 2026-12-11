"""rodeo.lab_stack: the rules the rancher acceptance test does not pin."""
from __future__ import annotations

from pathlib import Path

import pytest

from rodeo.config import ConfigError, load_config
from rodeo.lab_stack import lab_stack, stack_name

EXAMPLES = Path(__file__).resolve().parent.parent / "rodeo/data/examples"
SID = "4f6a8c2e-1b3d-4e5f-8a7b-9c0d1e2f3a4b"


@pytest.mark.parametrize("plan, want", [
    ("rancher-test", "rancher-test"),
    ("My_Lab.2026", "my-lab-2026"),
    ("--x", "x"),
    ("___", "lab"),
    ("a" * 40, "a" * 32),
])
def test_stack_name(plan, want):
    assert stack_name(plan) == want


@pytest.fixture
def files(tmp_path):
    image = tmp_path / "base.qcow2"
    image.write_bytes(b"img")
    for vm in ("rancher", "k3s", "rke2"):
        (tmp_path / f"{vm}.iso").write_bytes(b"seed")
    cfg = load_config("rodeo-plan.yaml", config_dir=str(EXAMPLES / "rancher-test"))
    return cfg, image, lambda vm: tmp_path / f"{vm}.iso"


def test_dns_hosts_vip_and_renamed_hostnames_only(files, monkeypatch):
    cfg, image, seed = files
    import rodeo.lab_stack as ls

    real = ls.build_inventory

    def renamed(c):
        inv = real(c)
        inv["vm_nodes"][1]["hostname"] = "k3s-server"
        return inv

    monkeypatch.setattr(ls, "build_inventory", renamed)
    (net,) = lab_stack(cfg, SID, image, seed)["networks"]
    assert net["dns_hosts"] == [
        {"ip": "192.168.122.10", "hostname": "virtualization.rodeo.lab"},
        {"ip": "192.168.122.41", "hostname": "k3s-server.rodeo.lab"},
    ]
    cfg["network"].pop("vip")
    (net,) = lab_stack(cfg, SID, image, seed)["networks"]
    assert net["dns_hosts"] == [{"ip": "192.168.122.41", "hostname": "k3s-server.rodeo.lab"}]


def test_a_cache_without_io_picks_an_io_qemu_accepts(files):
    cfg, image, seed = files
    cfg["libvirt"] = {"disk_cache": "writeback"}
    disk = lab_stack(cfg, SID, image, seed)["vms"][0]["disks"][0]
    assert (disk["cache"], disk["io"]) == ("writeback", "threads")


def test_a_missing_seed_names_the_path(files, tmp_path):
    cfg, image, seed = files
    (tmp_path / "k3s.iso").unlink()
    with pytest.raises(ConfigError, match="k3s.iso"):
        lab_stack(cfg, SID, image, seed)
