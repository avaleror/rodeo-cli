"""Issue #175 phase 2: `rodeo cloud ls` estimates what each AWS deployment costs:
on-demand price per hour from the AWS Pricing API (cached), and the cost so far."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from click.testing import CliRunner

from rodeo import pricing
from rodeo.providers.aws import AwsHostProvider

# One real answer of `aws pricing get-products` (2026-12-02): i7i.4xlarge, PAYG SUSE, eu-north-1.
PRICE_ITEM = json.dumps({
    "product": {"attributes": {"instanceType": "i7i.4xlarge", "operatingSystem": "SUSE",
                               "regionCode": "eu-north-1"}},
    "terms": {"OnDemand": {"T1": {"priceDimensions": {"D1": {
        "unit": "Hrs", "pricePerUnit": {"USD": "1.7028000000"}}}}}},
})


class FakePricing:
    def __init__(self, items=(PRICE_ITEM,), fail=False):
        self.items, self.fail, self.calls = list(items), fail, []

    def get_products(self, **kw):
        self.calls.append(kw)
        if self.fail:
            raise RuntimeError("AccessDeniedException: pricing:GetProducts")
        return {"PriceList": self.items}


def _filters(call):
    return {f["Field"]: f["Value"] for f in call["Filters"]}


def test_hourly_price_comes_from_the_pricing_api(tmp_path):
    client = FakePricing()
    usd = pricing.aws_hourly("eu-north-1", "i7i.4xlarge", "SUSE Linux", client=client,
                             cache_path=tmp_path / "prices.json")
    assert usd == 1.7028
    f = _filters(client.calls[0])
    assert client.calls[0]["ServiceCode"] == "AmazonEC2"
    # The API only knows TERM_MATCH; anything else is an InvalidParameterException (seen live).
    assert {x["Type"] for x in client.calls[0]["Filters"]} == {"TERM_MATCH"}
    assert f["instanceType"] == "i7i.4xlarge" and f["regionCode"] == "eu-north-1"
    assert f["operatingSystem"] == "SUSE"  # the PAYG SLES licence is part of the price
    assert f["tenancy"] == "Shared" and f["preInstalledSw"] == "NA" and f["capacitystatus"] == "Used"


def test_plain_linux_and_unknown_platforms(tmp_path):
    client = FakePricing()
    pricing.aws_hourly("eu-north-1", "i7i.4xlarge", "Linux/UNIX", client=client,
                       cache_path=tmp_path / "p.json")
    assert _filters(client.calls[0])["operatingSystem"] == "Linux"
    other = FakePricing()
    assert pricing.aws_hourly("eu-north-1", "i7i.4xlarge", "Windows BYOL", client=other,
                              cache_path=tmp_path / "p.json") is None
    assert other.calls == [], "an unknown platform is not guessed"


def test_prices_are_cached_for_a_week(tmp_path):
    cache = tmp_path / "prices.json"
    now = datetime(2026, 12, 2, tzinfo=timezone.utc)
    first = FakePricing()
    pricing.aws_hourly("eu-north-1", "i7i.4xlarge", "SUSE Linux", client=first, cache_path=cache, now=now)
    again = FakePricing()
    assert pricing.aws_hourly("eu-north-1", "i7i.4xlarge", "SUSE Linux", client=again, cache_path=cache,
                              now=now + timedelta(days=6)) == 1.7028
    assert again.calls == []
    stale = FakePricing()
    pricing.aws_hourly("eu-north-1", "i7i.4xlarge", "SUSE Linux", client=stale, cache_path=cache,
                       now=now + timedelta(days=8))
    assert len(stale.calls) == 1


def test_no_access_or_no_match_is_none_never_an_error(tmp_path):
    assert pricing.aws_hourly("eu-north-1", "i7i.4xlarge", "SUSE Linux", client=FakePricing(fail=True),
                              cache_path=tmp_path / "p.json") is None
    assert pricing.aws_hourly("eu-north-1", "i7i.4xlarge", "SUSE Linux", client=FakePricing(items=[]),
                              cache_path=tmp_path / "p2.json") is None


NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)


def _inst(iid, state, hours_ago, *, itype="i7i.4xlarge", platform="SUSE Linux", owner="me", dep="dep1"):
    return {"InstanceId": iid, "InstanceType": itype, "PlatformDetails": platform,
            "State": {"Name": state}, "LaunchTime": NOW - timedelta(hours=hours_ago), "KeyName": "k",
            "Tags": [{"Key": "ManagedBy", "Value": "rodeo"}, {"Key": "rodeo-deployment", "Value": dep},
                     {"Key": "rodeo-owner", "Value": owner}, {"Key": "rodeo-workshop", "Value": "ws"},
                     {"Key": "rodeo-host-id", "Value": iid}]}


class FakeEc2:
    def __init__(self, instances):
        self.instances = instances

    def describe_instances(self, Filters=None, **kw):
        return {"Reservations": [{"Instances": self.instances}]}


def test_deployment_rows_carry_each_instance(tmp_path):
    ec2 = FakeEc2([_inst("i-1", "running", 2), _inst("i-2", "stopped", 5)])
    rows = AwsHostProvider(ec2_client=ec2, sleep=lambda s: None).list_deployments({"region": "eu-north-1"})
    machines = rows[0]["machines"]
    assert {(m["type"], m["platform"], m["state"]) for m in machines} == {
        ("i7i.4xlarge", "SUSE Linux", "running"), ("i7i.4xlarge", "SUSE Linux", "stopped")}
    assert all(m["launched"] for m in machines)


def test_estimate_counts_running_instances_only():
    machines = [{"type": "a", "platform": "SUSE Linux", "state": "running", "launched": NOW - timedelta(hours=2)},
                {"type": "a", "platform": "SUSE Linux", "state": "running", "launched": NOW - timedelta(hours=2)},
                {"type": "a", "platform": "SUSE Linux", "state": "stopped", "launched": NOW - timedelta(hours=9)}]
    per_hour, so_far = pricing.estimate(machines, "eu-north-1", now=NOW, hourly=lambda r, t, p: 1.5)
    assert per_hour == 3.0 and so_far == 6.0
    assert pricing.estimate(machines, "eu-north-1", now=NOW, hourly=lambda r, t, p: None) == (None, None)


def _ls(monkeypatch, *args):
    from rodeo.cli import cli

    ec2 = FakeEc2([])
    prov = AwsHostProvider(ec2_client=ec2, sleep=lambda s: None, caller_ip_fn=lambda: "203.0.113.9")
    owner = prov.owner({"region": "eu-north-1"})
    ec2.instances = [_inst("i-1", "running", 2, owner=owner), _inst("i-2", "running", 2, owner=owner)]
    asked = []

    def hourly(region, itype, platform, **kw):
        asked.append((region, itype, platform))
        return 1.5

    monkeypatch.setattr("rodeo.commands.cloud_cmd.AwsHostProvider", lambda: prov)
    monkeypatch.setattr(pricing, "aws_hourly", hourly)
    return CliRunner().invoke(cli, ["cloud", "ls", "--region", "eu-north-1", *args]), asked


def test_cloud_ls_shows_the_estimate(monkeypatch):
    out, asked = _ls(monkeypatch)
    assert out.exit_code == 0, out.output
    assert "$/h" in out.output and "3.00" in out.output
    assert "so far" in out.output
    assert "estimate" in out.output.lower() and "EBS" in out.output, "the footer says what is left out"
    assert asked and asked[0] == ("eu-north-1", "i7i.4xlarge", "SUSE Linux")


def test_one_failing_price_is_asked_once_per_listing(monkeypatch):
    """No access to the Pricing API must not cost one failed call per deployment."""
    from rodeo.cli import cli

    ec2 = FakeEc2([])
    prov = AwsHostProvider(ec2_client=ec2, sleep=lambda s: None, caller_ip_fn=lambda: "203.0.113.9")
    owner = prov.owner({"region": "eu-north-1"})
    ec2.instances = [_inst(f"i-{n}", "running", 1, owner=owner, dep=f"dep{n}") for n in range(5)]
    asked = []
    monkeypatch.setattr("rodeo.commands.cloud_cmd.AwsHostProvider", lambda: prov)
    monkeypatch.setattr(pricing, "aws_hourly", lambda *a, **k: asked.append(a) or None)
    out = CliRunner().invoke(cli, ["cloud", "ls", "--region", "eu-north-1"])
    assert out.exit_code == 0, out.output
    assert len(asked) == 1, f"asked {len(asked)} times for the same price"


def test_no_cost_skips_pricing(monkeypatch):
    out, asked = _ls(monkeypatch, "--no-cost")
    assert out.exit_code == 0, out.output
    assert "$/h" not in out.output and asked == []


def test_estimate_charges_suse_linux_for_the_started_hour():
    machines = [{"type": "a", "platform": "SUSE Linux", "state": "running", "launched": NOW - timedelta(minutes=49)},
                {"type": "a", "platform": "Linux/UNIX", "state": "running", "launched": NOW - timedelta(minutes=30)}]
    _, so_far = pricing.estimate(machines, "eu-north-1", now=NOW, hourly=lambda r, t, p: 2.0)
    assert so_far == 2.0 + 1.0


def test_billed_hours_rounding():
    assert pricing.billed_hours(0, "SUSE Linux") == 1.0
    assert pricing.billed_hours(3600, "SUSE Linux") == 1.0
    assert pricing.billed_hours(3601, "SUSE Linux") == 2.0
    assert pricing.billed_hours(1800, "SUSE Linux", before=1800) == 0.0   # that hour started earlier
    assert pricing.billed_hours(1800, "Linux/UNIX") == 0.5
    assert pricing.billed_hours(0, "Linux/UNIX") == 0.0


def test_estimate_charges_a_just_launched_suse_instance_one_hour():
    machines = [{"type": "a", "platform": "SUSE Linux", "state": "running", "launched": NOW}]
    assert pricing.estimate(machines, "eu-north-1", now=NOW, hourly=lambda r, t, p: 2.0) == (2.0, 2.0)
