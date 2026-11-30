"""The VPC rodeo makes in a region with no default VPC, and its cleanup."""
from __future__ import annotations

from rodeo.providers.aws import TAG_CREATED_AT, TAG_OWNER, AwsHostProvider
from tests.conftest import TEST_OWNER


class _VpcEc2:
    def __init__(self):
        self.vpcs, self.subnets, self.igws, self.routes, self.enis, self.calls = {}, {}, {}, [], [], []
        self.sgs = []

    def _match(self, tags, filters):
        for f in filters or []:
            if f["Name"].startswith("tag:"):
                k = f["Name"][4:]
                if not any(t["Key"] == k and t["Value"] in f["Values"] for t in tags):
                    return False
        return True

    def describe_vpcs(self, Filters=None, VpcIds=None):
        vs = [v for v in self.vpcs.values() if self._match(v["Tags"], Filters)]
        if VpcIds:
            vs = [v for v in vs if v["VpcId"] in VpcIds]
        return {"Vpcs": vs}

    def create_vpc(self, CidrBlock, TagSpecifications):
        vid = f"vpc-{len(self.vpcs) + 1}"
        self.vpcs[vid] = {"VpcId": vid, "Tags": TagSpecifications[0]["Tags"]}
        return {"Vpc": self.vpcs[vid]}

    def get_waiter(self, name):
        class W:
            def wait(self, **kw):
                pass
        return W()

    def create_tags(self, Resources, Tags):
        for vid in Resources:
            keys = {t["Key"] for t in Tags}
            v = self.vpcs[vid]
            v["Tags"] = [t for t in v["Tags"] if t["Key"] not in keys] + list(Tags)

    def describe_capacity_reservations(self, Filters=None):
        return {"CapacityReservations": list(getattr(self, "crs", []))}

    def modify_vpc_attribute(self, **kw):
        self.calls.append(("modify_vpc", kw))

    def describe_internet_gateways(self, Filters=None):
        vpc = Filters[0]["Values"][0]
        return {"InternetGateways": [g for g in self.igws.values() if g["vpc"] == vpc]}

    def create_internet_gateway(self, TagSpecifications):
        gid = f"igw-{len(self.igws) + 1}"
        self.igws[gid] = {"InternetGatewayId": gid, "vpc": None}
        return {"InternetGateway": self.igws[gid]}

    def attach_internet_gateway(self, InternetGatewayId, VpcId):
        self.igws[InternetGatewayId]["vpc"] = VpcId

    def detach_internet_gateway(self, InternetGatewayId, VpcId):
        self.calls.append(("detach", InternetGatewayId))

    def delete_internet_gateway(self, InternetGatewayId):
        self.igws.pop(InternetGatewayId)

    def describe_route_tables(self, Filters=None):
        return {"RouteTables": [{"RouteTableId": "rtb-1", "Routes": list(self.routes)}]}

    def create_route(self, RouteTableId, DestinationCidrBlock, GatewayId):
        self.routes.append({"DestinationCidrBlock": DestinationCidrBlock, "GatewayId": GatewayId})

    def describe_subnets(self, Filters=None):
        vpc = Filters[0]["Values"][0]
        return {"Subnets": [s for s in self.subnets.values() if s["VpcId"] == vpc]}

    def create_subnet(self, VpcId, CidrBlock, AvailabilityZone, TagSpecifications):
        sid = f"subnet-{len(self.subnets) + 1}"
        self.subnets[sid] = {"SubnetId": sid, "VpcId": VpcId, "CidrBlock": CidrBlock,
                             "AvailabilityZone": AvailabilityZone, "Tags": TagSpecifications[0]["Tags"]}
        return {"Subnet": self.subnets[sid]}

    def modify_subnet_attribute(self, SubnetId, MapPublicIpOnLaunch):
        self.subnets[SubnetId]["MapPublicIpOnLaunch"] = MapPublicIpOnLaunch["Value"]

    def delete_subnet(self, SubnetId):
        self.subnets.pop(SubnetId)

    def describe_network_interfaces(self, Filters=None):
        return {"NetworkInterfaces": list(self.enis)}

    def describe_security_groups(self, Filters=None):
        return {"SecurityGroups": list(self.sgs)}

    def delete_security_group(self, GroupId):
        self.calls.append(("delete_sg", GroupId))

    def delete_vpc(self, VpcId):
        self.vpcs.pop(VpcId)


def _aws(fake):
    return AwsHostProvider(ec2_client=fake, sleep=lambda s: None)


CFG = {"type": "aws", "region": "us-east-1"}


def test_vpc_is_made_once_with_a_public_subnet_per_az():
    fake = _VpcEc2()
    p = _aws(fake)
    first = p.ensure_rodeo_vpc(CFG, ["us-east-1a", "us-east-1b"])
    assert len(fake.vpcs) == 1 and len(first) == 2
    assert all(s["MapPublicIpOnLaunch"] for s in fake.subnets.values())
    assert fake.routes == [{"DestinationCidrBlock": "0.0.0.0/0", "GatewayId": "igw-1"}]
    tags = {t["Key"]: t["Value"] for t in next(iter(fake.vpcs.values()))["Tags"]}
    assert tags["ManagedBy"] == "rodeo" and tags[TAG_OWNER] == TEST_OWNER
    again = p.ensure_rodeo_vpc(CFG, ["us-east-1a", "us-east-1c"])
    assert again["us-east-1a"] == first["us-east-1a"]  # reused
    assert len(fake.vpcs) == 1 and len(fake.igws) == 1 and len(fake.routes) == 1
    assert len({s["CidrBlock"] for s in fake.subnets.values()}) == 3


def test_someone_elses_rodeo_vpc_is_not_used():
    fake = _VpcEc2()
    fake.vpcs["vpc-x"] = {"VpcId": "vpc-x", "Tags": [{"Key": "ManagedBy", "Value": "rodeo"},
                                                     {"Key": "rodeo-resource", "Value": "vpc"},
                                                     {"Key": TAG_OWNER, "Value": "someone-else"}]}
    assert _aws(fake).rodeo_vpc_subnets(CFG) == {}


def test_prune_deletes_an_old_empty_vpc_and_keeps_a_busy_one():
    fake = _VpcEc2()
    p = _aws(fake)
    p.ensure_rodeo_vpc(CFG, ["us-east-1a"])
    vpc = next(iter(fake.vpcs.values()))
    vpc["Tags"] = [t for t in vpc["Tags"] if t["Key"] != TAG_CREATED_AT] + [
        {"Key": TAG_CREATED_AT, "Value": "2026-01-01T00:00:00Z"}]
    fake.enis = [{"NetworkInterfaceId": "eni-1"}]
    assert p.prune_rodeo_vpc(CFG) == []  # something still runs there
    fake.enis = []
    dry = p.prune_rodeo_vpc(CFG, dry_run=True)
    assert dry[0].detail == "would delete (empty)" and fake.vpcs
    done = p.prune_rodeo_vpc(CFG)
    assert done[0].detail == "deleted (empty)" and not fake.vpcs and not fake.subnets and not fake.igws


def test_a_new_vpc_waits_for_the_grace():
    fake = _VpcEc2()
    p = _aws(fake)
    p.ensure_rodeo_vpc(CFG, ["us-east-1a"])
    assert p.prune_rodeo_vpc(CFG) == []


def test_reusing_the_vpc_restarts_its_grace():
    fake = _VpcEc2()
    p = _aws(fake)
    p.ensure_rodeo_vpc(CFG, ["us-east-1a"])
    vpc = next(iter(fake.vpcs.values()))
    vpc["Tags"] = [t for t in vpc["Tags"] if t["Key"] != TAG_CREATED_AT] + [
        {"Key": TAG_CREATED_AT, "Value": "2026-01-01T00:00:00Z"}]
    p.ensure_rodeo_vpc(CFG, ["us-east-1a"])  # a new run is about to launch here
    assert p.prune_rodeo_vpc(CFG) == []


def test_an_open_reservation_keeps_the_vpc():
    fake = _VpcEc2()
    p = _aws(fake)
    p.ensure_rodeo_vpc(CFG, ["us-east-1a"])
    vpc = next(iter(fake.vpcs.values()))
    vpc["Tags"] = [t for t in vpc["Tags"] if t["Key"] != TAG_CREATED_AT] + [
        {"Key": TAG_CREATED_AT, "Value": "2026-01-01T00:00:00Z"}]
    fake.crs = [{"CapacityReservationId": "cr-1", "Tags": [{"Key": "rodeo-resource", "Value": "capacity-reservation"}]}]
    assert p.prune_rodeo_vpc(CFG) == []
