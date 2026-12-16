"""Issue #423: the cost estimate adds EBS volume size and public IPv4 to instance hours,
in `rodeo cloud ls` (read from the cloud) and `rodeo cloud cost` (from the local ledger)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from click.testing import CliRunner

from rodeo import ledger, pricing
from rodeo.cli import cli
from rodeo.providers.aws import AwsHostProvider
from tests.test_aws_managed_sg import _provider
from tests.test_aws_managed_sg import managed_ssh  # noqa: F401 (fixture)
from tests.test_aws_multi_region import _aws, _spec
from tests.test_aws_multi_region import fakes, no_wait  # noqa: F401 (fixtures)
from tests.test_issue_175_cost import FakePricing, _filters

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
# Shape of a `get-products` answer for an EBS volume type: one Storage product, unit GB-Mo.
GP3_ITEM = json.dumps({
    "product": {"productFamily": "Storage",
                "attributes": {"volumeApiName": "gp3", "regionCode": "eu-north-1"}},
    "terms": {"OnDemand": {"T1": {"priceDimensions": {"D1": {
        "unit": "GB-Mo", "pricePerUnit": {"USD": "0.0836000000"}}}}}},
})


def test_ebs_price_is_the_gb_month_price_over_730_hours(tmp_path):
    client = FakePricing(items=[GP3_ITEM])
    rate = pricing.aws_ebs_hourly("eu-north-1", "gp3", client=client, cache_path=tmp_path / "p.json")
    assert rate == 0.0836 / 730
    f = _filters(client.calls[0])
    assert f == {"productFamily": "Storage", "volumeApiName": "gp3", "regionCode": "eu-north-1",
                 "ebsAzConfiguration": "single-az"}
    again = FakePricing(fail=True)
    assert pricing.aws_ebs_hourly("eu-north-1", "gp3", client=again,
                                  cache_path=tmp_path / "p.json") == 0.0836 / 730, "cached"
    assert pricing.aws_ebs_hourly("eu-north-1", "io2", client=FakePricing(fail=True),
                                  cache_path=tmp_path / "p.json") is None


def test_io2_prices_in_gb_month_are_read(tmp_path):
    # Live answer, eu-north-1, 2026-12-16: io2 names its unit GB-month, gp3 names it GB-Mo.
    io2 = FakePricing(items=[json.dumps({"terms": {"OnDemand": {"T": {"priceDimensions": {
        "D": {"unit": "GB-month", "pricePerUnit": {"USD": "0.1311000000"}}}}}}})])
    assert pricing.aws_ebs_hourly("eu-north-1", "io2", client=io2,
                                  cache_path=tmp_path / "p.json") == 0.1311 / 730


def test_an_hourly_instance_price_is_not_taken_for_a_volume(tmp_path):
    hrs_only = FakePricing(items=[json.dumps({"terms": {"OnDemand": {"T": {"priceDimensions": {
        "D": {"unit": "Hrs", "pricePerUnit": {"USD": "1.0"}}}}}}})])
    assert pricing.aws_ebs_hourly("eu-north-1", "gp3", client=hrs_only,
                                  cache_path=tmp_path / "p.json") is None


def _m(state, hours, **kw):
    return {"type": "m8id.8xlarge", "platform": "Linux/UNIX", "state": state,
            "launched": NOW - timedelta(hours=hours), **kw}


def test_estimate_adds_disks_while_they_exist_and_the_address_while_running():
    ebs = lambda region, vtype: {"gp3": 0.073}[vtype] / 730  # noqa: E731
    running = _m("running", 2, volumes=[{"type": "gp3", "gib": 730}], public_ipv4=True)
    per_hour, so_far = pricing.estimate([running], "eu-north-1", now=NOW,
                                        hourly=lambda r, t, p: 1.0, ebs=ebs)
    assert round(per_hour, 4) == round(1.0 + 0.073 + 0.005, 4)
    assert round(so_far, 4) == round(2 * (1.0 + 0.073 + 0.005), 4)
    stopped = _m("stopped", 2, volumes=[{"type": "gp3", "gib": 730}], public_ipv4=False)
    per_hour, so_far = pricing.estimate([stopped], "eu-north-1", now=NOW,
                                        hourly=lambda r, t, p: 1.0, ebs=ebs)
    assert round(per_hour, 4) == 0.073 and round(so_far, 4) == 0.146, "a stopped host pays its disks only"


def test_unknown_volumes_or_a_volume_without_price_give_no_estimate():
    unread = _m("running", 1, volumes=None)
    assert pricing.estimate([unread], "r", now=NOW, hourly=lambda *a: 1.0,
                            ebs=lambda *a: 0.0001) == (None, None)
    no_price = _m("running", 1, volumes=[{"type": "st1", "gib": 10}])
    assert pricing.estimate([no_price], "r", now=NOW, hourly=lambda *a: 1.0,
                            ebs=lambda *a: None) == (None, None)


def _inst(iid, vols, ip="203.0.113.7"):
    return {"InstanceId": iid, "InstanceType": "m8id.8xlarge", "PlatformDetails": "SUSE Linux",
            "State": {"Name": "running"}, "LaunchTime": NOW - timedelta(hours=1), "KeyName": "k",
            "PublicIpAddress": ip,
            "BlockDeviceMappings": [{"DeviceName": f"/dev/sd{i}", "Ebs": {"VolumeId": v}}
                                    for i, v in enumerate(vols)],
            "Tags": [{"Key": "ManagedBy", "Value": "rodeo"}, {"Key": "rodeo-deployment", "Value": "d1"},
                     {"Key": "rodeo-owner", "Value": "me"}, {"Key": "rodeo-workshop", "Value": "ws"}]}


class FakeEc2:
    def __init__(self, instances, volumes=None):
        self.instances, self.volumes, self.asked = instances, volumes, []

    def describe_instances(self, Filters=None, **kw):
        return {"Reservations": [{"Instances": self.instances}]}

    def describe_volumes(self, VolumeIds):
        self.asked.append(list(VolumeIds))
        if self.volumes is None:
            raise RuntimeError("UnauthorizedOperation: ec2:DescribeVolumes")
        return {"Volumes": [v for v in self.volumes if v["VolumeId"] in VolumeIds]}


def test_cloud_ls_rows_carry_volume_sizes_and_the_public_address():
    ec2 = FakeEc2([_inst("i-1", ["vol-a", "vol-b"]), _inst("i-2", ["vol-c"], ip="")],
                  volumes=[{"VolumeId": "vol-a", "VolumeType": "gp3", "Size": 30},
                           {"VolumeId": "vol-b", "VolumeType": "gp3", "Size": 200},
                           {"VolumeId": "vol-c", "VolumeType": "gp2", "Size": 10}])
    (row,) = AwsHostProvider(ec2_client=ec2, sleep=lambda s: None).list_deployments({"region": "eu-north-1"})
    got = {m["public_ipv4"]: m["volumes"] for m in row["machines"]}
    assert got == {True: [{"type": "gp3", "gib": 30}, {"type": "gp3", "gib": 200}],
                   False: [{"type": "gp2", "gib": 10}]}
    assert len(ec2.asked) == 1, "one DescribeVolumes for the whole listing"
    assert all("volume_ids" not in m for m in row["machines"])


def test_unreadable_volumes_are_unknown_not_zero():
    ec2 = FakeEc2([_inst("i-1", ["vol-a"])], volumes=None)
    (row,) = AwsHostProvider(ec2_client=ec2, sleep=lambda s: None).list_deployments({"region": "eu-north-1"})
    assert row["machines"][0]["volumes"] is None


def test_launch_rows_record_the_root_volume_and_the_public_address(managed_ssh, no_wait, fakes,  # noqa: F811
                                                                   monkeypatch):
    asked = []
    monkeypatch.setattr(AwsHostProvider, "image_platform", lambda self, c, ami: "SUSE Linux")

    def root(self, config, ami):
        asked.append(ami)
        return {"type": "gp3", "gib": 40}

    monkeypatch.setattr(AwsHostProvider, "image_root_volume", root)
    _aws(fakes).provision(_spec(["s1", "s2"]), _provider())
    launches = [r for r in ledger.read() if r["event"] == "launch"]
    assert [r["volumes"] for r in launches] == [[{"type": "gp3", "gib": 40}]] * 2
    assert {r["public_ipv4"] for r in launches} == {True}
    assert len(asked) == 1, "one describe_images per AMI"


def test_a_failing_root_lookup_records_unknown_volumes(managed_ssh, no_wait, fakes, monkeypatch):  # noqa: F811
    monkeypatch.setattr(AwsHostProvider, "image_platform", lambda self, c, ami: "SUSE Linux")

    def boom(self, config, ami):
        raise RuntimeError("UnauthorizedOperation: ec2:DescribeImages")

    monkeypatch.setattr(AwsHostProvider, "image_root_volume", boom)
    assert len(_aws(fakes).provision(_spec(["s1"]), _provider())) == 1
    assert [r["volumes"] for r in ledger.read() if r["event"] == "launch"] == [None]


def _cost(monkeypatch, tmp_path, rows):
    f = tmp_path / "ledger.jsonl"
    f.write_text("".join(json.dumps(r) + "\n" for r in rows))
    monkeypatch.setattr(ledger, "path", lambda: f)
    monkeypatch.setattr(ledger, "_now", lambda: NOW)
    monkeypatch.setattr(pricing, "aws_hourly", lambda *a, **kw: 1.0)
    monkeypatch.setattr(pricing, "aws_ebs_hourly", lambda region, vtype, **kw: 0.073 / 730)
    return CliRunner().invoke(cli, ["cloud", "cost", "--mine", "--csv"])


def _launch(iid, **kw):
    return {"event": "launch", "at": "2026-12-16T10:00:00+00:00", "provider": "aws",
            "region": "eu-north-1", "instance": iid, "type": "m8id.8xlarge", "platform": "Linux/UNIX",
            "workshop": "ws", "deployment": "d1", "expires_at": "never", **kw}


def test_cost_splits_compute_ebs_and_ipv4(monkeypatch, tmp_path):
    rows = [_launch("i-1", volumes=[{"type": "gp3", "gib": 730}], public_ipv4=True),
            {"event": "terminate", "at": "2026-12-16T12:00:00+00:00", "instance": "i-1"}]
    out = _cost(monkeypatch, tmp_path, rows)
    assert out.exit_code == 0, out.output
    lines = out.output.splitlines()
    assert lines[0] == "lab,instances,hours,usd,compute_usd,ebs_usd,ipv4_usd"
    assert "ws,1,2.0,2.16,2.00,0.15,0.01" in lines   # 2 h x (1.0 + 0.073 + 0.005)


def test_old_ledger_rows_without_disk_data_are_named(monkeypatch, tmp_path):
    f = tmp_path / "ledger.jsonl"
    f.write_text(json.dumps(_launch("i-old")) + "\n")
    monkeypatch.setattr(ledger, "path", lambda: f)
    monkeypatch.setattr(ledger, "_now", lambda: NOW)
    monkeypatch.setattr(pricing, "aws_hourly", lambda *a, **kw: 1.0)
    out = CliRunner().invoke(cli, ["cloud", "cost", "--mine"])
    assert out.exit_code == 0, out.output
    assert "1 instance(s) have no disk size" in out.output
    assert "public IPv4" in out.output
