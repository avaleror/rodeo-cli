"""Harvester lab stacks: what the sensor test does not pin."""
from __future__ import annotations

from pathlib import Path

import pytest

from rodeo.config import ConfigError, load_config
from rodeo.engine.libvirt import domain_name
from rodeo.inventory import build_inventory
from rodeo.lever.schema import check_stack
from rodeo.profiles import get_profile

EXAMPLES = Path(__file__).resolve().parent.parent / "rodeo/data/examples"
SID = "4f6a8c2e-1b3d-4e5f-8a7b-9c0d1e2f3a4b"
PLANS = ["harvester", "harvester-2n", "virt-workshop", "virt-workshop-2n", "virt-rodeo"]


def _lab(tmp_path, plan):
    cfg = load_config("rodeo-plan.yaml", config_dir=str(EXAMPLES / plan))
    cfg["storage"] = {**cfg.get("storage", {}), "image_dir": str(tmp_path)}
    (tmp_path / f"harvester-v{cfg['versions']['harvester']}-amd64.iso").write_bytes(b"iso")
    for node in build_inventory(cfg)["vm_nodes"]:
        if node["flavor"] == "harvester":
            (tmp_path / f"{node['config_iso_name']}.iso").write_bytes(b"cfg")
    (tmp_path / "rancher-vda.qcow2").write_bytes(b"img")
    (tmp_path / "rancher-cloud-init.iso").write_bytes(b"seed")
    return cfg


@pytest.mark.parametrize("plan", PLANS)
def test_every_harvester_plan_builds_a_valid_stack(tmp_path, plan):
    cfg = _lab(tmp_path, plan)
    stack = check_stack(get_profile(cfg["type"]).lever_stack(cfg, SID))
    assert stack["v"] == "0.4"
    assert all(vm["start"] is False for vm in stack["vms"])
    inv = build_inventory(cfg)["vm_nodes"]
    assert [vm["domain"] for vm in stack["vms"]] == [domain_name(cfg, n["name"]) for n in inv]


def test_harvester_disks_keep_the_disk_tuning_and_nic_names(tmp_path):
    cfg = _lab(tmp_path, "virt-workshop-2n")
    vm = get_profile("suse-virt").lever_stack(cfg, SID)["vms"][0]
    assert vm["disks"][0]["cache"] == "none" and vm["disks"][0]["io"] == "native"
    assert [n["name"] for n in vm["nics"]] == [
        "mgmt", "storage", "migration", "service1", "service2"]


def test_the_rancher_vm_has_no_nic_model_or_cdrom(tmp_path):
    cfg = _lab(tmp_path, "virt-workshop-2n")
    vm = next(v for v in get_profile("suse-virt").lever_stack(cfg, SID)["vms"]
              if v["name"] == "rancher")
    assert "cdrom" not in vm and "firmware" not in vm and "serial_log" not in vm
    assert all("model" not in n for n in vm["nics"])


@pytest.mark.parametrize("missing, who", [
    ("harvester-v{ver}-amd64.iso", "harvester1"),
    ("rancher-vda.qcow2", "rancher"),
    ("rancher-cloud-init.iso", "rancher"),
])
def test_a_missing_file_names_the_vm(tmp_path, missing, who):
    cfg = _lab(tmp_path, "virt-workshop-2n")
    (tmp_path / missing.format(ver=cfg["versions"]["harvester"])).unlink()
    with pytest.raises(ConfigError, match=who):
        get_profile("suse-virt").lever_stack(cfg, SID)


def test_the_pxe_url_follows_the_inventory_http_port(tmp_path, monkeypatch):
    cfg = _lab(tmp_path, "virt-workshop-2n")
    import rodeo.lab_stack as ls

    real = ls.build_inventory

    def port(c):
        inv = real(c)
        inv["pxe"]["http_port"] = 9090
        return inv

    monkeypatch.setattr(ls, "build_inventory", port)
    (net,) = get_profile("suse-virt").lever_stack(cfg, SID)["networks"]
    assert net["pxe"]["script_url"] == "http://192.168.122.1:9090/ipxe/boot.ipxe"
