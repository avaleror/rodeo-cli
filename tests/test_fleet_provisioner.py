"""fleet up --provisioner lever: kept in workshop.yaml, checked, passed to each host's rodeo up."""
from __future__ import annotations

import pytest
import yaml

from rodeo.config import ConfigError
from rodeo.fleet.deploy import start_up_script
from rodeo.fleet.inventory import load_inventory
from rodeo.fleet.sync import sync_script
from tests.test_fleet_up_remember import SHA, _new, _resume, calls  # noqa: F401


def test_flag_is_kept_and_resumes(tmp_path, calls):  # noqa: F811
    path = _new(tmp_path, "--track-ref", SHA, "--provisioner", "lever")
    assert yaml.safe_load(path.read_text())["lab"]["provisioner"] == "lever"
    assert load_inventory(path).provisioner == "lever"
    assert _resume(path).exit_code == 0
    assert load_inventory(path).provisioner == "lever"


def test_unset_is_not_written_and_left_to_the_plan(tmp_path, calls):  # noqa: F811
    path = _new(tmp_path, "--track-ref", SHA)
    assert "provisioner" not in yaml.safe_load(path.read_text())["lab"]
    assert load_inventory(path).provisioner == ""


def _inv(tmp_path, **lab):
    data = {"name": "w", "lab": {"profile": "virt-rodeo", "dir": "/root/rodeo-lab", **lab},
            "hosts": [{"id": "h1", "ssh": "root@10.0.0.1"}]}
    path = tmp_path / "workshop.yaml"
    path.write_text(yaml.safe_dump(data))
    return load_inventory(path)


def test_hosts_get_the_flag_only_under_lever(tmp_path):
    lever = _inv(tmp_path, provisioner="lever")
    assert "--provisioner lever" in start_up_script(lever, "s")
    assert "--provisioner lever" in sync_script(lever)
    plain = _inv(tmp_path)
    assert "--provisioner" not in start_up_script(plain, "s")
    assert "--provisioner" not in sync_script(plain)


@pytest.mark.parametrize("lab, msg", [
    ({"provisioner": "terraform"}, "lab.provisioner must be one of"),
    ({"provisioner": "lever", "profile": "kvm-hosts"}, "not available for type"),
    ({"provisioner": "lever", "target": "instruqt"}, "instruqt"),
])
def test_bad_values_are_refused(tmp_path, lab, msg):
    with pytest.raises(ConfigError, match=msg):
        _inv(tmp_path, **lab)


def test_an_explicit_ansible_reaches_the_host_and_unset_leaves_it_to_the_plan(tmp_path):
    ans = _inv(tmp_path, provisioner="ansible")
    assert ans.provisioner == "ansible"
    assert "--provisioner ansible" in start_up_script(ans, "s")
    assert "--provisioner ansible" in sync_script(ans)
    assert _inv(tmp_path).provisioner == ""
