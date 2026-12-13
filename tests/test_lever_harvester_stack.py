"""Harvester labs (suse-virt profile, here the virt-workshop-2n example) describe their
VMs and PXE network as a lever stack (contract v0.4) that matches the Ansible path."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from rodeo.config import ConfigError, _validate_provisioner, load_config
from rodeo.inventory import build_inventory
from rodeo.lever.render import render
from rodeo.lever.schema import check_stack
from rodeo.profiles import get_profile

EXAMPLES = Path(__file__).resolve().parent.parent / "rodeo/data/examples"
SID = "4f6a8c2e-1b3d-4e5f-8a7b-9c0d1e2f3a4b"


@pytest.fixture
def lab(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    cfg = load_config("rodeo-plan.yaml", config_dir=str(EXAMPLES / "virt-workshop-2n"))
    cfg["deployment_target"] = "baremetal"
    cfg["storage"] = {**cfg.get("storage", {}), "image_dir": str(images)}
    ver = cfg["versions"]["harvester"]
    (images / f"harvester-v{ver}-amd64.iso").write_bytes(b"fake harvester iso")
    for node in build_inventory(cfg)["vm_nodes"]:
        if node["flavor"] == "harvester":
            (images / f"{node['config_iso_name']}.iso").write_bytes(f"cfg {node['name']}".encode())
    (images / "rancher-vda.qcow2").write_bytes(b"QFI\xfb fake rancher image")
    (images / "rancher-cloud-init.iso").write_bytes(b"seed rancher")
    return cfg, images


def _stack(cfg):
    return check_stack(get_profile(cfg["type"]).lever_stack(cfg, SID))


def test_lever_is_allowed_for_harvester_labs_but_not_on_instruqt(lab):
    cfg, _ = lab
    cfg["provisioner"] = "lever"
    _validate_provisioner(cfg, "baremetal")
    with pytest.raises(ConfigError):
        _validate_provisioner(cfg, "instruqt")


def test_harvester_nodes_match_the_ansible_path(lab):
    cfg, images = lab
    stack = _stack(cfg)
    assert stack["v"] == "0.4"
    inv = {n["name"]: n for n in build_inventory(cfg)["vm_nodes"]}
    vms = {vm["name"]: vm for vm in stack["vms"]}
    assert set(vms) == set(inv)
    ver = cfg["versions"]["harvester"]
    iso = images / f"harvester-v{ver}-amd64.iso"
    for name in ("harvester1", "harvester2"):
        vm, node = vms[name], inv[name]
        res = cfg["resources"]["harvester"]
        assert vm["uuid"] == node["uuid"]
        assert vm["memory_mib"] == res["memory_mib"] and vm["vcpus"] == res["vcpu"]
        assert vm["firmware"] == "efi"
        assert vm["start"] is False
        assert vm["serial_log"] == f"/var/log/libvirt/qemu/{name}_serial.log"
        (disk,) = vm["disks"]
        assert disk["size_gib"] == res["disk_gb"] and "image" not in disk
        assert [n["mac"] for n in vm["nics"]] == [
            node[k].lower() for k in ("mgmt_mac", "storage_mac", "migration_mac",
                                      "service1_mac", "service2_mac")]
        assert all(n["model"] == "e1000" and n["network"] == "lab" for n in vm["nics"])
        mgmt = vm["nics"][0]
        assert mgmt["ip"] == node["ip"] and mgmt["boot"] == 2
        assert all("boot" not in n for n in vm["nics"][1:])
        assert vm["cdrom"] == {"url": iso.as_uri(),
                               "sha256": hashlib.sha256(iso.read_bytes()).hexdigest()}
        assert vm["user_data"] == str(images / f"{node['config_iso_name']}.iso")


def test_the_rancher_vm_boots_its_own_image_and_seed(lab):
    cfg, images = lab
    vm = next(v for v in _stack(cfg)["vms"] if v["name"] == "rancher")
    assert vm["start"] is False
    (disk,) = vm["disks"]
    assert disk["image"]["url"] == (images / "rancher-vda.qcow2").as_uri()
    assert vm["user_data"] == str(images / "rancher-cloud-init.iso")
    assert all(n.get("model", "virtio") == "virtio" for n in vm["nics"])


def test_the_lab_network_serves_pxe_like_the_pxe_server_role(lab):
    cfg, _ = lab
    (net,) = _stack(cfg)["networks"]
    assert net["kind"] == "nat" and net["cidr"].startswith("192.168.122.")
    assert net["pxe"]["tftp_root"] == "/var/lib/libvirt/dnsmasq"
    assert net["pxe"]["boot_file"] == "ipxe.efi"
    assert net["pxe"]["script_url"] == "http://192.168.122.1:8080/ipxe/boot.ipxe"
    xml = next(v.decode() for k, v in render(_stack(cfg)).items() if "/network-" in k)
    assert "dhcp-boot=tag:ipxe,http://192.168.122.1:8080/ipxe/boot.ipxe" in xml


def test_a_missing_config_iso_says_which(lab):
    cfg, images = lab
    (images / "harvester-config-node2.iso").unlink()
    with pytest.raises(ConfigError, match="harvester2"):
        _stack(cfg)
