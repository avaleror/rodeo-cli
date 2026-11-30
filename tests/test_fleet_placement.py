"""provider.placement: auto: plan labs over a geo's regions and reserve first."""
from __future__ import annotations

import pytest

from rodeo.fleet.placement import (
    PlacementError,
    PlacementPlan,
    RegionView,
    Slot,
    allocate,
    candidate_types,
    discover,
    geo_of,
    nearest_home_region,
    probe_latency,
    regions_in_geo,
    reserve_plan,
)

V = {"m8id.8xlarge": 32, "i7i.8xlarge": 32, "m8id.4xlarge": 16}


def _view(region, quota=1152, used=0, azs=("a", "b", "c"), offered=None, latency=10.0):
    subnets = {f"{region}{z}": f"subnet-{region}{z}" for z in azs}
    offered = offered or {"m8id.8xlarge": sorted(subnets)}
    return RegionView(region, latency, quota, used, subnets, offered)


def _err(code):
    e = Exception(code)
    e.response = {"Error": {"Code": code, "Message": code}}
    return e


def test_geo_groups():
    assert geo_of("eu-north-1") == "emea" and geo_of("me-central-1") == "emea"
    assert geo_of("ap-southeast-2") == "apac"
    assert geo_of("us-east-1") == "americas" and geo_of("sa-east-1") == "americas"
    assert regions_in_geo("apac", ["eu-west-1", "ap-south-1", "us-east-1"]) == ["ap-south-1"]
    with pytest.raises(Exception, match="unknown geo"):
        regions_in_geo("mars", [])


def test_nearest_region_fills_first_up_to_its_share_and_spreads_azs():
    views = [_view("eu-west-3"), _view("eu-west-2")]
    slots, left = allocate(40, views, ["m8id.8xlarge"], V, share=0.7)
    # 1152 * 0.7 = 806 vCPU -> 25 labs in the nearest region, the rest next door
    assert left == 0
    first = [s for s in slots if s.region == "eu-west-3"]
    assert sum(s.count for s in first) == 25
    assert sorted(s.count for s in first) == [8, 8, 9]
    assert sum(s.count for s in slots if s.region == "eu-west-2") == 15


def test_used_quota_and_per_region_cap_are_respected():
    views = [_view("eu-west-3", used=1000), _view("eu-west-2")]
    slots, left = allocate(5, views, ["m8id.8xlarge"], V, share=1.0, per_region_max=2)
    by = {s.region: 0 for s in slots}
    for s in slots:
        by[s.region] += s.count
    assert by == {"eu-west-3": 2, "eu-west-2": 2} and left == 1


def test_m8id_regions_come_before_any_fallback_even_when_farther():
    near = _view("ap-southeast-1", latency=5.0,
                 offered={"i7i.8xlarge": ["ap-southeast-1a", "ap-southeast-1b", "ap-southeast-1c"]})
    far = _view("ap-south-1", latency=90.0, azs=("a",), quota=128)
    slots, left = allocate(4, [near, far], ["m8id.8xlarge", "i7i.8xlarge"], V, share=1.0)
    by = {(s.region, s.instance_type): s.count for s in slots}
    # 128 vCPU of m8id in the far region first (4 labs), the cheaper type
    assert by == {("ap-south-1", "m8id.8xlarge"): 4} and left == 0


def test_the_fallback_takes_only_what_m8id_could_not():
    near = _view("ap-southeast-1", latency=5.0, offered={"i7i.8xlarge": ["ap-southeast-1a"]})
    far = _view("ap-south-1", latency=90.0, azs=("a",), quota=64)
    slots, left = allocate(5, [near, far], ["m8id.8xlarge", "i7i.8xlarge"], V, share=1.0)
    by = {(s.region, s.instance_type): s.count for s in slots}
    assert by == {("ap-south-1", "m8id.8xlarge"): 2, ("ap-southeast-1", "i7i.8xlarge"): 3}
    assert left == 0


def test_a_region_shares_one_budget_across_types():
    v = _view("x-1", azs=("a", "b"), quota=128,
              offered={"m8id.8xlarge": ["x-1a"], "i7i.8xlarge": ["x-1b"]})
    slots, left = allocate(10, [v], ["m8id.8xlarge", "i7i.8xlarge"], V, share=1.0)
    assert sum(s.count for s in slots) == 4 and left == 6  # 128 vCPU in all, whatever the type


def test_a_region_without_subnets_is_skipped():
    v = RegionView("us-east-1", 1.0, 1152, 0, {}, {"m8id.8xlarge": ["us-east-1a"]}, "no default VPC")
    slots, left = allocate(2, [v, _view("us-east-2")], ["m8id.8xlarge"], V)
    assert {s.region for s in slots} == {"us-east-2"} and left == 0


def test_reserve_replans_a_zone_without_room():
    views = [_view("eu-west-3", azs=("a", "b")), _view("eu-west-2", azs=("a",))]
    made = []

    def reserve(slot, n):
        if slot.az == "eu-west-3a":
            raise _err("InsufficientInstanceCapacity")
        made.append((slot.az, n))
        return f"cr-{slot.az}-{n}"

    got = reserve_plan(4, views, ["m8id.8xlarge"], V, reserve=reserve, cancel=lambda s: None)
    assert sum(s.count for s in got) == 4
    assert all(s.az != "eu-west-3a" for s in got)
    assert all(s.reservation_id for s in got)


def test_reserve_halves_before_giving_up_a_zone():
    tried = []

    def reserve(slot, n):
        tried.append(n)
        if n > 2:
            raise _err("InsufficientInstanceCapacity")
        return "cr-1"

    views = [_view("eu-west-3", azs=("a",)), _view("eu-west-2", azs=("a",))]
    got = reserve_plan(5, views, ["m8id.8xlarge"], V, reserve=reserve, cancel=lambda s: None)
    assert tried[:3] == [5, 2, 2]
    assert sum(s.count for s in got) == 5


def test_no_room_anywhere_cancels_everything_and_says_what_fits():
    cancelled = []

    def reserve(slot, n):
        if slot.region == "eu-west-2":
            raise _err("InsufficientInstanceCapacity")
        return f"cr-{n}"

    views = [_view("eu-west-3", quota=128, azs=("a",)), _view("eu-west-2", azs=("a",))]
    with pytest.raises(PlacementError, match="room for 2 of 6"):
        reserve_plan(6, views, ["m8id.8xlarge"], V, reserve=reserve,
                     cancel=lambda slots: cancelled.extend(slots), share=0.5)
    assert [s.reservation_id for s in cancelled] == ["cr-2"]


def test_quota_error_leaves_the_region():
    def reserve(slot, n):
        if slot.region == "eu-west-3":
            raise _err("InstanceLimitExceeded")
        return "cr-ok"

    views = [_view("eu-west-3", azs=("a",)), _view("eu-west-2", azs=("a",))]
    got = reserve_plan(2, views, ["m8id.8xlarge"], V, reserve=reserve, cancel=lambda s: None)
    assert {s.region for s in got} == {"eu-west-2"}


def test_an_unexpected_error_cancels_what_was_held():
    cancelled = []
    calls = []

    def reserve(slot, n):
        calls.append(slot.region)
        if len(calls) > 1:
            raise _err("UnauthorizedOperation")
        return "cr-ok"

    views = [_view("eu-west-3", azs=("a",), quota=64), _view("eu-west-2", azs=("a",))]
    with pytest.raises(Exception, match="UnauthorizedOperation"):
        reserve_plan(4, views, ["m8id.8xlarge"], V, reserve=reserve,
                     cancel=lambda s: cancelled.extend(s), share=1.0)
    assert [s.reservation_id for s in cancelled] == ["cr-ok"]


def test_plan_assigns_hosts_in_order():
    plan = PlacementPlan("eu-west-3", "emea", [Slot("eu-west-3", "eu-west-3a", "subnet-a", "m8id.8xlarge", 2, "cr-a"),
                                               Slot("eu-west-2", "eu-west-2a", "subnet-b", "i7i.8xlarge", 1, "cr-b")])
    assert plan.provider_placement(["s1", "s2", "s3"]) == [
        {"region": "eu-west-3", "subnet_id": "subnet-a", "instance_type": "m8id.8xlarge",
         "capacity_reservation_id": "cr-a", "hosts": ["s1", "s2"]},
        {"region": "eu-west-2", "subnet_id": "subnet-b", "instance_type": "i7i.8xlarge",
         "capacity_reservation_id": "cr-b", "hosts": ["s3"]},
    ]


def test_candidate_types():
    assert candidate_types("m8id.8xlarge", {}) == ["m8id.8xlarge", "i7i.8xlarge"]
    assert candidate_types("m8id.8xlarge", {"fallback_types": False}) == ["m8id.8xlarge"]
    assert candidate_types("m7i.4xlarge", {"fallback_types": ["m7i.4xlarge", "c7i.4xlarge"]}) == [
        "m7i.4xlarge", "c7i.4xlarge"]


class _Ec2:
    def describe_instances(self, Filters=None):
        return {"Reservations": [{"Instances": [{"InstanceType": "m8id.8xlarge"}, {"InstanceType": "g6.xlarge"}]}]}

    def get_paginator(self, name):
        ec2 = self

        class P:
            def paginate(self, Filters=None):
                return [ec2.describe_instances()]
        return P()

    def describe_instance_types(self, InstanceTypes):
        return {"InstanceTypes": [{"InstanceType": t, "VCpuInfo": {"DefaultVCpus": V.get(t, 4)}}
                                  for t in InstanceTypes]}

    def describe_capacity_reservations(self, Filters=None):
        return {"CapacityReservations": [{"InstanceType": "m8id.4xlarge", "AvailableInstanceCount": 2}]}

    def describe_vpcs(self, Filters=None):
        return {"Vpcs": [{"VpcId": "vpc-1"}]}

    def describe_subnets(self, Filters=None):
        return {"Subnets": [{"AvailabilityZone": "x-1a", "SubnetId": "s-a", "MapPublicIpOnLaunch": True},
                            {"AvailabilityZone": "x-1b", "SubnetId": "s-b", "MapPublicIpOnLaunch": False}]}

    def describe_instance_type_offerings(self, LocationType=None, Filters=None):
        return {"InstanceTypeOfferings": [{"InstanceType": "m8id.8xlarge", "Location": "x-1a"}]}


class _Quotas:
    def get_service_quota(self, ServiceCode, QuotaCode):
        return {"Quota": {"Value": 1152.0}}


def test_discover_counts_running_and_reserved_vcpus():
    v = discover("x-1", ["m8id.8xlarge"], ec2=_Ec2(), quotas=_Quotas())
    assert v.quota == 1152
    assert v.used_vcpus == 32 + 2 * 16  # the GPU instance is another quota
    assert v.subnets == {"x-1a": "s-a"}
    assert v.offered == {"m8id.8xlarge": ["x-1a"]}


def test_discover_skips_a_region_whose_quota_it_cannot_read():
    class NoQuota:
        def get_service_quota(self, **kw):
            raise PermissionError("denied")
    v = discover("x-1", ["m8id.8xlarge"], ec2=_Ec2(), quotas=NoQuota())
    assert v.quota == 0 and "quota unreadable" in v.note


def test_probe_latency_orders_and_marks_unreachable():
    class Conn:
        def close(self):
            pass

    def connect(addr, timeout):
        if "ap-" in addr[0]:
            raise OSError("down")
        return Conn()

    lat = probe_latency(["eu-west-1", "ap-south-1"], connect=connect)
    assert lat["eu-west-1"] < float("inf") and lat["ap-south-1"] == float("inf")


def test_nearest_home_region_in_geo():
    class A:
        def enabled_regions(self, cfg):
            return ["eu-west-1", "eu-west-3", "us-east-1"]
    r = nearest_home_region("emea", aws=A(), latency=lambda rs: {"eu-west-1": 40, "eu-west-3": 20})
    assert r == "eu-west-3"


class _NoVpcEc2(_Ec2):
    def describe_vpcs(self, Filters=None):
        return {"Vpcs": []}

    def describe_availability_zones(self, Filters=None):
        return {"AvailabilityZones": [{"ZoneName": "x-1a"}, {"ZoneName": "x-1b"}]}


def test_a_region_without_a_vpc_is_planned_and_marked():
    v = discover("x-1", ["m8id.8xlarge"], ec2=_NoVpcEc2(), quotas=_Quotas())
    assert v.needs_vpc and v.subnets == {"x-1a": "", "x-1b": ""}
    slots, left = allocate(1, [v], ["m8id.8xlarge"], V)
    assert left == 0 and slots[0].subnet_id == "" and slots[0].az == "x-1a"


def test_the_rodeo_vpc_is_used_when_there_is_no_default_vpc():
    v = discover("x-1", ["m8id.8xlarge"], ec2=_NoVpcEc2(), quotas=_Quotas(), rodeo_subnets={"x-1a": "s-r"})
    # the rodeo VPC's subnet, plus the other AZs (their subnet is made if labs land there)
    assert not v.needs_vpc and v.subnets == {"x-1a": "s-r", "x-1b": ""}


def test_vpc_is_created_only_where_slots_landed():
    from rodeo.fleet.placement import fill_vpc_subnets

    made = []

    class P:
        def ensure_rodeo_vpc(self, cfg, azs):
            made.append((cfg["region"], azs))
            return {az: f"subnet-{az}" for az in azs}

    slots = [Slot("us-east-1", "us-east-1b", "", "m8id.8xlarge", 1, "cr-1"),
             Slot("us-east-2", "us-east-2a", "s-def", "m8id.8xlarge", 1, "cr-2")]
    fill_vpc_subnets(P(), {"region": "us-east-2"}, slots)
    assert made == [("us-east-1", ["us-east-1b"])]
    assert [s.subnet_id for s in slots] == ["subnet-us-east-1b", "s-def"]


class _FakeAws:
    """The AwsHostProvider surface plan_placement uses."""

    def __init__(self, views, fail_vpc=False):
        self.views, self.fail_vpc = views, fail_vpc
        self.reserved, self.cancelled = [], []

    def apply_instance_selection(self, cfg, profile):
        return {**cfg, "instance_type": cfg.get("instance_type") or "m8id.8xlarge"}

    def _client(self, cfg):
        return _Ec2()

    def resolve_ami(self, ec2, cfg):
        return "ami-1"

    def image_platform(self, cfg, ami):
        return "SUSE Linux"

    def reserve_capacity(self, cfg, *, az, instance_type, count, platform, workshop):
        self.reserved.append((cfg["region"], az, count, platform, workshop))
        return f"cr-{len(self.reserved)}"

    def cancel_reservations(self, cfg, ids):
        self.cancelled += ids
        return []

    def ensure_rodeo_vpc(self, cfg, azs):
        if self.fail_vpc:
            raise RuntimeError("VpcLimitExceeded")
        return {az: f"subnet-{az}" for az in azs}


def _inventory(hosts=()):
    from rodeo.fleet.inventory import FleetInventory

    return FleetInventory(name="ws", lab_dir="/", defaults={}, hosts=list(hosts))


def test_plan_placement_reserves_and_assigns_only_new_hosts(monkeypatch):
    from rodeo.fleet import provision as prov
    from rodeo.fleet.inventory import FleetHost

    views = [_view("eu-west-3", azs=("a",)), _view("eu-west-2", azs=("a",))]
    monkeypatch.setattr("rodeo.fleet.placement.plan_regions", lambda cfg, aws, allow_other_geo: ("emea", views))
    aws = _FakeAws(views)
    inv = _inventory([FleetHost(id="s1", ssh="1.2.3.4", labels={"provider_id": "i-1", "rodeo-region": "eu-west-1", "rodeo-subnet": "s-a"})])
    cfg, slots = prov.plan_placement(inv, aws, {"type": "aws", "region": "eu-west-3", "placement": "auto",
                                                "max_per_region": 1}, ["s1", "s2", "s3"])
    assert cfg["placement"][0] == {"region": "eu-west-1", "hosts": ["s1"], "subnet_id": "s-a"}  # stays where it runs
    new = cfg["placement"][1:]
    assert [(p["region"], p["hosts"], p["capacity_reservation_id"]) for p in new] == [
        ("eu-west-3", ["s2"], "cr-1"), ("eu-west-2", ["s3"], "cr-2")]
    assert all(r[3] == "SUSE Linux" and r[4] == "ws" for r in aws.reserved)


def test_plan_placement_cancels_when_the_vpc_cannot_be_made(monkeypatch):
    from rodeo.fleet import provision as prov

    v = _view("us-east-1", azs=("a",))
    v.subnets = {"us-east-1a": ""}
    v.needs_vpc = True
    monkeypatch.setattr("rodeo.fleet.placement.plan_regions", lambda cfg, aws, allow_other_geo: ("americas", [v]))
    aws = _FakeAws([v], fail_vpc=True)
    with pytest.raises(RuntimeError):
        prov.plan_placement(_inventory(), aws, {"type": "aws", "region": "us-east-1", "placement": "auto"}, ["s1"])
    assert aws.cancelled == ["cr-1"]


def test_fleet_provision_cancels_reservations_even_when_the_launch_fails(monkeypatch, tmp_path):
    from rodeo.fleet import provision as prov
    from rodeo.fleet.inventory import FleetInventory

    cancelled = []
    monkeypatch.setattr(prov, "plan_placement", lambda inv, p, cfg, ids, echo: (
        {**cfg, "placement": []}, [Slot("eu-west-3", "eu-west-3a", "s", "m8id.8xlarge", 1, "cr-9")]))
    monkeypatch.setattr("rodeo.fleet.placement.cancel_slots", lambda p, cfg, slots: cancelled.extend(slots))

    class Boom:
        def provision(self, spec, cfg):
            raise RuntimeError("launch failed")

    monkeypatch.setattr(prov, "get_provider", lambda name: Boom())
    monkeypatch.setattr(prov, "resolve_ssh_identity", lambda workshop: "/k")
    inv = FleetInventory(name="ws", lab_dir="/", defaults={}, hosts=[],
                         provider={"type": "aws", "region": "eu-west-3", "placement": "auto", "count": 1})
    with pytest.raises(RuntimeError):
        prov.fleet_provision(inv, tmp_path / "w.yaml", write_inventory=False)
    assert [s.reservation_id for s in cancelled] == ["cr-9"]


def test_preflight_sizes_an_auto_plan(monkeypatch):
    from rodeo.fleet.preflight import check_placement

    views = [_view("eu-west-3", quota=128, azs=("a",)), _view("eu-west-2", quota=64, azs=("a",))]
    monkeypatch.setattr("rodeo.fleet.placement.plan_regions", lambda cfg, aws, allow_other_geo: ("emea", views))

    class A:
        def _client(self, cfg):
            return _Ec2()

    ok = check_placement(_inventory(), {"type": "aws", "region": "eu-west-3"}, "m8id.8xlarge", 3,
                         aws=A())
    assert ok.state == "ok" and "3 of 3" in ok.detail
    views[0].quota, views[1].quota = 128, 64
    full = check_placement(_inventory(), {"type": "aws", "region": "eu-west-3"}, "m8id.8xlarge", 9,
                           aws=A())
    assert full.state == "fail" and "4 of 9" in full.detail


def test_sizes_come_from_a_region_that_offers_the_type():
    from rodeo.fleet.placement import type_vcpus

    asked = []

    class Ec2:
        def __init__(self, region):
            self.region = region

        def describe_instance_types(self, InstanceTypes):
            asked.append((self.region, InstanceTypes))
            return {"InstanceTypes": [{"InstanceType": t, "VCpuInfo": {"DefaultVCpus": V[t]}} for t in InstanceTypes]}

    class A:
        def _client(self, cfg):
            return Ec2(cfg["region"])

    views = [_view("eu-west-3", offered={"i7i.8xlarge": ["eu-west-3a"]}),
             _view("eu-west-2", offered={"m8id.8xlarge": ["eu-west-2a"]})]
    out = type_vcpus(A(), {"region": "eu-west-3"}, ["m8id.8xlarge", "i7i.8xlarge"], views)
    assert out == {"m8id.8xlarge": 32, "i7i.8xlarge": 32}
    assert ("eu-west-2", ["m8id.8xlarge"]) in asked and ("eu-west-3", ["i7i.8xlarge"]) in asked


def test_a_host_whose_subnet_is_gone_is_planned_again(monkeypatch):
    from rodeo.fleet import provision as prov
    from rodeo.fleet.inventory import FleetHost

    views = [_view("eu-west-3", azs=("a",))]
    monkeypatch.setattr("rodeo.fleet.placement.plan_regions", lambda cfg, aws, allow_other_geo: ("emea", views))
    inv = _inventory([FleetHost(id="s1", ssh="1.2.3.4",
                                labels={"provider_id": "i-1", "rodeo-region": "eu-west-1", "rodeo-subnet": "s-pruned"})])
    cfg, _ = prov.plan_placement(inv, _FakeAws(views), {"type": "aws", "region": "eu-west-3", "placement": "auto"},
                                 ["s1"])
    assert [(p["region"], p["hosts"]) for p in cfg["placement"]] == [("eu-west-3", ["s1"])]
