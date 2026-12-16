"""BYOS image choice and deregister-on-destroy for cloud labs with a registration block (#417)."""
from __future__ import annotations

import pytest

from rodeo import registration as reg
from rodeo.config import ConfigError
from rodeo.deployment import lifecycle
from rodeo.providers import aws, gcp
from rodeo.providers.base import DeprovisionResult, ProvisionedHost
from rodeo.providers.remote_up import _provider_cfg

FLAG = reg.PROVIDER_FLAG


class _EC2:
    def __init__(self):
        self.calls = []

    def describe_images(self, Owners, Filters):
        self.calls.append((list(Owners), Filters[0]["Values"][0]))
        return {"Images": [{"ImageId": "ami-x", "CreationDate": "2026-12-01"}]}


def _provider():
    return aws.AwsHostProvider(ec2_client=_EC2(), sleep=lambda s: None)


def test_resolve_ami_payg_without_flag():
    p = _provider()
    p.resolve_ami(p._ec2, {})
    assert p._ec2.calls == [(list(aws.DEFAULT_AMI_OWNERS), aws.DEFAULT_AMI_NAME_FILTER)]


def test_resolve_ami_byos_with_flag():
    p = _provider()
    p.resolve_ami(p._ec2, {FLAG: True})
    assert p._ec2.calls == [(list(aws.BYOS_AMI_OWNERS), aws.BYOS_AMI_NAME_FILTER)]


def test_explicit_ami_wins_over_byos():
    p = _provider()
    assert p.resolve_ami(p._ec2, {FLAG: True, "ami": "ami-pinned"}) == "ami-pinned"
    assert p._ec2.calls == []


def test_explicit_owners_only_keep_byos_filter():
    assert aws.default_ami_filter({"ami_owners": ["1"]}, registration=True) == (aws.BYOS_AMI_NAME_FILTER, ["1"])
    assert aws.default_ami_filter({"ami_name_filter": "x*"}, registration=True) == (
        "x*", list(aws.DEFAULT_AMI_OWNERS))


def test_byos_filter_matches_the_marketplace_name_only():
    import fnmatch

    filt = aws.BYOS_AMI_NAME_FILTER.replace("????????", "[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]")
    assert fnmatch.fnmatchcase("suse-sles-16-0-byos-v20261030-hvm-ssd-x86_64-prod-jmoiuomj7bnek", filt)
    for other in ("suse-sles-16-0-byos-v20261030-chost-hvm-ssd-x86_64",
                  "suse-sles-16-0-sap-byos-v20261030-hvm-ssd-x86_64",
                  "suse-sles-16-0-byos-v20261030-hardened-hvm-ssd-x86_64",
                  "suse-sles-16-0-byos-v20261030-ecs-hvm-ssd-x86_64"):
        assert not fnmatch.fnmatchcase(other, filt), other


def test_provider_cfg_carries_the_flag_only_with_registration():
    base = {"deployment_target": "aws", "provider": {"type": "aws", FLAG: True}}
    assert FLAG not in _provider_cfg(base)  # a hand-written flag in provider: is ignored
    assert _provider_cfg({**base, "registration": {"regcode": "X"}})[FLAG] is True


def test_gcp_validate_fails_early_without_byos_family():
    p = gcp.GcpHostProvider(sleep=lambda s: None)
    cfg = {"type": "gcp", "instance_type": "n2-standard-32", FLAG: True}
    with pytest.raises(ConfigError, match="image_family"):
        p.validate(cfg)
    p.validate({**cfg, "image_project": "p", "image_family": "f"})
    p.validate({**cfg, "image": "projects/p/global/images/i"})
    p.validate({k: v for k, v in cfg.items() if k != FLAG})


def test_gcp_family_with_registration_defaults_project():
    assert gcp.default_image({"image_family": "f"}, registration=True) == (gcp.DEFAULT_IMAGE_PROJECT, "f")


class _Store:
    def __init__(self, hosts):
        self.hosts = hosts

    def load(self):
        return self.hosts

    def save(self, hosts):
        pass

    def forget(self, ids):
        pass


class _Prov:
    def __init__(self, order):
        self.order = order

    def deprovision(self, spec, cfg):
        self.order.append("deprovision")
        return [DeprovisionResult(id="primary", ok=True)]


def _dep(cfg):
    host = ProvisionedHost(id="primary", ssh="1.2.3.4", public_ip="1.2.3.4", provider_id="i-1")
    return lifecycle.Deployment(name="lab", host_ids=["primary"], ssh_user="ec2-user", identity_file="k",
                                provider_cfg=cfg, store=_Store([host]))


def test_release_deregisters_then_terminates():
    order, warned = [], []

    def ssh_run(host, argv):
        order.append(("ssh", host.id, argv[-2:]))
        return 1

    lifecycle.release(_dep({"type": "aws", FLAG: True}), get_provider_fn=lambda _t: _Prov(order),
                      ssh_run=ssh_run, warn=warned.append)
    assert order == [("ssh", "primary", ["registration", "deregister"]), "deprovision"]
    assert len(warned) == 1 and "primary" in warned[0]


def test_release_without_registration_never_ssh():
    order = []

    def ssh_run(host, argv):
        raise AssertionError("no SSH before terminate without registration")

    lifecycle.release(_dep({"type": "aws"}), get_provider_fn=lambda _t: _Prov(order), ssh_run=ssh_run)
    assert order == ["deprovision"]


def test_ssh_runner_runs_in_the_lab_dir(monkeypatch):
    seen = {}

    class _R:
        rc = 0

    def fake_run_remote(inv, fh, argv, timeout):
        seen.update(argv=argv, host=fh.ssh, user=inv.defaults["ssh_user"])
        return _R()

    monkeypatch.setattr("rodeo.fleet.ssh_exec.run_remote", fake_run_remote)
    dep = _dep({"type": "aws", FLAG: True, "lab_dir": "/root/my lab"})
    rc = lifecycle._ssh_runner(dep)(dep.store.load()[0], ["sudo", "rodeo", "registration", "deregister"])
    assert rc == 0 and seen["host"] == "1.2.3.4" and seen["user"] == "ec2-user"
    assert seen["argv"] == ["bash", "-c", "cd '/root/my lab' && rodeo registration deregister"]
