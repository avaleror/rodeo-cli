"""`rodeo fleet up`: a whole workshop in one command (rodeo/commands/fleet_up_cmd.py)."""
from __future__ import annotations


import pytest
import yaml
from click.testing import CliRunner

from rodeo.commands import fleet_cmd, fleet_portal_cmd
from rodeo.commands import fleet_up_cmd as up
from rodeo.fleet.inventory import load_inventory
from rodeo.fleet.status import HostStatusResult


def _subnet(provider, *, instance_type=""):
    # auto placement: the home region may hold only the portal, no lab type needed
    assert provider["region"] and (instance_type or provider.get("placement") == "auto")
    return "subnet-default"


def test_build_inventory_is_a_valid_workshop(tmp_path):
    data = up.build_inventory(profile="virt-workshop", count=3, default_subnet=_subnet,
                              guide_url="https://example.test/guide/", nearest_region=lambda geo: "eu-north-1")
    path = tmp_path / "workshop.yaml"
    path.write_text(yaml.safe_dump(data))
    inv = load_inventory(path)
    assert inv.name.startswith("virt-workshop-") and inv.lab_profile == "virt-workshop"
    assert inv.lab_dir == up.LAB_DIR and inv.deploy_concurrency == 3
    assert data["provider"] == {"type": "aws", "count": 3, "region": "eu-north-1", "student_access": "open",
                                "ttl_hours": 6, "placement": "auto", "geo": "emea",
                                "instance_tier": "recommended", "subnet_id": "subnet-default",
                                "per_host_ssh_key": True}
    assert data["player"] == {"domain": up.DEFAULT_PLAYER_DOMAIN}  # on by default, rodeocli.com
    assert inv.portal.enabled and inv.portal.title == "virt-workshop workshop"
    assert data["portal"]["guide_url"] == "https://example.test/guide/"


def test_build_inventory_keeps_what_is_given(monkeypatch):
    monkeypatch.setenv("RODEO_AWS_REGION", "eu-central-1")
    data = up.build_inventory(profile="harvester", count=20, name="emea", instance_type="m8id.8xlarge",
                              subnet_id="subnet-1", ttl_hours=10, portal=False,
                              default_subnet=lambda *a, **k: pytest.fail("subnet was given"))
    assert data["name"] == "emea" and "portal" not in data
    assert data["lab"]["concurrency"] == 8
    assert (data["provider"]["region"], data["provider"]["instance_type"], data["provider"]["ttl_hours"]) == \
        ("eu-central-1", "m8id.8xlarge", 10)
    assert "instance_tier" not in data["provider"]


def _ok(hid, done=True):
    return HostStatusResult(hid, True, None, {"phases": {"kvm_host": {"completed": done}}})


def _inventory_file(tmp_path, portal=True):
    data = up.build_inventory(profile="harvester", count=2, name="demo", subnet_id="subnet-1", portal=portal,
                              test_mode=True)
    data["hosts"] = [{"id": "s1", "ssh": "198.51.100.1"}, {"id": "s2", "ssh": "198.51.100.2"}]
    path = tmp_path / "workshop.yaml"
    path.write_text(yaml.safe_dump(data))
    return path


def test_wait_for_labs_polls_until_every_lab_is_complete(tmp_path, monkeypatch):
    path = _inventory_file(tmp_path)
    rounds = iter([[_ok("s1"), _ok("s2", done=False)], [_ok("s1"), _ok("s2")]])
    monkeypatch.setattr("rodeo.fleet.status.fleet_status", lambda *a, **k: next(rounds))
    monkeypatch.setattr("rodeo.fleet.portal.portal_admin", lambda *a, **k: {})
    slept, lines = [], []
    outcome = up.wait_for_labs(load_inventory(path), path, minutes=5, echo=lines.append, sleep=slept.append)
    assert outcome == ("ok", []) and slept == [up.POLL_SECONDS]
    assert "ready 1/2" in lines[0] and "ready 2/2" in lines[1]


def test_wait_for_labs_gives_up_after_the_deadline(tmp_path, monkeypatch):
    path = _inventory_file(tmp_path)
    monkeypatch.setattr("rodeo.fleet.status.fleet_status", lambda *a, **k: [_ok("s1"), _ok("s2", done=False)])
    monkeypatch.setattr("rodeo.fleet.portal.portal_admin", lambda *a, **k: {})
    ticks = iter([0, 0, 400])
    outcome = up.wait_for_labs(load_inventory(path), path, minutes=5, echo=lambda _: None,
                               sleep=lambda _: None, clock=lambda: next(ticks))
    assert outcome == ("timeout", ["s2"])


@pytest.fixture()
def steps(monkeypatch):
    """Every invoked fleet command records its name instead of running."""
    seen: list[str] = []
    for module, names in ((fleet_cmd, ("fleet_provision_cmd", "fleet_deploy_cmd", "fleet_open_access_cmd",
                                       "fleet_access_cmd", "fleet_lab_images_cmd", "fleet_dns_cmd",
                                       "fleet_cert_cmd", "fleet_player_setup_cmd")),
                          (fleet_portal_cmd, ("portal_up_cmd", "portal_publish_cmd", "portal_info_cmd"))):
        for name in names:
            monkeypatch.setattr(module, name, lambda _n=name, **kw: seen.append(_n))
    monkeypatch.setattr(up, "wait_for_labs", lambda *a, **k: seen.append("wait") or ("ok", []))
    # The player's Route 53 zone exists (fleet up checks it before provisioning).
    monkeypatch.setattr("rodeo.fleet.dns.route53_client", lambda: object())
    monkeypatch.setattr("rodeo.fleet.dns.find_zone", lambda client, domain: "Z123")
    return seen


def test_up_runs_the_instructor_flow_in_order(tmp_path, steps):
    path = _inventory_file(tmp_path)
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--test-mode"])
    assert r.exit_code == 0, r.output
    # Every workshop fleet runs the student UI: harvester has a player.yaml
    # without a track, so no --track-ref and, without a domain, no DNS or cert.
    assert steps == ["fleet_provision_cmd", "fleet_deploy_cmd", "portal_up_cmd", "wait",
                     "fleet_player_setup_cmd", "fleet_open_access_cmd", "portal_publish_cmd", "portal_info_cmd"]
    assert "fleet destroy -f" in r.output
    assert "test mode" in r.output


def test_up_without_portal_prints_the_access_sheet(tmp_path, steps):
    path = _inventory_file(tmp_path, portal=False)
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--test-mode"])
    assert r.exit_code == 0, r.output
    assert steps == ["fleet_provision_cmd", "fleet_deploy_cmd", "wait", "fleet_player_setup_cmd",
                     "fleet_open_access_cmd", "fleet_access_cmd"]


def test_up_writes_the_inventory_from_flags(tmp_path, steps, monkeypatch):
    monkeypatch.setattr("rodeo.providers.aws.AwsHostProvider.default_subnet", lambda self, p, **k: "subnet-d")
    monkeypatch.setattr("rodeo.fleet.placement.nearest_home_region", lambda geo=None: "eu-west-3")
    path = tmp_path / "virt" / "workshop.yaml"
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--profile", "virt-workshop",
                                                 "--count", "3", "--name", "virt-3"])
    assert r.exit_code == 0, r.output
    inv = load_inventory(path)
    assert (inv.name, inv.provider["count"], inv.provider["subnet_id"]) == ("virt-3", 3, "subnet-d")
    assert (inv.provider["placement"], inv.provider["region"]) == ("auto", "eu-west-3")  # the default
    assert steps[0] == "fleet_provision_cmd"


def test_up_stops_and_says_how_to_resume_when_a_lab_fails(tmp_path, steps, monkeypatch):
    monkeypatch.setattr(up, "wait_for_labs", lambda *a, **k: ("failed", ["s2"]))
    path = _inventory_file(tmp_path)
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--test-mode"])
    assert r.exit_code == 1
    assert "s2: failed" in r.output and "--failed-only" in r.output
    assert "fleet_open_access_cmd" not in steps and "portal_publish_cmd" not in steps


def test_up_refuses_flags_for_an_existing_inventory(tmp_path, steps):
    path = _inventory_file(tmp_path)
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--count", "5"])
    assert r.exit_code == 2 and "already exists" in r.output and steps == []


def test_up_needs_profile_and_count_for_a_new_inventory(tmp_path, steps):
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(tmp_path / "nope.yaml"),
                                                 "--profile", "virt-workshop"])
    assert r.exit_code == 2 and "--profile and --count" in r.output and steps == []


def test_fleet_up_refuses_an_unapproved_source_before_provisioning(tmp_path, monkeypatch):
    """No EC2 host is provisioned for a workshop whose git lab.source is not approved."""
    import yaml as _yaml
    from click.testing import CliRunner

    from rodeo.commands import fleet_cmd
    from rodeo.commands.fleet_up_cmd import fleet_up_cmd

    path = tmp_path / "workshop.yaml"
    path.write_text(_yaml.safe_dump({
        "name": "ws", "lab": {"source": "https://github.com/x/lab.git", "dir": "/root/lab"},
        "hosts": [{"id": "h1", "ssh": "root@10.0.0.1"}],
    }))
    provisioned = []
    monkeypatch.setattr(fleet_cmd, "fleet_provision_cmd", lambda *a, **k: provisioned.append(1))
    monkeypatch.setattr("sys.stdin", None)
    result = CliRunner().invoke(fleet_up_cmd, ["-f", str(path)])
    assert result.exit_code == 1
    assert "not trusted" in result.output
    assert not provisioned


SHA = "77022fd51ab5797cd201b9512fe44af3dc2ae9f6"


def _player_file(tmp_path, *, domain=True, profile="harvester"):
    path = _inventory_file(tmp_path)
    data = yaml.safe_load(path.read_text())
    data["lab"]["profile"] = profile
    data["portal"]["player"] = True
    if domain:
        data["player"] = {"domain": "example.org"}
    path.write_text(yaml.safe_dump(data))
    return path


def test_up_runs_the_player_steps_once_the_labs_are_ready(tmp_path, steps):
    path = _player_file(tmp_path)
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--track-ref", SHA,
                                                 "--images-bucket", "my-images"])
    assert r.exit_code == 0, r.output
    assert steps == ["fleet_provision_cmd", "fleet_deploy_cmd", "portal_up_cmd", "wait",
                     "fleet_lab_images_cmd", "fleet_dns_cmd", "fleet_cert_cmd", "fleet_player_setup_cmd",
                     "fleet_open_access_cmd", "portal_publish_cmd", "portal_info_cmd"]


def test_up_stages_telco_images_before_the_deploy_and_not_after(tmp_path, steps):
    path = _inventory_file(tmp_path)
    data = yaml.safe_load(path.read_text())
    data["lab"]["profile"] = "suse-telco"
    path.write_text(yaml.safe_dump(data))
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--track-ref", SHA, "--test-mode",
                                                 "--images-bucket", "my-images"])
    assert r.exit_code == 0, r.output
    assert steps[:3] == ["fleet_provision_cmd", "fleet_lab_images_cmd", "fleet_deploy_cmd"]
    assert steps.count("fleet_lab_images_cmd") == 1


def test_up_with_portal_player_but_no_domain_skips_dns_and_cert(tmp_path, steps):
    path = _player_file(tmp_path, domain=False)
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--track-ref", SHA, "--test-mode"])
    assert r.exit_code == 0, r.output
    assert "fleet_dns_cmd" not in steps and "fleet_cert_cmd" not in steps
    assert "fleet_lab_images_cmd" not in steps  # no bucket given
    assert steps.index("wait") < steps.index("fleet_player_setup_cmd") < steps.index("fleet_open_access_cmd")


@pytest.mark.parametrize("ref", [None, "main", "77022fd"])
def test_up_with_a_track_needs_a_full_track_sha_before_provisioning(tmp_path, steps, ref):
    path = _player_file(tmp_path, profile="virt-rodeo")
    args = ["up", "-f", str(path)] + (["--track-ref", ref] if ref else [])
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, args)
    assert r.exit_code == 1 and "--track-ref" in r.output
    assert steps == []  # nothing provisioned


def _edited(tmp_path, **changes):
    path = _inventory_file(tmp_path)
    data = yaml.safe_load(path.read_text())
    for key, value in changes.items():
        if key == "profile":
            data["lab"]["profile"] = value
        elif key == "provider_type":
            data["provider"]["type"] = value
        else:
            data[key] = value
    path.write_text(yaml.safe_dump(data))
    return path


@pytest.mark.parametrize("change", [{"player": False}, {"profile": "smlm-workshop"}])
def test_up_without_the_player_ignores_the_player_steps(tmp_path, steps, change):
    # A portal needs the player (it never publishes admin passwords): no portal here.
    path = _edited(tmp_path, portal={"enabled": False}, **change)
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path)])
    assert r.exit_code == 0, r.output
    assert not {"fleet_dns_cmd", "fleet_cert_cmd", "fleet_player_setup_cmd"} & set(steps)


def test_runs_player_rules(tmp_path):
    from rodeo.fleet.inventory import runs_player

    def runs(**change):
        sub = tmp_path / str(len(list(tmp_path.iterdir())))
        sub.mkdir()
        return runs_player(load_inventory(_edited(sub, **change)))

    assert runs()                                   # AWS + a profile with player.yaml
    assert not runs(player=False)                   # opted out
    assert not runs(profile="kvm-hosts")            # operators' KVM clusters
    assert not runs(profile="smlm-workshop")        # no player.yaml: nothing to show
    assert not runs(provider_type="gcp")            # no player on GCP yet
    assert runs(provider_type="gcp", player={"domain": "example.org"}) is True  # asked explicitly


def test_up_flags_write_the_player_choice(tmp_path, steps, monkeypatch):
    monkeypatch.setattr("rodeo.providers.aws.AwsHostProvider.default_subnet", lambda self, p, **k: "subnet-d")
    monkeypatch.setattr("rodeo.fleet.placement.nearest_home_region", lambda geo=None: "eu-west-3")
    on = tmp_path / "on.yaml"
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(on), "--profile", "virt-workshop",
                                                 "--count", "1", "--player-domain", "example.org"])
    assert r.exit_code == 0, r.output
    assert yaml.safe_load(on.read_text())["player"] == {"domain": "example.org"}
    off = tmp_path / "off.yaml"
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(off), "--profile", "virt-workshop",
                                                 "--count", "1", "--no-player", "--no-portal"])
    assert r.exit_code == 0, r.output
    assert yaml.safe_load(off.read_text())["player"] is False


def test_build_inventory_with_auto_placement():
    from rodeo.commands.fleet_up_cmd import build_inventory

    asked = {}

    def subnet(provider, instance_type=""):
        asked["type"] = instance_type
        return "subnet-home"

    data = build_inventory(profile="virt-rodeo", count=40, placement="auto", geo="apac",
                           default_subnet=subnet, nearest_region=lambda geo: f"{geo}-home-1")
    prov = data["provider"]
    assert prov["placement"] == "auto" and prov["geo"] == "apac"
    assert prov["region"] == "apac-home-1" and prov["subnet_id"] == "subnet-home"
    assert asked["type"] == ""  # home may hold only the portal: no lab type needed there


def test_build_inventory_refuses_auto_placement_for_a_kvm_cluster():
    import pytest

    from rodeo.commands.fleet_up_cmd import build_inventory
    from rodeo.config import ConfigError

    with pytest.raises(ConfigError, match="kvm-hosts"):
        build_inventory(profile="kvm-hosts", count=3, placement="auto", region="eu-west-1",
                        default_subnet=lambda p, instance_type="": "s")
    with pytest.raises(ConfigError, match="not with one region"):
        build_inventory(profile="virt-rodeo", count=3, geo="emea", region="eu-west-1", placement="single",
                        default_subnet=lambda p, instance_type="": "s")


def test_one_region_when_asked_for_given_a_subnet_or_for_a_kvm_cluster():
    from rodeo.commands.fleet_up_cmd import build_inventory

    sub = lambda p, instance_type="": "s"  # noqa: E731
    assert "placement" not in build_inventory(profile="virt-rodeo", count=3, region="eu-west-1",
                                              placement="single", default_subnet=sub)["provider"]
    assert "placement" not in build_inventory(profile="virt-rodeo", count=3, subnet_id="subnet-1")["provider"]
    assert "placement" not in build_inventory(profile="kvm-hosts", count=3, region="eu-west-1",
                                              default_subnet=sub)["provider"]


def test_a_profile_without_a_player_gets_no_default_domain(tmp_path, steps, monkeypatch):
    # No player.yaml: no player: block (it would ask for the UI), so fleet up runs without one.
    data = up.build_inventory(profile="smlm-workshop", count=2, portal=False, default_subnet=_subnet,
                              nearest_region=lambda geo: "eu-north-1")
    assert "player" not in data
    monkeypatch.setattr("rodeo.providers.aws.AwsHostProvider.default_subnet", lambda self, p, **k: "subnet-d")
    monkeypatch.setattr("rodeo.fleet.placement.nearest_home_region", lambda geo=None: "eu-west-3")
    path = tmp_path / "smlm" / "workshop.yaml"
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--profile", "smlm-workshop",
                                                 "--count", "2", "--no-portal"])
    assert r.exit_code == 0, r.output
    assert "player" not in yaml.safe_load(path.read_text())
    assert not {"fleet_dns_cmd", "fleet_cert_cmd", "fleet_player_setup_cmd"} & set(steps)


def test_test_mode_on_an_inventory_with_a_domain_says_what_to_edit(tmp_path, steps, monkeypatch):
    monkeypatch.setattr("rodeo.fleet.dns.route53_client", lambda: object())
    monkeypatch.setattr("rodeo.fleet.dns.find_zone", lambda c, d: (_ for _ in ()).throw(
        up.ConfigError(f"no public Route 53 hosted zone named {d} in this AWS account")))
    path = _inventory_file(tmp_path)
    data = yaml.safe_load(path.read_text())
    data["player"] = {"domain": "rodeocli.com"}
    path.write_text(yaml.safe_dump(data))
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path)])
    assert r.exit_code == 1 and steps == [] and f"delete {path}" in r.output.replace("\n", "")
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--test-mode"])
    assert r.exit_code == 1 and steps == [] and "remove it from the file" in r.output.replace("\n", "")
