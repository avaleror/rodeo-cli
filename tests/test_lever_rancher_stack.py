"""Acceptance test for slow task lever-rancher-stack (lever phase 4c, part 1).

rancher and rancher-test labs describe their VMs, disks and network as a lever
stack (contract v0.3) that matches what the Ansible path builds today: same
domain names, UUIDs, MACs, IPs, sizes, disk and clock tuning, and DNS names.
"""
from __future__ import annotations

import hashlib
import ipaddress
from pathlib import Path

import pytest

from rodeo.config import _validate_provisioner, load_config
from rodeo.engine.libvirt import plan_from_domain_xml
from rodeo.inventory import build_inventory
from rodeo.lever.render import render
from rodeo.lever.schema import check_stack
from rodeo.profiles import get_profile

EXAMPLES = Path(__file__).resolve().parent.parent / "rodeo/data/examples"
SID = "4f6a8c2e-1b3d-4e5f-8a7b-9c0d1e2f3a4b"


@pytest.fixture
def lab(tmp_path):
    """The rancher-test example plan, with its image dir in tmp_path holding a fake
    base image and fake seeds (lever_stack hashes the base image)."""
    images = tmp_path / "images"
    images.mkdir()
    cfg = load_config("rodeo-plan.yaml", config_dir=str(EXAMPLES / "rancher-test"))
    cfg["storage"] = {**cfg.get("storage", {}), "image_dir": str(images)}
    (images / "downstream-base.qcow2").write_bytes(b"QFI\xfb fake base image")
    (images / "rancher-cloud-init.iso").write_bytes(b"seed rancher")
    for node in ("k3s", "rke2"):
        (images / f"{node}-cloud-init.iso").write_bytes(f"seed {node}".encode())
    return cfg, images


def stack_of(cfg):
    return get_profile(cfg["type"]).lever_stack(cfg, SID)


def test_rancher_profiles_can_use_lever(lab):
    cfg, _ = lab
    for name in ("rancher", "rancher-test"):
        assert get_profile(name).lever_vms is True
        _validate_provisioner({"type": name, "provisioner": "lever"}, "baremetal")
    for name in ("suse-virt", "suse-edge", "suse-telco"):
        assert get_profile(name).lever_vms is False


def test_stack_is_valid_v03(lab):
    cfg, _ = lab
    stack = check_stack(stack_of(cfg))
    assert stack["v"] == "0.3"
    assert stack["id"] == SID
    assert stack["name"] == "rancher-test"
    assert stack["owner"] == "rodeo"
    assert stack["host"]
    render(stack)


def test_network_matches_the_default_network(lab):
    cfg, _ = lab
    (net,) = stack_of(cfg)["networks"]
    assert net["name"] == "lab"
    assert net["kind"] == "nat"
    assert net["cidr"] == "192.168.122.0/24"
    assert net["domain"] == "rodeo.lab"
    names = {(h["ip"], h["hostname"]) for h in net.get("dns_hosts", [])}
    assert ("192.168.122.10", "virtualization.rodeo.lab") in names


def test_vms_keep_todays_identity(lab):
    cfg, _ = lab
    nodes = {n["name"]: n for n in build_inventory(cfg)["vm_nodes"]}
    vms = {vm["name"]: vm for vm in stack_of(cfg)["vms"]}
    assert list(vms) == ["rancher", "k3s", "rke2"]
    for name, vm in vms.items():
        node = nodes[name]
        assert vm["domain"] == name
        assert vm["uuid"] == node["uuid"]
        (nic,) = vm["nics"]
        assert nic == {"name": "mgmt", "network": "lab", "mac": node["mgmt_mac"].lower(),
                       "ip": node["ip"]}
        assert ipaddress.ip_address(nic["ip"]) in ipaddress.ip_network("192.168.122.0/24")
        assert vm.get("autostart", False) is False
        assert vm.get("firmware", "bios") == "bios"
        assert plan_from_domain_xml(vm["description"]) == "rancher-test"


def test_sizes_come_from_the_plan_resources(lab):
    cfg, _ = lab
    res = cfg["resources"]
    vms = {vm["name"]: vm for vm in stack_of(cfg)["vms"]}
    for name, flavor in (("rancher", "rancher"), ("k3s", "k3s-node"), ("rke2", "rke2-node")):
        vm = vms[name]
        assert vm["memory_mib"] == res[flavor]["memory_mib"]
        assert vm["vcpus"] == res[flavor]["vcpu"]
        (disk,) = vm["disks"]
        assert disk["name"] == "root"
        assert disk["size_gib"] == res[flavor]["disk_gb"]


def test_disks_and_seeds_come_from_the_ansible_payload(lab):
    cfg, images = lab
    base = images / "downstream-base.qcow2"
    sha = hashlib.sha256(base.read_bytes()).hexdigest()
    vms = {vm["name"]: vm for vm in stack_of(cfg)["vms"]}
    for name, vm in vms.items():
        assert vm["disks"][0]["image"] == {"url": base.as_uri(), "sha256": sha}
        seed = "rancher-cloud-init.iso" if name == "rancher" else f"{name}-cloud-init.iso"
        assert vm["user_data"] == str(images / seed)


def test_tuning_matches_the_ansible_template(lab):
    """vm.xml.j2 sets cache, io and iothread on the disk and the kvm timers. The plan's
    libvirt.disk_cache / disk_io win when set, as in the template."""
    cfg, _ = lab
    for vm in stack_of(cfg)["vms"]:
        assert vm.get("iothread", True) is True
        assert vm.get("clock", "tuned") == "tuned"
        disk = vm["disks"][0]
        assert disk.get("cache", "none") == "none"
        assert disk.get("io", "native") == "native"
    cfg["libvirt"] = {**cfg.get("libvirt", {}), "disk_cache": "writeback", "disk_io": "threads"}
    for vm in stack_of(cfg)["vms"]:
        assert (vm["disks"][0]["cache"], vm["disks"][0]["io"]) == ("writeback", "threads")


def test_a_missing_base_image_is_a_clear_error(lab):
    cfg, images = lab
    (images / "downstream-base.qcow2").unlink()
    with pytest.raises(Exception, match="downstream-base.qcow2"):
        stack_of(cfg)


def test_stack_name_is_safe_for_any_plan_name(lab):
    cfg, _ = lab
    cfg["name"] = "My_Lab.2026-very-long-name-for-a-workshop-room"
    stack = check_stack(stack_of(cfg))
    assert len(stack["name"]) <= 32
    assert stack["name"][0].isalnum() and stack["name"] == stack["name"].lower()
    for vm in stack["vms"]:
        assert plan_from_domain_xml(vm["description"]) == cfg["name"]
