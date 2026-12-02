"""Issue #175: RunInstances does not return PlatformDetails (seen live on 2026-12-02 with
v0.41.0), so the ledger's launch rows had platform '' and `rodeo cloud cost` priced nothing.
The launch row takes the platform from the AMI, once per AMI, and usage() repairs old rows
from their terminate record."""
from __future__ import annotations

from datetime import datetime, timezone

from rodeo import ledger
from rodeo.providers.aws import AwsHostProvider
from tests.test_aws_managed_sg import _provider
from tests.test_aws_managed_sg import managed_ssh  # noqa: F401 (fixture)
from tests.test_aws_multi_region import _aws, _spec
from tests.test_aws_multi_region import fakes, no_wait  # noqa: F401 (fixtures)


def test_launch_rows_carry_the_ami_platform_asked_once(managed_ssh, no_wait, fakes, monkeypatch):  # noqa: F811
    asked = []

    def platform(self, config, ami):
        asked.append(ami)
        return "SUSE Linux"

    monkeypatch.setattr(AwsHostProvider, "image_platform", platform)
    _aws(fakes).provision(_spec(["s1", "s2", "s3"]), _provider())
    launches = [r for r in ledger.read() if r["event"] == "launch"]
    assert len(launches) == 3
    assert {r["platform"] for r in launches} == {"SUSE Linux"}
    assert len(asked) == 1, "one describe_images per AMI, not one per host"


def test_a_failing_platform_lookup_never_breaks_the_launch(managed_ssh, no_wait, fakes, monkeypatch):  # noqa: F811
    def boom(self, config, ami):
        raise RuntimeError("UnauthorizedOperation: ec2:DescribeImages")

    monkeypatch.setattr(AwsHostProvider, "image_platform", boom)
    hosts = _aws(fakes).provision(_spec(["s1"]), _provider())
    assert len(hosts) == 1
    assert [r["platform"] for r in ledger.read() if r["event"] == "launch"] == [""]


def test_usage_repairs_an_empty_launch_platform_from_the_terminate_row():
    rows = [
        {"event": "launch", "at": "2026-12-02T10:00:00+00:00", "instance": "i-1", "type": "m8id.4xlarge",
         "platform": "", "region": "eu-north-1", "expires_at": "never"},
        {"event": "terminate", "at": "2026-12-02T11:00:00+00:00", "instance": "i-1",
         "type": "m8id.4xlarge", "platform": "SUSE Linux"},
    ]
    now = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
    (u,) = ledger.usage(rows, now=now)
    assert u["platform"] == "SUSE Linux" and round(u["hours"], 2) == 1.0
