"""Acceptance: the student portal never publishes admin URLs or passwords. Do not edit the copy."""
from __future__ import annotations

import json

import pytest
import yaml
from click.testing import CliRunner

from rodeo.commands import fleet_cmd, fleet_portal_cmd
from rodeo.commands import fleet_up_cmd as up
from rodeo.config import ConfigError
from rodeo.fleet import portal as fp
from rodeo.fleet.inventory import load_inventory
from rodeo.fleet.ssh_exec import RemoteResult

SECRET = "s3cret-admin-pw-0123456789"


def _inv(tmp_path, *, player: bool):
    data = {
        "name": "ws", "lab": {"dir": "/root/lab", "profile": "virt-rodeo"},
        "provider": {"type": "aws", "region": "eu-north-1", "subnet_id": "subnet-1",
                     "instance_type": "m8id.8xlarge", "student_access": "open"},
        "portal": {"enabled": True, "ssh": "10.9.9.9", "public_ip": "10.9.9.9"},
        "hosts": [{"id": "student-01", "ssh": "10.0.0.1", "public_ip": "10.0.0.1"}],
    }
    if not player:
        data["player"] = False
    p = tmp_path / "workshop.yaml"
    p.write_text(yaml.safe_dump(data))
    return load_inventory(p)


def _fake(tmp_path, monkeypatch):
    pushed: list = []

    class R:
        ready, reason = True, None

    monkeypatch.setattr(fp, "_check_host", lambda *a, **k: R())

    def fake_remote(inventory, host, argv, *, timeout=120.0, as_root=True, stdin=None):
        if host.id == "portal":
            pushed.append(stdin or "")
            return RemoteResult(host.id, 0, '{"imported": 1}\n', "")
        if argv[:2] == ["python3", "-c"]:
            return RemoteResult(host.id, 0, json.dumps({"harvester_admin_password": SECRET,
                                                        "rancher_admin_password": SECRET}), "")
        return RemoteResult(host.id, 0, "", "")

    monkeypatch.setattr(fp, "run_remote", fake_remote)
    monkeypatch.setattr("rodeo.paths.rodeo_dir", lambda: tmp_path / "rodeo")
    return pushed


def test_publish_refuses_a_fleet_without_the_player(tmp_path, monkeypatch):
    pushed = _fake(tmp_path, monkeypatch)
    with pytest.raises(ConfigError, match="player"):
        fp.portal_publish(_inv(tmp_path, player=False))
    assert not any(SECRET in s or "components" in s for s in pushed)


def test_no_published_lab_ever_carries_admin_credentials(tmp_path, monkeypatch):
    pushed = _fake(tmp_path, monkeypatch)
    try:
        fp.portal_publish(_inv(tmp_path, player=False))
    except ConfigError:
        pass
    try:
        fp.portal_publish(_inv(tmp_path, player=True))  # no player link on the lab: not ready
    except ConfigError:
        pass
    assert not any(SECRET in s or "components" in s for s in pushed)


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


def test_fleet_up_with_a_portal_and_no_player_stops_before_provisioning(tmp_path, steps):
    path = tmp_path / "w" / "workshop.yaml"
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--profile", "virt-workshop",
                                                 "--count", "2", "--no-player"])
    assert r.exit_code != 0 and steps == []
    assert "player" in r.output and "portal" in r.output


def test_fleet_up_without_player_and_without_portal_still_runs(tmp_path, steps):
    path = tmp_path / "w" / "workshop.yaml"
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--profile", "virt-workshop",
                                                 "--count", "2", "--no-player", "--no-portal"])
    assert r.exit_code == 0, r.output
    assert steps[0] == "fleet_provision_cmd" and "portal_publish_cmd" not in steps
