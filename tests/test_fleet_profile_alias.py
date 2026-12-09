"""Issue #223: lab profiles whose public name points at another example
directory (``rancher`` -> ``rancher-lab-config``) find their player.yaml, and
a fleet without lab.components shows only the UIs that player.yaml lists."""
from __future__ import annotations

import json

import pytest
import yaml

from rodeo.config import ConfigError
from rodeo.fleet import portal as fp
from rodeo.fleet.access import access_for_host
from rodeo.fleet.inventory import load_inventory, runs_player, ui_components
from rodeo.fleet.player import player_profile, setup_argv
from rodeo.fleet.student_access import open_access_ports, student_ports
from rodeo.player.profile import example_name, has_profile, load
from tests.test_fleet_portal import _publish_env


def _inv(tmp_path, profile, **extra):
    data = {
        "name": "ws", "lab": {"dir": "/root/lab", "profile": profile},
        "provider": {"type": "aws", "region": "eu-north-1", "subnet_id": "subnet-1",
                     "instance_type": "m8id.8xlarge"},
        "hosts": [{"id": "s1", "ssh": "10.0.0.1", "public_ip": "10.0.0.1"}],
        **extra,
    }
    p = tmp_path / "workshop.yaml"
    p.write_text(yaml.safe_dump(data))
    return load_inventory(p)


def test_public_profile_names_resolve_to_their_example_dir():
    assert example_name("rancher") == "rancher-lab-config"
    assert example_name("virt-workshop") == "virt-workshop"
    assert has_profile("rancher")
    assert [u.key for u in load("rancher").uis] == ["rancher"]


def test_rancher_fleet_runs_the_player_with_rancher_only(tmp_path):
    inv = _inv(tmp_path, "rancher")
    assert runs_player(inv)
    assert [u.key for u in player_profile(inv).uis] == ["rancher"]
    assert "--profile" in setup_argv(inv, inv.hosts[0], None)
    assert open_access_ports(inv) == (443,)


def test_rancher_fleet_without_the_player_opens_rancher_only(tmp_path):
    inv = _inv(tmp_path, "rancher", player=False)
    assert ui_components(inv) == ["rancher"]
    assert student_ports(inv) == {"rancher": inv.rancher_ui_port}
    with pytest.raises(ConfigError, match="player"):  # students only come in through the player
        open_access_ports(inv)
    acc = access_for_host(inv, inv.hosts[0])
    assert acc.harvester_url is None and acc.rancher_url


def test_virt_workshop_without_components_keeps_both_uis(tmp_path):
    inv = _inv(tmp_path, "virt-workshop", player=False)
    assert set(student_ports(inv)) == {"harvester", "rancher"}
    with pytest.raises(ConfigError, match="player"):  # students only come in through the player
        open_access_ports(inv)


def test_profile_without_player_yaml_and_explicit_components_are_unchanged(tmp_path):
    assert ui_components(_inv(tmp_path, "harvester-ha", player=False)) is None
    inv = _inv(tmp_path, "rancher", player=False, lab={"dir": "/root/lab", "profile": "rancher",
                                                       "components": ["harvester", "rancher"]})
    assert ui_components(inv) == ["harvester", "rancher"]


def test_publish_for_a_rancher_player_fleet_has_the_link_and_no_harvester(tmp_path, monkeypatch):
    _, pushed = _publish_env(tmp_path, monkeypatch, ready=True, player=True)
    p = tmp_path / "workshop.yaml"
    data = yaml.safe_load(p.read_text())
    data["lab"]["profile"] = "rancher"
    p.write_text(yaml.safe_dump(data))
    rows = fp.portal_publish(load_inventory(p))
    lab = json.loads(pushed["stdin"])[0]
    assert rows[0].ready
    assert "player_url" in lab["data"] and "components" not in lab["data"]
