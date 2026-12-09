"""Acceptance: fleet up on AWS uses rodeocli.com by default; sslip.io only with --test-mode. Do not edit the copy."""
from __future__ import annotations

import pytest
import yaml
from click.testing import CliRunner

from rodeo.commands import fleet_cmd, fleet_portal_cmd
from rodeo.commands import fleet_up_cmd as up
from rodeo.config import ConfigError


def _subnet(provider, *, instance_type=""):
    return "subnet-default"


def test_build_inventory_defaults_to_rodeocli_com():
    data = up.build_inventory(profile="virt-workshop", count=2, default_subnet=_subnet,
                              nearest_region=lambda geo: "eu-north-1")
    assert data["player"] == {"domain": "rodeocli.com"}


def test_given_domain_and_test_mode_and_no_player_are_kept():
    common = dict(profile="virt-workshop", count=2, default_subnet=_subnet, nearest_region=lambda geo: "eu-north-1")
    assert up.build_inventory(player_domain="labs.example.org", **common)["player"] == {"domain": "labs.example.org"}
    assert "player" not in up.build_inventory(test_mode=True, **common)
    assert up.build_inventory(player=False, portal=False, **common)["player"] is False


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
    monkeypatch.setattr("rodeo.fleet.dns.route53_client", lambda: object())
    return seen


def _zone(monkeypatch, *, exists: bool):
    asked: list[str] = []

    def find_zone(client, domain):
        asked.append(domain)
        if not exists:
            raise ConfigError(f"no public Route 53 hosted zone named {domain} in this AWS account")
        return "Z123"

    monkeypatch.setattr("rodeo.fleet.dns.find_zone", find_zone)
    return asked


def _up(path, *extra):
    return CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--profile", "virt-workshop",
                                                    "--count", "2", *extra])


def test_fleet_up_checks_the_zone_before_provisioning(tmp_path, steps, monkeypatch):
    asked = _zone(monkeypatch, exists=True)
    r = _up(tmp_path / "w" / "workshop.yaml")
    assert r.exit_code == 0, r.output
    assert asked == ["rodeocli.com"] and steps[0] == "fleet_provision_cmd"
    assert "fleet_dns_cmd" in steps and "fleet_cert_cmd" in steps


def test_a_missing_zone_stops_fleet_up_before_provisioning(tmp_path, steps, monkeypatch):
    _zone(monkeypatch, exists=False)
    r = _up(tmp_path / "w" / "workshop.yaml")
    assert r.exit_code != 0 and steps == []
    assert "rodeocli.com" in r.output and "--test-mode" in r.output


def test_an_inventory_without_a_domain_needs_test_mode(tmp_path, steps, monkeypatch):
    asked = _zone(monkeypatch, exists=True)
    data = up.build_inventory(profile="harvester", count=2, name="demo", subnet_id="subnet-1", test_mode=True)
    data["hosts"] = [{"id": "s1", "ssh": "198.51.100.1"}, {"id": "s2", "ssh": "198.51.100.2"}]
    path = tmp_path / "workshop.yaml"
    path.write_text(yaml.safe_dump(data))
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path)])
    assert r.exit_code != 0 and steps == [] and "--test-mode" in r.output
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--test-mode"])
    assert r.exit_code == 0, r.output
    assert asked == [] and "fleet_dns_cmd" not in steps
