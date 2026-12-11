"""Cases around lever-vms-payload the acceptance test does not pin."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from rodeo.engine.runner import DeployRunner
from tests.conftest import drain
from tests.test_lever_vms_payload import FakeLv

ROLE = Path(__file__).resolve().parent.parent / "rodeo/data/ansible/roles/vms/tasks"


def test_images_starts_with_refuse_then_stop_and_never_undefines():
    names = [t["name"] for t in yaml.safe_load((ROLE / "images.yml").read_text())]
    assert names[:4] == [
        "List running domains attached to libvirt's default network",
        "Fail if running domains use libvirt's default network",
        "List libvirt networks (an absent default network needs no stop)",
        "Stop libvirt's default network (lever's lab network reuses its range)",
    ]
    for f in ROLE.glob("*.yml"):
        for t in yaml.safe_load(f.read_text()) or []:
            mod = t.get("community.libvirt.virt_net")
            if isinstance(mod, dict) and t.get("when") == "lever_provisioned | default(false) | bool":
                assert mod.get("state") != "absent"
                assert mod.get("command") != "undefine"


def test_refusal_lists_only_domains_on_the_network_and_names_them():
    tasks = {t["name"]: t for t in yaml.safe_load((ROLE / "images.yml").read_text())}
    script = tasks["List running domains attached to libvirt's default network"]["ansible.builtin.shell"]
    assert "--state-running" in script and "domiflist" in script
    assert "libvirt_network_name" in script
    fail = tasks["Fail if running domains use libvirt's default network"]
    assert "default_net_domains.stdout_lines" in fail["ansible.builtin.fail"]["msg"]
    assert fail["when"][0] == "lever_provisioned | default(false) | bool"


@pytest.mark.parametrize("prov", [None, "lever"])
def test_boot_still_starts_the_vms(monkeypatch, prov):
    import rodeo.engine.libvirt as lvmod

    FakeLv.log = []
    monkeypatch.setattr(lvmod, "LibvirtDriver", FakeLv)
    monkeypatch.setattr(DeployRunner, "_start_firewalld", lambda self: iter(()))
    cfg = {"type": "rancher-test", "name": "rt", "vms": {"rancher": {}}, "ansible": {"inventory": "inv"}}
    if prov:
        cfg["provisioner"] = prov
    r = DeployRunner(cfg, Path("."), install_collections=False, reconcile=False)
    drain(r.stream_boot())
    assert r._last_rc == 0
    # No provisioner key means ansible: default comes up as before.
    assert (("net_start", "default") in FakeLv.log) is (prov is None)
