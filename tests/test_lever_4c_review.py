"""Acceptance test for slow task lever-4c-review (review #378, task T6 against PR #379).

Only rancher-test flips; the base image is hashed once, not on every rodeo up; stopping
libvirt's default network fails visibly and treats an absent network as fine; and
rodeo clean of a lever lab brings default back up for the Ansible path.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from rodeo import lab_stack as ls
from rodeo.commands import clean as clean_mod
from rodeo.config import ConfigError, _validate_provisioner
from rodeo.profiles import get_profile
from tests.test_clean_lever import SID, FakeLv, lab, lever_calls, with_stack_id  # noqa: F401
from tests.test_lever_vms_payload import ROLE, runs

REPO = Path(__file__).resolve().parent.parent


def test_rancher_labs_flip_off_instruqt_only():
    for name in ("rancher", "rancher-test"):
        assert get_profile(name).lever_vms is True
        _validate_provisioner({"type": name, "provisioner": "lever"}, "baremetal")
        with pytest.raises(ConfigError, match="instruqt"):
            _validate_provisioner({"type": name, "provisioner": "lever"}, "instruqt")


# Bundled plans move to lever one by one, each after its own smoke (docs/design/lever-plan.md).
ON_LEVER = {"rancher-lab-config", "rancher-test", "virt-workshop-2n", "virt-rodeo",
            "harvester-2n", "harvester-lab-config", "harvester-ha-config", "virt-workshop",
            "suse-edge", "suse-telco"}


def test_bundled_plans_use_lever_only_where_their_smoke_passed():
    from rodeo.config import _validate_provisioner

    for plan_file in sorted((REPO / "rodeo/data/examples").glob("*/rodeo-plan.yaml")):
        plan = yaml.safe_load(plan_file.read_text())
        name = plan_file.parent.name
        want = "lever" if name in ON_LEVER else "ansible"
        assert plan.get("provisioner", "ansible") == want, name
        if want == "lever":
            _validate_provisioner(plan, plan.get("deployment_target", "baremetal"))


def test_base_image_is_hashed_once_until_it_changes(tmp_path, monkeypatch):
    img = tmp_path / "downstream-base.qcow2"
    img.write_bytes(b"x" * 4096)
    calls = []
    real = ls._sha256
    monkeypatch.setattr(ls, "_sha256", lambda p: calls.append(p) or real(p))
    first = ls.image_sha256(img)
    assert ls.image_sha256(img) == first
    assert len(calls) == 1
    img.write_bytes(b"y" * 8192)
    second = ls.image_sha256(img)
    assert second != first and len(calls) == 2
    assert second == real(img)


def _tasks(file):
    return yaml.safe_load((ROLE / file).read_text())


def test_stopping_default_fails_visibly_and_absent_is_fine():
    tasks = _tasks("images.yml")
    lever_tasks = [t for t in tasks if "lever_provisioned" in str(t.get("when", ""))]
    assert lever_tasks
    for t in lever_tasks:
        assert str(t.get("failed_when", "")).lower() not in ("false", "no"), t["name"]
    stop = next(t for t in tasks if (t.get("community.libvirt.virt_net") or {}).get("state") == "inactive")
    listing = next(t for t in tasks if (t.get("community.libvirt.virt_net") or {}).get("command") == "list_nets")
    assert tasks.index(listing) < tasks.index(stop)
    assert listing.get("register") == "libvirt_nets"
    base = {"lever_provisioned": True, "libvirt_network_name": "default",
            "default_net_domains": {"stdout": ""}}
    assert runs(stop, **base, libvirt_nets={"list_nets": ["default", "other"]})
    assert not runs(stop, **base, libvirt_nets={"list_nets": ["other"]})
    assert not runs(stop, lever_provisioned=False, libvirt_network_name="default",
                    libvirt_nets={"list_nets": ["default"]})


class NetLv(FakeLv):
    nets = {"default": {"active": False, "autostart": False}}

    def net_xml(self, name="default"):
        return "<network/>" if name in NetLv.nets else None

    def net_is_active(self, name="default"):
        return NetLv.nets[name]["active"]

    def net_start(self, name="default"):
        FakeLv.calls.append(("net_start", name))
        NetLv.nets[name]["active"] = True

    def net_set_autostart(self, name="default", enabled=True):
        FakeLv.calls.append(("net_autostart", name, enabled))
        NetLv.nets[name]["autostart"] = enabled


@pytest.fixture
def netlv(lever_calls, monkeypatch):  # noqa: F811
    NetLv.nets = {"default": {"active": False, "autostart": False}}
    monkeypatch.setattr(clean_mod, "LibvirtDriver", NetLv)
    return lever_calls


def _clean(d):
    return CliRunner().invoke(clean_mod.clean_cmd, ["--yes", "--hard", "--config-dir", str(d)])


def test_clean_of_a_lever_lab_brings_default_back(tmp_path, netlv):
    d = lab(tmp_path, "lvbm", type="rancher-test", provisioner="lever")
    with_stack_id("lvbm", SID)
    result = _clean(d)
    assert result.exit_code == 0, result.output
    assert NetLv.nets["default"] == {"active": True, "autostart": True}
    lever_at = FakeLv.calls.index(("lever", SID))
    assert FakeLv.calls.index(("net_start", "default")) > lever_at


def test_clean_of_an_ansible_lab_leaves_default_alone(tmp_path, netlv):
    d = lab(tmp_path, "plain", type="rancher-test")
    with_stack_id("plain", SID)
    _clean(d)
    assert ("net_autostart", "default", True) not in FakeLv.calls


def test_no_restore_when_lever_destroy_failed(tmp_path, netlv):
    from rodeo.lever.errors import LeverError

    _, err = netlv
    err.append(LeverError("boom"))
    d = lab(tmp_path, "lvbm", type="rancher-test", provisioner="lever")
    with_stack_id("lvbm", SID)
    _clean(d)
    assert ("net_autostart", "default", True) not in FakeLv.calls


def test_no_restore_when_default_is_absent(tmp_path, netlv):
    NetLv.nets = {}
    d = lab(tmp_path, "lvbm", type="rancher-test", provisioner="lever")
    with_stack_id("lvbm", SID)
    result = _clean(d)
    assert result.exit_code == 0, result.output
    assert not [c for c in FakeLv.calls if c[0].startswith("net_")]
