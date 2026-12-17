"""suse-telco on provisioner lever: mgmt from the SL Micro base image with its combustion
seed, the site hosts created once (blank disk, UEFI, not started) for Metal3."""
from __future__ import annotations

from pathlib import Path

import pytest

from rodeo.config import _validate_provisioner, load_config
from rodeo.inventory import build_inventory
from rodeo.lever.schema import check_stack
from rodeo.profiles import get_profile
from rodeo.profiles.suse_telco import resolve_edition

EXAMPLES = Path(__file__).resolve().parent.parent / "rodeo/data/examples"
SID = "4f6a8c2e-1b3d-4e5f-8a7b-9c0d1e2f3a4b"


@pytest.fixture
def lab(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    cfg = load_config("rodeo-plan.yaml", config_dir=str(EXAMPLES / "suse-telco"))
    cfg["storage"] = {**cfg.get("storage", {}), "image_dir": str(images)}
    telco = cfg.setdefault("telco", {})
    telco["base_image"] = {**(telco.get("base_image") or {}),
                           "path": str(images / "SL-Micro.raw.xz")}
    raw = images / "SL-Micro.raw"
    assert resolve_edition(cfg)["base_image"]["path"] == f"{raw}.xz"
    raw.write_bytes(b"raw SL Micro")
    (images / "mgmt-combustion.iso").write_bytes(b"combustion")
    return cfg, images, raw


def test_suse_telco_accepts_lever_off_instruqt_only():
    assert get_profile("suse-telco").lever_vms is True
    _validate_provisioner({"type": "suse-telco", "provisioner": "lever"}, "baremetal")
    with pytest.raises(Exception, match="instruqt"):
        _validate_provisioner({"type": "suse-telco", "provisioner": "lever"}, "instruqt")


def test_the_telco_stack(lab):
    cfg, images, raw = lab
    stack = check_stack(get_profile("suse-telco").lever_stack(cfg, SID))
    assert stack["v"] == "0.5"
    vms = {vm["name"]: vm for vm in stack["vms"]}
    inv = {n["name"]: n for n in build_inventory(cfg)["vm_nodes"]}
    assert set(vms) == set(inv)
    mgmt = vms.pop("mgmt")
    assert mgmt["disks"][0]["image"]["url"] == raw.as_uri()
    assert mgmt["user_data"] == str(images / "mgmt-combustion.iso")
    assert mgmt["firmware"] == "efi" and "reconcile" not in mgmt
    assert vms, "the example plan has site hosts"
    for vm in vms.values():
        assert vm["reconcile"] == "create" and vm["start"] is False
        assert vm["firmware"] == "efi" and "tpm" not in vm
        assert "image" not in vm["disks"][0] and "user_data" not in vm


def test_lever_network_name_reaches_bmc_but_not_the_vms_role():
    import inspect

    from rodeo.engine import runner

    src = inspect.getsource(runner)
    assert 'vars_data["bmc_network_name"]' in src
    assert 'vars_data["libvirt_network_name"]' not in src
    bmc = (Path(runner.__file__).parent.parent / "data/ansible/roles/bmc/tasks/main.yml").read_text()
    assert "bmc_network_name" in bmc


def test_sushy_uses_levers_pool_on_lever_labs():
    """sushy-tools looks up a 'default' pool for virtual media unless told otherwise, and
    lever labs only have lever's pool: telco site-host inspection failed on AWS (v0.48.0)."""
    import inspect

    import jinja2

    from rodeo.engine import runner
    from rodeo.lever.render import POOL

    assert 'vars_data["bmc_storage_pool"] = POOL' in inspect.getsource(runner)
    role = Path(runner.__file__).parent.parent / "data/ansible/roles/bmc"
    assert "bmc_storage_pool: default" in (role / "defaults/main.yml").read_text()
    env = jinja2.Environment()
    env.filters["to_json"] = __import__("json").dumps
    tpl = env.from_string((role / "templates/sushy-emulator.conf.j2").read_text())
    conf = tpl.render(bmc_listen_ip="192.168.122.1", bmc_port=8000, bmc_libvirt_uri="qemu:///system",
                      bmc_allowed_instances=[], bmc_storage_pool=POOL)
    assert f"SUSHY_EMULATOR_STORAGE_POOL = '{POOL}'" in conf
