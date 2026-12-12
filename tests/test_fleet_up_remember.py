"""fleet-up-remember-flags: --ref, --track-ref and --images-bucket given to `fleet up`
are kept in workshop.yaml, so `rodeo fleet up -f workshop.yaml` resumes with them."""
from __future__ import annotations

import pytest
import yaml
from click.testing import CliRunner

from rodeo.commands import fleet_cmd, fleet_portal_cmd
from rodeo.commands import fleet_up_cmd as up
from rodeo.fleet.inventory import load_inventory

SHA = "1f3c7a2e2096161b6ce3ad0439e2e6b4f5c3bdd1"
SHA2 = "75f7da119210d2116ccbfb2cf65d8bc7817433d3"


@pytest.fixture()
def calls(monkeypatch):
    seen: dict[str, dict] = {}
    for module, names in ((fleet_cmd, ("fleet_provision_cmd", "fleet_deploy_cmd", "fleet_open_access_cmd",
                                       "fleet_access_cmd", "fleet_lab_images_cmd", "fleet_dns_cmd",
                                       "fleet_cert_cmd", "fleet_player_setup_cmd")),
                          (fleet_portal_cmd, ("portal_up_cmd", "portal_publish_cmd", "portal_info_cmd"))):
        for name in names:
            monkeypatch.setattr(module, name, lambda _n=name, **kw: seen.__setitem__(_n, kw))
    monkeypatch.setattr(up, "wait_for_labs", lambda *a, **k: ("ok", []))
    monkeypatch.setattr("rodeo.fleet.dns.route53_client", lambda: object())
    monkeypatch.setattr("rodeo.fleet.dns.find_zone", lambda client, domain: "Z123")
    monkeypatch.setattr("rodeo.providers.aws.AwsHostProvider.default_subnet", lambda self, p, **k: "subnet-d")
    monkeypatch.setattr("rodeo.fleet.placement.nearest_home_region", lambda geo=None: "eu-north-1")
    return seen


def _new(tmp_path, *extra):
    path = tmp_path / "w" / "workshop.yaml"
    args = ["up", "-f", str(path), "--profile", "virt-rodeo", "--count", "2", "--name", "w2", *extra]
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, args)
    assert r.exit_code == 0, r.output
    return path


def _resume(path, *extra):
    return CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), *extra])


def test_first_run_keeps_the_three_flags_in_the_file(tmp_path, calls):
    path = _new(tmp_path, "--ref", "v0.45.0", "--track-ref", SHA, "--images-bucket", "imgs")
    text = path.read_text()
    assert "v0.45.0" in text and SHA in text and "imgs" in text
    assert load_inventory(path).ref == "v0.45.0"
    assert calls["fleet_player_setup_cmd"]["track_ref"] == SHA
    assert calls["fleet_lab_images_cmd"]["bucket"] == "imgs"


def test_resume_with_only_the_file_uses_what_it_kept(tmp_path, calls):
    path = _new(tmp_path, "--ref", "v0.45.0", "--track-ref", SHA, "--images-bucket", "imgs")
    calls.clear()
    r = _resume(path)
    assert r.exit_code == 0, r.output
    assert calls["fleet_player_setup_cmd"]["track_ref"] == SHA
    assert calls["fleet_lab_images_cmd"]["bucket"] == "imgs"
    assert load_inventory(path).ref == "v0.45.0"


def test_a_flag_on_resume_wins_and_is_kept(tmp_path, calls):
    path = _new(tmp_path, "--track-ref", SHA, "--images-bucket", "imgs")
    calls.clear()
    r = _resume(path, "--track-ref", SHA2, "--images-bucket", "other")
    assert r.exit_code == 0, r.output
    assert calls["fleet_player_setup_cmd"]["track_ref"] == SHA2
    assert calls["fleet_lab_images_cmd"]["bucket"] == "other"
    calls.clear()
    assert _resume(path).exit_code == 0
    assert calls["fleet_player_setup_cmd"]["track_ref"] == SHA2
    assert calls["fleet_lab_images_cmd"]["bucket"] == "other"


def test_a_track_profile_with_no_track_anywhere_still_refuses_before_provisioning(tmp_path, calls):
    path = tmp_path / "w" / "workshop.yaml"
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--profile", "virt-rodeo",
                                                 "--count", "2", "--name", "w2"])
    assert r.exit_code == 1 and "--track-ref" in r.output
    assert "fleet_provision_cmd" not in calls


def test_a_file_without_the_new_keys_loads_as_before(tmp_path, calls):
    path = _new(tmp_path, "--track-ref", SHA)
    data = yaml.safe_load(path.read_text())
    for section in data.values():
        if isinstance(section, dict):
            for key in ("track_ref", "images_bucket", "ref"):
                section.pop(key, None)
    path.write_text(yaml.safe_dump(data))
    inv = load_inventory(path)
    assert inv.ref is None
    calls.clear()
    r = _resume(path)
    assert r.exit_code == 1 and "--track-ref" in r.output
