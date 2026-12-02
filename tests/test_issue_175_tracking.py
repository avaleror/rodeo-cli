"""Issue #175 phase 2: a `tracking:` block (kind, event, cost_center) in the plan and in
workshop.yaml, turned into rodeo-kind / rodeo-event / rodeo-cost-center tags on what
rodeo launches. Additive: without the block, tags stay as they were, except the kind default."""
from __future__ import annotations

import textwrap

import pytest

from rodeo import tracking
from rodeo.config import ConfigError
from rodeo.fleet.inventory import load_inventory, require_provider
from rodeo.providers.aws import AwsHostProvider
from rodeo.ssh_key import new_lab_ssh_key


def test_parse_accepts_the_three_keys_and_defaults_the_kind():
    assert tracking.parse({"kind": "workshop", "event": "kubecon-eu-2027", "cost_center": "tmm"},
                          default_kind="demo") == {"kind": "workshop", "event": "kubecon-eu-2027",
                                                   "cost_center": "tmm"}
    assert tracking.parse(None, default_kind="demo") == {"kind": "demo"}
    assert tracking.parse({"event": "fosdem-2027"}, default_kind="workshop") == {
        "kind": "workshop", "event": "fosdem-2027"}


@pytest.mark.parametrize("raw", [
    {"kind": "party"},                    # not one of workshop, demo, test, dev
    {"event": "KubeCon EU"},              # tag values stay lowercase slugs: case splits the bill
    {"cost_center": "a" * 64},            # longer than a GCP label allows
    {"owner": "me"},                      # unknown key
    "workshop",                           # not a mapping
])
def test_parse_rejects_bad_values(raw):
    with pytest.raises(ConfigError):
        tracking.parse(raw, default_kind="demo")


def test_tags():
    assert tracking.tags({"kind": "workshop", "event": "kubecon-eu-2027", "cost_center": "tmm"}) == {
        "rodeo-kind": "workshop", "rodeo-event": "kubecon-eu-2027", "rodeo-cost-center": "tmm"}
    assert tracking.tags({"kind": "demo"}) == {"rodeo-kind": "demo"}


def test_aws_identity_tags_carry_tracking(tmp_path):
    key = new_lab_ssh_key("ws")
    prov = AwsHostProvider(ec2_client=object(), sleep=lambda s: None)
    plain = prov.identity_tags({"region": "eu-north-1"}, key)
    tracked = prov.identity_tags({"region": "eu-north-1",
                                  "tracking": {"kind": "workshop", "event": "kubecon-eu-2027"}}, key)
    assert "rodeo-kind" not in plain, "no tracking in the config: tags unchanged"
    assert tracked == {**plain, "rodeo-kind": "workshop", "rodeo-event": "kubecon-eu-2027"}


def _workshop(tmp_path, extra=""):
    p = tmp_path / "workshop.yaml"
    p.write_text(textwrap.dedent("""\
        name: demo
        lab: {dir: /root/lab, profile: rancher-test}
        provider: {type: aws, region: eu-north-1, instance_type: m8id.8xlarge, subnet_id: subnet-1}
        hosts: [{id: s1, ssh: 198.51.100.1}]
        """) + extra)
    return p


def test_fleet_tracking_reaches_the_provider_config(tmp_path):
    inv = load_inventory(_workshop(tmp_path, "tracking: {event: kubecon-eu-2027, cost_center: tmm}\n"))
    assert inv.tracking == {"kind": "workshop", "event": "kubecon-eu-2027", "cost_center": "tmm"}
    assert require_provider(inv)["tracking"] == inv.tracking


def test_a_fleet_without_tracking_is_a_workshop(tmp_path):
    inv = load_inventory(_workshop(tmp_path))
    assert inv.tracking == {"kind": "workshop"}


def test_a_bad_fleet_tracking_block_fails_on_load(tmp_path):
    with pytest.raises(ConfigError):
        load_inventory(_workshop(tmp_path, "tracking: {kind: party}\n"))


def test_plan_tracking_for_up_defaults_to_demo():
    assert tracking.for_plan({"name": "lab"}) == {"kind": "demo"}
    assert tracking.for_plan({"tracking": {"kind": "test", "event": "smoke-0-41-0"}}) == {
        "kind": "test", "event": "smoke-0-41-0"}
