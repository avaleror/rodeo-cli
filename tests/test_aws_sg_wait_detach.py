"""Acceptance test: `rodeo destroy --cloud` waits long enough for the lab SG. Do not edit the copy."""
from __future__ import annotations

from rodeo.providers.aws import AwsHostProvider
from rodeo.providers.base import ProvisionSpec
from tests.test_aws_managed_sg import _FakeEC2WithSG, _provider, managed_ssh  # noqa: F401


class _Clock:
    def __init__(self):
        self.now = 0.0

    def sleep(self, s):
        self.now += s


class _SlowDetachEC2(_FakeEC2WithSG):
    """ENIs of a terminated i7i take minutes to detach: the SG stays in use until then."""

    def __init__(self, clock, detach_after):
        super().__init__()
        self.clock = clock
        self.detach_after = detach_after

    def delete_security_group(self, GroupId):
        if GroupId != "sg-default-vpc-1" and self.clock.now < self.detach_after:
            err = Exception("DependencyViolation")
            err.response = {"Error": {"Code": "DependencyViolation"}}
            raise err
        return super().delete_security_group(GroupId)


def _destroy(monkeypatch, detach_after):
    clock = _Clock()
    fake = _SlowDetachEC2(clock, detach_after)
    monkeypatch.setattr("rodeo.providers.aws.AwsHostProvider._wait_ssh", lambda *a, **k: None)
    p = AwsHostProvider(ec2_client=fake, sleep=clock.sleep, caller_ip_fn=lambda: "203.0.113.9")
    spec = ProvisionSpec(workshop="demo", host_ids=["primary"], ssh_user="ec2-user", wait_ssh=False)
    p.provision(spec, _provider())
    clock.now = 0.0
    results = p.deprovision(spec, _provider())
    return clock, next(r for r in results if r.id == "security-group")


def test_sg_deleted_when_enis_take_two_and_a_half_minutes(managed_ssh, monkeypatch):  # noqa: F811
    clock, sg = _destroy(monkeypatch, detach_after=150)
    assert sg.ok and sg.detail == "deleted"


def test_wait_is_bounded_when_the_sg_never_frees(managed_ssh, monkeypatch):  # noqa: F811
    clock, sg = _destroy(monkeypatch, detach_after=10**9)
    assert sg.ok and "still attached" in sg.detail
    assert 240 <= clock.now <= 420
