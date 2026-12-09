"""Acceptance: students reach a lab only through the player; nothing else is ever opened to the world. Do not edit the copy."""
from __future__ import annotations

import pytest
import yaml
from click.testing import CliRunner

from rodeo.commands import fleet_cmd, fleet_portal_cmd
from rodeo.commands import fleet_up_cmd as up
from rodeo.config import ConfigError
from rodeo.fleet.inventory import PLAYER_PORT, load_inventory
from rodeo.fleet.student_access import open_access_ports


def _inv(tmp_path, *, player: bool):
    data = {
        "name": "ws", "lab": {"dir": "/root/lab", "profile": "virt-rodeo"},
        "provider": {"type": "aws", "region": "eu-north-1", "subnet_id": "subnet-1",
                     "instance_type": "m8id.8xlarge", "student_access": "open"},
        "hosts": [{"id": "student-01", "ssh": "10.0.0.1", "public_ip": "10.0.0.1"}],
    }
    if not player:
        data["player"] = False
    p = tmp_path / "workshop.yaml"
    p.write_text(yaml.safe_dump(data))
    return load_inventory(p)


def test_with_the_player_only_its_port_opens(tmp_path):
    assert open_access_ports(_inv(tmp_path, player=True)) == (PLAYER_PORT,)


def test_without_the_player_no_ui_port_ever_opens(tmp_path):
    with pytest.raises(ConfigError, match="player"):
        open_access_ports(_inv(tmp_path, player=False))


def test_a_fleet_without_the_player_is_operator_only():
    data = up.build_inventory(profile="virt-workshop", count=2, player=False, portal=False,
                              default_subnet=lambda p, **k: "subnet-d", nearest_region=lambda geo: "eu-north-1")
    assert data["provider"]["student_access"] == "operator"


@pytest.fixture()
def steps(monkeypatch):
    seen: list[str] = []
    for module, names in ((fleet_cmd, ("fleet_provision_cmd", "fleet_deploy_cmd", "fleet_open_access_cmd",
                                       "fleet_access_cmd", "fleet_lab_images_cmd", "fleet_dns_cmd",
                                       "fleet_cert_cmd", "fleet_player_setup_cmd")),
                          (fleet_portal_cmd, ("portal_up_cmd", "portal_publish_cmd", "portal_info_cmd"))):
        for name in names:
            monkeypatch.setattr(module, name, lambda _n=name, **kw: seen.append(_n))
    monkeypatch.setattr(up, "wait_for_labs", lambda *a, **k: seen.append("wait") or ("ok", []))
    monkeypatch.setattr("rodeo.providers.aws.AwsHostProvider.default_subnet", lambda self, p, **k: "subnet-d")
    monkeypatch.setattr("rodeo.fleet.placement.nearest_home_region", lambda geo=None: "eu-west-3")
    return seen


def test_fleet_up_without_the_player_opens_nothing_to_students(tmp_path, steps):
    path = tmp_path / "w" / "workshop.yaml"
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--profile", "virt-workshop",
                                                 "--count", "2", "--no-player", "--no-portal"])
    assert r.exit_code == 0, r.output
    assert "fleet_open_access_cmd" not in steps and "fleet_access_cmd" in steps
    assert load_inventory(path).student_access == "operator"


def test_open_access_command_refuses_a_fleet_without_the_player(tmp_path):
    _inv(tmp_path, player=False)
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["open-access", "-f", str(tmp_path / "workshop.yaml")])
    assert r.exit_code != 0 and "player" in r.output
