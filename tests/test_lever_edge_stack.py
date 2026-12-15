"""suse-edge on provisioner lever: rancher and eib from their Ansible-built images and
seeds, the edge nodes created once (blank disk, UEFI, TPM, not started)."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from rodeo.commands.pull_edge_image_cmd import _vda_to
from rodeo.config import _validate_provisioner, load_config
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
    cfg = load_config("rodeo-plan.yaml", config_dir=str(EXAMPLES / "suse-edge"))
    cfg["storage"] = {**cfg.get("storage", {}), "image_dir": str(images)}
    for vm in ("rancher", "eib"):
        (images / f"{vm}-vda.qcow2").write_bytes(f"QFI\xfb {vm}".encode())
        (images / f"{vm}-cloud-init.iso").write_bytes(f"seed {vm}".encode())
    return cfg, images


def _stack(cfg):
    return check_stack(get_profile("suse-edge").lever_stack(cfg, SID))


def _vms(stack):
    return {vm["name"]: vm for vm in stack["vms"]}


def test_suse_edge_accepts_lever_off_instruqt_only():
    assert get_profile("suse-edge").lever_vms is True
    _validate_provisioner({"type": "suse-edge", "provisioner": "lever"}, "baremetal")
    with pytest.raises(Exception, match="instruqt"):
        _validate_provisioner({"type": "suse-edge", "provisioner": "lever"}, "instruqt")


def test_every_inventory_node_is_in_the_stack_with_its_identity(lab):
    cfg, _ = lab
    stack = _stack(cfg)
    assert stack["v"] == "0.5"
    inv = {n["name"]: n for n in build_inventory(cfg)["vm_nodes"]}
    vms = _vms(stack)
    assert set(vms) == set(inv)
    for name, node in inv.items():
        assert vms[name]["uuid"] == node["uuid"]
        assert vms[name]["nics"][0]["mac"] == node["mgmt_mac"].lower()


def test_rancher_and_eib_boot_their_own_image_and_seed(lab):
    cfg, images = lab
    vms = _vms(_stack(cfg))
    for vm in ("rancher", "eib"):
        assert vms[vm]["disks"][0]["image"]["url"] == (images / f"{vm}-vda.qcow2").as_uri()
        assert vms[vm]["user_data"] == str(images / f"{vm}-cloud-init.iso")
        assert "reconcile" not in vms[vm]
    assert vms["eib"]["firmware"] == "efi"
    assert vms["rancher"].get("firmware", "bios") == "bios"


def test_edge_nodes_are_created_once_blank_with_uefi_and_tpm(lab):
    cfg, _ = lab
    stack = _stack(cfg)
    edges = [vm for vm in stack["vms"] if vm["name"].startswith("edge")]
    assert len(edges) == 4
    for vm in edges:
        assert vm["reconcile"] == "create" and vm["tpm"] is True
        assert vm["start"] is False and vm["firmware"] == "efi"
        assert "image" not in vm["disks"][0] and "user_data" not in vm
    xml = next(v.decode() for k, v in render(stack).items() if k.endswith("domain-edge1.xml"))
    assert "<tpm model='tpm-crb'>" in xml


def test_a_missing_eib_image_is_a_clear_error(lab):
    cfg, images = lab
    (images / "eib-vda.qcow2").unlink()
    with pytest.raises(Exception, match="eib-vda.qcow2 is missing"):
        get_profile("suse-edge").lever_stack(cfg, SID)


LEVER_VDA = """<domain><devices>
<disk type='volume' device='disk'><driver name='qemu' type='qcow2' cache='none'/>
<source pool='lever' volume='abcd-edge1-root.qcow2'/><target dev='vda' bus='virtio'/>
<boot order='1'/></disk></devices></domain>"""


def test_pull_edge_image_points_a_lever_vda_at_the_pulled_disk(tmp_path):
    root = ET.fromstring(LEVER_VDA)
    disk = tmp_path / "edge1-vda.qcow2"
    assert _vda_to(root, disk) is True
    el = root.find("./devices/disk")
    assert el.get("type") == "file"
    assert el.find("source").attrib == {"file": str(disk)}
    assert el.find("driver").get("type") == "qcow2"
    assert el.find("boot").get("order") == "1"
    assert _vda_to(root, disk) is False  # already there: no redefine


def test_clean_removes_the_hash_cache_of_every_base_image_lever_reads():
    import inspect

    from rodeo.commands import clean

    src = inspect.getsource(clean)
    for side in ("downstream-base.qcow2.sha256", "rancher-vda.qcow2.sha256",
                 "eib-vda.qcow2.sha256", "harvester-v*-amd64.iso.sha256", "SL-Micro*.raw.sha256"):
        assert f'"{side}"' in src
