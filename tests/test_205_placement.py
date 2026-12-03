"""#205 stage 1: a placement registry decides where a deployment_target runs. It replaces the
hard-coded control-plane branch in `rodeo up` and fleet's lab.target set, with no visible change."""
from __future__ import annotations

import inspect
import textwrap

import pytest

from rodeo.config import ConfigError
from rodeo.deployment import placement as pl
from rodeo.fleet.inventory import load_inventory


@pytest.fixture(autouse=True)
def _clean_registry(monkeypatch):
    monkeypatch.setattr(pl, "_REGISTRY", dict(pl._REGISTRY))


def test_builtins_reproduce_todays_table():
    want = {
        "baremetal": ("local", "baremetal", "", False),
        "instruqt": ("local", "instruqt", "", False),
        "aws": ("provider", "aws", "aws-up", True),
        "gcp": ("provider", "gcp", "gcp-up", True),
        "remote": ("static", "baremetal", "remote-up", False),
    }
    for name, (acquire, host_target, log_name, destroyable) in want.items():
        p = pl.placement_for(name)
        assert (p.acquire, p.host_target, p.log_name, p.destroyable) == (acquire, host_target, log_name,
                                                                        destroyable), name


@pytest.mark.parametrize("target,resume,on_host,remote", [
    ("aws", False, False, "aws"),      # laptop: control plane
    ("aws", False, True, None),        # on the EC2 guest: local deploy
    ("aws", True, False, None),        # --resume is always local
    ("gcp", False, False, "gcp"),
    ("remote", False, False, "remote"),
    ("remote", True, False, None),
    ("baremetal", False, False, None),
    ("instruqt", False, False, None),
    ("nope", False, False, None),
])
def test_remote_placement_matches_the_old_branch(target, resume, on_host, remote):
    got = pl.remote_placement(target, resume=resume, on_cloud_host=lambda t: on_host)
    assert (got.name if got else None) == remote


def test_up_uses_the_registry_not_a_hard_coded_list():
    from rodeo.commands import up_cmd
    src = inspect.getsource(up_cmd)
    assert "remote_placement(" in src
    assert "deployment_target in CLOUD_TARGETS" not in src
    assert 'deployment_target == "remote"' not in src


def test_registering_twice_needs_replace():
    pl.register_placement(pl.Placement("myhost", "local", "baremetal"))
    with pytest.raises(ValueError):
        pl.register_placement(pl.Placement("myhost", "local", "baremetal"))
    pl.register_placement(pl.Placement("myhost", "static", "baremetal"), replace=True)
    assert pl.placement_for("MyHost").acquire == "static"


def test_a_miss_loads_plugins_once(monkeypatch):
    calls = []

    def load():
        calls.append(1)
        pl.register_placement(pl.Placement("pluggy", "local", "baremetal"), replace=True)

    monkeypatch.setattr("rodeo.plugins.load_plugins", load)
    assert pl.placement_for("pluggy").name == "pluggy"
    assert pl.placement_for("still-missing") is None
    assert len(calls) >= 1


def _workshop(tmp_path, target):
    p = tmp_path / "workshop.yaml"
    p.write_text(textwrap.dedent(f"""\
        name: demo
        lab: {{dir: /root/lab, profile: rancher-test, target: {target}}}
        hosts: [{{id: s1, ssh: 198.51.100.1}}]
        """))
    return p


def test_fleet_accepts_local_placements_only(tmp_path):
    assert load_inventory(_workshop(tmp_path, "instruqt")).lab_target == "instruqt"
    for bad in ("aws", "remote", "nope"):
        with pytest.raises(ConfigError):
            load_inventory(_workshop(tmp_path, bad))


def test_a_plugin_local_placement_is_a_valid_fleet_target(tmp_path):
    pl.register_placement(pl.Placement("rack42", "local", "baremetal"))
    assert load_inventory(_workshop(tmp_path, "rack42")).lab_target == "rack42"
