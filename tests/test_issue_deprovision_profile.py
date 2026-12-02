"""fleet deprovision gets the same provider config as provision: a workshop whose instance
size comes from lab.profile must be possible to tear down (seen live 2026-12-02)."""
from __future__ import annotations

import textwrap

from rodeo.fleet import provision
from rodeo.fleet.inventory import load_inventory


class Fake:
    def __init__(self):
        self.cfgs = []

    def provision(self, spec, cfg):
        self.cfgs.append(("provision", cfg))
        return []

    def deprovision(self, spec, cfg):
        self.cfgs.append(("deprovision", cfg))
        return []


def test_deprovision_sees_the_lab_profile_like_provision(tmp_path, monkeypatch):
    p = tmp_path / "workshop.yaml"
    p.write_text(textwrap.dedent("""\
        name: ws
        lab: {dir: /root/rodeo-lab, profile: rancher-test}
        provider: {type: aws, region: eu-north-1, count: 1, subnet_id: subnet-1}
        hosts: [{id: student-01, ssh: 198.51.100.1, labels: {provider_id: i-1}}]
        """))
    fake = Fake()
    monkeypatch.setattr(provision, "get_provider", lambda t: fake)
    inv = load_inventory(p)
    provision.fleet_provision(inv, p, wait_ssh=False, write_inventory=False)
    provision.fleet_deprovision(inv)
    (_, prov_cfg), (_, deprov_cfg) = fake.cfgs
    assert prov_cfg.get("lab_profile") == "rancher-test"
    assert deprov_cfg.get("lab_profile") == "rancher-test"
