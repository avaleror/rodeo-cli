"""#390: the early lab images step sizes its width from the hosts provision just wrote."""
from __future__ import annotations

import yaml
from click.testing import CliRunner

from rodeo.commands import fleet_cmd, fleet_portal_cmd
from rodeo.commands import fleet_up_cmd as up


def test_early_images_on_a_new_workshop_see_the_provisioned_hosts(tmp_path, monkeypatch):
    seen: dict[str, dict] = {}
    for module, names in ((fleet_cmd, ("fleet_deploy_cmd", "fleet_open_access_cmd", "fleet_access_cmd",
                                       "fleet_lab_images_cmd", "fleet_dns_cmd", "fleet_cert_cmd",
                                       "fleet_player_setup_cmd")),
                          (fleet_portal_cmd, ("portal_up_cmd", "portal_publish_cmd", "portal_info_cmd"))):
        for name in names:
            monkeypatch.setattr(module, name, lambda _n=name, **kw: seen.setdefault(_n, kw))

    def _provision(**kw):
        # like the real command: the new hosts land in workshop.yaml
        path = kw["inventory_path"]
        data = yaml.safe_load(path.read_text())
        data["hosts"] = [{"id": f"s{i}", "ssh": f"198.51.100.{i}"} for i in range(1, 41)]
        path.write_text(yaml.safe_dump(data))

    monkeypatch.setattr(fleet_cmd, "fleet_provision_cmd", _provision)
    monkeypatch.setattr(up, "wait_for_labs", lambda *a, **k: ("ok", []))
    monkeypatch.setattr("rodeo.fleet.dns.route53_client", lambda: object())
    monkeypatch.setattr("rodeo.fleet.dns.find_zone", lambda client, domain: "Z123")
    monkeypatch.setattr("rodeo.providers.aws.AwsHostProvider.default_subnet", lambda self, p, **k: "subnet-d")
    monkeypatch.setattr("rodeo.fleet.placement.nearest_home_region", lambda geo=None: "eu-north-1")

    path = tmp_path / "w" / "workshop.yaml"
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--profile", "suse-telco", "--count", "40",
                                                 "--name", "w", "--no-portal", "--images-bucket", "imgs",
                                                 "--track-ref", "1f3c7a2e2096161b6ce3ad0439e2e6b4f5c3bdd1",
                                                 "--test-mode"])
    assert r.exit_code == 0, r.output
    assert seen["fleet_lab_images_cmd"]["run"] is False  # the early call, before the deploy
    assert seen["fleet_lab_images_cmd"]["concurrency"] == 32
