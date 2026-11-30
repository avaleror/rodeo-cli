"""Tests for AWS HostProvider and fleet provision (mocked EC2)."""
from __future__ import annotations

import textwrap
from pathlib import Path

import pytest
from click.testing import CliRunner

from rodeo.config import ConfigError
from rodeo.fleet.inventory import desired_host_ids, load_inventory, merge_provisioned_hosts
from rodeo.fleet.provision import fleet_deprovision, fleet_provision
from rodeo.providers.aws import AwsHostProvider
from rodeo.providers.base import ProvisionedHost


@pytest.fixture
def managed_ssh(tmp_path, monkeypatch):
    """Point managed ~/.rodeo/ssh at a temp dir and generate a key."""
    ssh_dir = tmp_path / "managed-ssh"
    monkeypatch.setattr("rodeo.paths.rodeo_ssh_dir", lambda: ssh_dir)
    monkeypatch.setattr("rodeo.ssh_key.rodeo_ssh_dir", lambda: ssh_dir)
    from rodeo.ssh_key import ensure_rodeo_ssh_key

    ensure_rodeo_ssh_key()
    return ssh_dir


class _FakeEC2:
    def __init__(self) -> None:
        self.instances: dict[str, dict] = {}
        self._n = 0
        self.terminated: list[str] = []
        self.started: list[str] = []
        self.key_pairs: dict[str, dict] = {}
        self.imported: list[str] = []

    def describe_regions(self, Filters=None, AllRegions=None):
        return {"Regions": [{"RegionName": "eu-central-1"}]}

    def describe_key_pairs(self, KeyNames=None, Filters=None):
        if Filters is not None:
            pairs = list(self.key_pairs.values())
            for f in Filters:
                key = f["Name"].split(":", 1)[1]
                pairs = [p for p in pairs if any(
                    t["Key"] == key and t["Value"] in f["Values"] for t in p.get("Tags") or [])]
            return {"KeyPairs": pairs}
        names = KeyNames or []
        pairs = [self.key_pairs[n] for n in names if n in self.key_pairs]
        if names and not pairs:
            err = Exception("InvalidKeyPair.NotFound")
            err.response = {"Error": {"Code": "InvalidKeyPair.NotFound"}}  # type: ignore[attr-defined]
            raise err
        return {"KeyPairs": pairs}

    def import_key_pair(self, KeyName, PublicKeyMaterial, TagSpecifications=None):
        import base64
        import hashlib

        blob = base64.b64decode(PublicKeyMaterial.decode().split()[1])
        fp = base64.b64encode(hashlib.sha256(blob).digest()).decode()  # EC2 style
        tags = [t for spec in TagSpecifications or [] for t in spec.get("Tags") or []]
        self.key_pairs[KeyName] = {"KeyName": KeyName, "KeyFingerprint": fp, "Tags": tags,
                                   "KeyPairId": f"key-{len(self.key_pairs) + 1:04d}"}
        self.imported.append(KeyName)
        return {"KeyName": KeyName, "KeyFingerprint": fp}

    def delete_key_pair(self, KeyName):
        self.deleted_key_pairs = getattr(self, "deleted_key_pairs", [])
        self.deleted_key_pairs.append(KeyName)
        self.key_pairs.pop(KeyName, None)
        return {}

    def describe_images(self, Owners=None, Filters=None):
        # Prefer explicit test fixtures; default Leap-like image when filtering.
        images = getattr(self, "images", None)
        if images is None:
            images = [
                {
                    "ImageId": "ami-leap-newest",
                    "Name": "openSUSE Leap 16.0 (x86_64) - v20260629",
                    "CreationDate": "2026-06-29T00:00:00.000Z",
                    "State": "available",
                    "Architecture": "x86_64",
                },
                {
                    "ImageId": "ami-leap-older",
                    "Name": "openSUSE Leap 16.0 (x86_64) - v20260101",
                    "CreationDate": "2026-01-01T00:00:00.000Z",
                    "State": "available",
                    "Architecture": "x86_64",
                },
            ]
        return {"Images": list(images)}

    def describe_subnets(self, SubnetIds=None, Filters=None):
        return {"Subnets": [{"SubnetId": (SubnetIds or ["subnet-1"])[0], "VpcId": "vpc-1"}]}

    def describe_route_tables(self, Filters=None):
        # Default: a public subnet (0.0.0.0/0 -> igw). Tests override
        # .route_tables to model NAT-only or isolated subnets.
        tables = getattr(self, "route_tables", None)
        if tables is None:
            tables = [
                {
                    "RouteTableId": "rtb-1",
                    "Routes": [
                        {"DestinationCidrBlock": "172.31.0.0/16", "GatewayId": "local"},
                        {
                            "DestinationCidrBlock": "0.0.0.0/0",
                            "GatewayId": "igw-1",
                            "State": "active",
                        },
                    ],
                }
            ]
        # Honour the main-route-table lookup by returning the same set.
        return {"RouteTables": tables}

    def describe_instance_type_offerings(self, LocationType=None, Filters=None):
        values = []
        for f in Filters or []:
            if f.get("Name") == "instance-type":
                values = list(f.get("Values") or [])
        return {
            "InstanceTypeOfferings": [
                {"InstanceType": v, "Location": "eu-central-1"} for v in values
            ]
        }

    def describe_instances(self, Filters=None, InstanceIds=None):
        items = list(self.instances.values())
        if InstanceIds:
            items = [i for i in items if i["InstanceId"] in InstanceIds]
        if Filters:
            for f in Filters:
                name = f["Name"]
                values = set(f["Values"])
                if name.startswith("tag:"):
                    key = name.split(":", 1)[1]
                    items = [
                        i
                        for i in items
                        if any(
                            t["Key"] == key and t["Value"] in values
                            for t in i.get("Tags") or []
                        )
                    ]
                elif name == "instance-state-name":
                    items = [i for i in items if i["State"]["Name"] in values]
                elif name == "instance-id":
                    items = [i for i in items if i["InstanceId"] in values]
        return {"Reservations": [{"Instances": items}] if items else []}

    def create_tags(self, Resources, Tags):
        self.tagged = getattr(self, "tagged", [])
        self.tagged.append((list(Resources), list(Tags)))
        pools = [self.instances, getattr(self, "security_groups", {})]
        by_pair_id = {p.get("KeyPairId"): p for p in self.key_pairs.values()}
        for rid in Resources:
            target = next((pool[rid] for pool in pools if rid in pool), None) or by_pair_id.get(rid)
            if target is None:
                continue
            keys = {t["Key"] for t in Tags}
            target["Tags"] = [t for t in target.get("Tags") or [] if t["Key"] not in keys] + list(Tags)
        return {}

    def run_instances(self, **kwargs):
        if kwargs.get("DryRun"):
            err = Exception("DryRunOperation")
            err.response = {  # type: ignore[attr-defined]
                "Error": {"Code": "DryRunOperation", "Message": "Request would have succeeded"}
            }
            raise err
        self._n += 1
        iid = f"i-{self._n:08d}"
        tags = []
        for spec in kwargs.get("TagSpecifications") or []:
            tags.extend(spec.get("Tags") or [])
        inst = {
            "InstanceId": iid,
            "State": {"Name": "pending"},
            "PublicIpAddress": "",
            "Tags": tags,
            "KeyName": kwargs.get("KeyName"),
        }
        self.instances[iid] = inst
        # immediately become running with IP on next describe (simulate wait loop)
        inst["State"] = {"Name": "running"}
        inst["PublicIpAddress"] = f"203.0.113.{self._n}"
        return {"Instances": [inst]}

    def terminate_instances(self, InstanceIds):
        self.terminated.extend(InstanceIds)
        for iid in InstanceIds:
            if iid in self.instances:
                self.instances[iid]["State"] = {"Name": "shutting-down"}
        return {}

    def start_instances(self, InstanceIds):
        self.started.extend(InstanceIds)
        for iid in InstanceIds:
            if iid in self.instances:
                self.instances[iid]["State"] = {"Name": "running"}
        return {}


def _aws_workshop(tmp_path: Path, *, hosts: str = "hosts: []", count: int = 2) -> Path:
    path = tmp_path / "workshop.yaml"
    path.write_text(
        textwrap.dedent(
            f"""
            name: demo
            lab:
              dir: /root/lab
              profile: harvester
            defaults:
              ssh_user: ec2-user
            provider:
              type: aws
              count: {count}
              region: eu-central-1
              instance_type: m7i.metal-24xl
              ami: ami-abc
              subnet_id: subnet-1
              security_group_ids: [sg-1]
            {hosts}
            """
        )
    )
    return path


def test_load_inventory_allows_empty_hosts_with_provider(tmp_path):
    path = _aws_workshop(tmp_path)
    inv = load_inventory(path)
    assert inv.hosts == []
    assert inv.provider["type"] == "aws"
    assert desired_host_ids(inv) == ["student-01", "student-02"]


def test_aws_validate_requires_fields():
    p = AwsHostProvider(ec2_client=_FakeEC2(), sleep=lambda s: None)
    with pytest.raises(ConfigError, match="region"):
        p.validate({"type": "aws", "instance_type": "m7i.metal-24xl"})


def test_aws_rejects_tiny_instance_type():
    p = AwsHostProvider(ec2_client=_FakeEC2(), sleep=lambda s: None)
    with pytest.raises(ConfigError, match="too small"):
        p.validate(
            {
                "type": "aws",
                "region": "eu-central-1",
                "instance_type": "t3.xlarge",
                "ami": "ami-x",
                "key_name": "k",
                "subnet_id": "subnet-1",
                "security_group_ids": ["sg-1"],
            }
        )


def test_aws_validate_without_key_name():
    p = AwsHostProvider(ec2_client=_FakeEC2(), sleep=lambda s: None)
    p.validate(
        {
            "type": "aws",
            "region": "eu-central-1",
            "instance_type": "i7i.8xlarge",
            "subnet_id": "subnet-1",
            "security_group_ids": ["sg-1"],
        }
    )


def test_resolve_ami_explicit():
    p = AwsHostProvider(ec2_client=_FakeEC2(), sleep=lambda s: None)
    assert p.resolve_ami(p._ec2, {"ami": "ami-pinned"}) == "ami-pinned"


def test_resolve_ami_leap_filter_picks_newest():
    fake = _FakeEC2()
    p = AwsHostProvider(ec2_client=fake, sleep=lambda s: None)
    assert p.resolve_ami(fake, {}) == "ami-leap-newest"
    assert (
        p.resolve_ami(fake, {"ami_name_filter": "openSUSE Leap 16.0 (x86_64)*"})
        == "ami-leap-newest"
    )


def test_resolve_ami_no_match():
    fake = _FakeEC2()
    fake.images = []
    p = AwsHostProvider(ec2_client=fake, sleep=lambda s: None)
    with pytest.raises(ConfigError, match="no AMI matched"):
        p.resolve_ami(fake, {"ami_name_filter": "nope*"})


def test_aws_create_enables_nested_virt_by_default_on_i7i(managed_ssh, monkeypatch):
    fake = _FakeEC2()
    captured: dict = {}

    def capture_run(**kwargs):
        captured.update(kwargs)
        return _FakeEC2.run_instances(fake, **kwargs)

    fake.run_instances = capture_run  # type: ignore[method-assign]
    p = AwsHostProvider(ec2_client=fake, sleep=lambda s: None)
    monkeypatch.setattr(
        "rodeo.providers.aws.AwsHostProvider._wait_ssh",
        lambda *a, **k: None,
    )
    from rodeo.providers.base import ProvisionSpec

    p.provision(
        ProvisionSpec(
            workshop="demo",
            host_ids=["primary"],
            ssh_user="ec2-user",
            wait_ssh=False,
        ),
        {
            "type": "aws",
            "region": "us-east-1",
            "instance_type": "i7i.8xlarge",
            "ami": "ami-x",
            "subnet_id": "subnet-1",
            "security_group_ids": ["sg-1"],
        },
    )
    assert captured.get("CpuOptions") == {"NestedVirtualization": "enabled"}
    # Each deployment gets its own key pair, never the shared "rodeo" one.
    assert captured.get("KeyName", "").startswith("rodeo-demo-")
    assert fake.imported == [captured["KeyName"]]
    ud = captured.get("UserData") or ""
    assert "#cloud-config" in ud
    assert "NOPASSWD:ALL" in ud
    assert "PermitRootLogin prohibit-password" in ud


def test_aws_rejects_nested_virt_false_on_virtual_type():
    p = AwsHostProvider(ec2_client=_FakeEC2(), sleep=lambda s: None)
    with pytest.raises(ConfigError, match="nested_virtualization"):
        p.validate(
            {
                "type": "aws",
                "region": "us-east-1",
                "instance_type": "i7i.8xlarge",
                "ami": "ami-x",
                "key_name": "k",
                "subnet_id": "subnet-1",
                "security_group_ids": ["sg-1"],
                "nested_virtualization": False,
            }
        )


def test_ownership_tags_managed_by_rodeo():
    from rodeo.providers.base import TAG_MANAGED_BY_VALUE, ownership_tags

    tags = ownership_tags("demo", "primary")
    assert tags["ManagedBy"] == "rodeo"
    assert TAG_MANAGED_BY_VALUE == "rodeo"
    assert tags["rodeo-host-id"] == "primary"


def test_aws_provision_create_and_reuse(tmp_path, managed_ssh, monkeypatch):
    path = _aws_workshop(tmp_path, count=1)
    inv = load_inventory(path)
    fake = _FakeEC2()
    provider = AwsHostProvider(ec2_client=fake, sleep=lambda s: None)
    monkeypatch.setattr("rodeo.fleet.provision.get_provider", lambda name: provider)
    monkeypatch.setattr(
        "rodeo.providers.aws.AwsHostProvider._wait_ssh",
        lambda self, spec, host, timeout=600.0: None,
    )

    hosts = fleet_provision(inv, path, wait_ssh=False)
    assert len(hosts) == 1
    assert hosts[0].id == "student-01"
    assert hosts[0].provider_id == "i-00000001"
    assert hosts[0].labels["provision_action"] == "create"

    # second run reuses
    hosts2 = fleet_provision(inv, path, wait_ssh=False)
    assert hosts2[0].labels["provision_action"] == "reuse"
    assert len(fake.instances) == 1

    # inventory written
    reloaded = load_inventory(path)
    assert len(reloaded.hosts) == 1
    assert reloaded.hosts[0].public_ip == "203.0.113.1"


def test_fleet_provision_sizes_instance_tier_by_lab_profile(tmp_path, managed_ssh, monkeypatch):
    """instance_tier must resolve through lab.profile, not the harvester fallback."""
    path = tmp_path / "workshop.yaml"
    path.write_text(
        textwrap.dedent(
            """
            name: demo
            lab:
              dir: /root/lab
              profile: rancher
            defaults:
              ssh_user: ec2-user
            provider:
              type: aws
              count: 1
              region: eu-central-1
              instance_tier: recommended
              ami: ami-abc
              subnet_id: subnet-1
              security_group_ids: [sg-1]
            hosts: []
            """
        )
    )
    inv = load_inventory(path)
    seen: dict = {}
    provider = AwsHostProvider(ec2_client=_FakeEC2(), sleep=lambda s: None)

    def capture(spec, cfg):
        seen.update(provider.apply_instance_selection(
            cfg, profile=str(cfg.get("lab_profile") or "harvester")))
        return []

    monkeypatch.setattr(provider, "provision", capture)
    monkeypatch.setattr("rodeo.fleet.provision.get_provider", lambda name: provider)
    fleet_provision(inv, path, wait_ssh=False, write_inventory=False)
    assert seen["lab_profile"] == "rancher"
    assert seen["instance_type"] == "m8id.4xlarge"


def test_aws_provision_reports_the_dead_man_expiry_and_reuse_keeps_it(tmp_path, managed_ssh, monkeypatch):
    path = _aws_workshop(tmp_path, count=1)
    inv = load_inventory(path)
    fake = _FakeEC2()
    provider = AwsHostProvider(ec2_client=fake, sleep=lambda s: None)
    monkeypatch.setattr("rodeo.fleet.provision.get_provider", lambda name: provider)
    monkeypatch.setattr(
        "rodeo.providers.aws.AwsHostProvider._wait_ssh",
        lambda self, spec, host, timeout=600.0: None,
    )

    created = fleet_provision(inv, path, wait_ssh=False)[0]
    expiry = created.labels["expires_at"]
    tag = {t["Key"]: t["Value"] for t in fake.instances["i-00000001"]["Tags"]}
    assert tag["rodeo-expires-at"] == expiry

    # Re-provisioning an existing host does not push its expiry back.
    reused = fleet_provision(inv, path, wait_ssh=False)[0]
    assert reused.labels["provision_action"] == "reuse"
    assert reused.labels["expires_at"] == expiry


def test_aws_provision_restarts_stopped_instance(tmp_path, managed_ssh, monkeypatch):
    path = _aws_workshop(tmp_path, count=1)
    inv = load_inventory(path)
    fake = _FakeEC2()
    provider = AwsHostProvider(ec2_client=fake, sleep=lambda s: None)
    monkeypatch.setattr("rodeo.fleet.provision.get_provider", lambda name: provider)
    monkeypatch.setattr(
        "rodeo.providers.aws.AwsHostProvider._wait_ssh",
        lambda *a, **k: None,
    )
    fleet_provision(inv, path, wait_ssh=False)
    iid = next(iter(fake.instances))
    fake.instances[iid]["State"] = {"Name": "stopped"}

    hosts = fleet_provision(inv, path, wait_ssh=False)
    assert fake.started == [iid]
    assert hosts[0].labels["provision_action"] == "reuse"
    assert fake.instances[iid]["State"]["Name"] == "running"


def test_aws_deprovision_only_tagged(tmp_path, managed_ssh, monkeypatch):
    path = _aws_workshop(tmp_path, count=1)
    inv = load_inventory(path)
    fake = _FakeEC2()
    provider = AwsHostProvider(ec2_client=fake, sleep=lambda s: None)
    monkeypatch.setattr("rodeo.fleet.provision.get_provider", lambda name: provider)
    monkeypatch.setattr(
        "rodeo.providers.aws.AwsHostProvider._wait_ssh",
        lambda *a, **k: None,
    )
    fleet_provision(inv, path, wait_ssh=False)
    results = fleet_deprovision(inv)
    assert results[0].ok is True
    assert fake.terminated == ["i-00000001"]


def test_aws_missing_boto3_message(monkeypatch):
    from rodeo.providers import aws as aws_mod

    def boom():
        raise ConfigError(
            "AWS provider requires boto3 — install with: pip install 'rodeo-cli[aws]'"
        )

    monkeypatch.setattr(aws_mod, "_require_boto3", boom)
    p = AwsHostProvider(sleep=lambda s: None)
    with pytest.raises(ConfigError, match="boto3"):
        p._client({"region": "eu-central-1"})


def test_merge_preserves_order(tmp_path):
    path = tmp_path / "w.yaml"
    path.write_text(
        textwrap.dedent(
            """
            name: x
            lab: {dir: /root/lab}
            hosts:
              - id: a
                ssh: 1.1.1.1
              - id: b
                ssh: 2.2.2.2
            """
        )
    )
    merge_provisioned_hosts(
        path,
        [
            ProvisionedHost(
                id="b",
                ssh="9.9.9.9",
                public_ip="9.9.9.9",
                labels={"provider": "aws"},
                provider_id="i-b",
            )
        ],
    )
    inv = load_inventory(path)
    assert [h.id for h in inv.hosts] == ["a", "b"]
    assert inv.hosts[1].public_ip == "9.9.9.9"


def test_fleet_provision_cli(managed_ssh, monkeypatch, tmp_path):
    path = _aws_workshop(tmp_path, count=1)
    fake = _FakeEC2()
    provider = AwsHostProvider(ec2_client=fake, sleep=lambda s: None)
    monkeypatch.setattr("rodeo.fleet.provision.get_provider", lambda name: provider)
    monkeypatch.setattr(
        "rodeo.providers.aws.AwsHostProvider._wait_ssh",
        lambda *a, **k: None,
    )
    from rodeo.cli import cli

    result = CliRunner().invoke(
        cli,
        ["fleet", "provision", "-f", str(path), "--no-wait-ssh", "--output", "json"],
    )
    assert result.exit_code == 0, result.output
    assert "student-01" in result.output


def test_default_ami_filter_matches_the_published_sles_payg_name():
    """Regression, twice over.

    The original filter was written from a Marketplace listing title
    ("openSUSE Leap 16.0 (x86_64)*"), which is not the AMI Name field, so it
    matched zero images in every region. The replacement must match a real
    published Name — and must exclude the neighbouring SLES variants, which are
    different images that happen to share the prefix. A loose "v*" instead of
    the v???????? date anchor silently selects the -ecs- build.
    """
    from fnmatch import fnmatch

    from rodeo.providers.aws import DEFAULT_AMI_NAME_FILTER as pat

    assert fnmatch("suse-sles-16-0-v20260625-hvm-ssd-x86_64", pat)
    for other in (
        "suse-sles-16-0-v20260703-ecs-hvm-ssd-x86_64",       # ECS-optimised
        "suse-sles-16-0-sapcal-v20260701-hvm-ssd-x86_64",    # SAP
        "suse-sles-16-0-chost-byos-v20260805-hvm-ssd-x86_64",  # BYOS, no repos
        "suse-sles-16-0-v20260625-hvm-ssd-arm64",            # wrong arch
        "openSUSE-Leap-16-0-v20260629-hvm-ssd-x86_64-5535c495",  # not SLES
    ):
        assert not fnmatch(other, pat), other


def test_default_instance_type_is_nested_virt_capable_and_ami_allows_it():
    """The two defaults have to be compatible with each other: nested virt via
    CpuOptions needs a 7th-gen Intel type, and the AMI's publisher must permit
    it. Leap 16 + i7i.8xlarge shipped as the pair and could never launch —
    Marketplace forbids i7i — so this pins the invariant rather than the values.
    """
    from rodeo.providers.aws import DEFAULT_AMI_NAME_FILTER, DEFAULT_INSTANCE_TYPE

    assert DEFAULT_INSTANCE_TYPE.split(".")[0] in {"i7i", "m7i", "c7i", "r7i"}
    # Amazon-published SUSE images carry no Marketplace instance-type
    # restrictions; a Marketplace-only image (openSUSE Leap) does.
    assert "sles" in DEFAULT_AMI_NAME_FILTER


def _ingress_cfg(**over):
    cfg = {
        "type": "aws",
        "region": "eu-north-1",
        "subnet_id": "subnet-1",
        "security_group_ids": ["sg-1"],
        "instance_type": "i7i.8xlarge",
    }
    cfg.update(over)
    return cfg


def test_public_ingress_passes_when_subnet_routes_to_an_igw():
    AwsHostProvider().assert_public_ingress(_FakeEC2(), _ingress_cfg())


def test_public_ingress_rejects_subnet_with_no_default_route():
    """The real failure we hit: a VPC with no internet gateway at all. AWS still
    assigns a public IP, so provision looks fine and the deploy hangs on SSH."""
    ec2 = _FakeEC2()
    ec2.route_tables = [
        {
            "RouteTableId": "rtb-isolated",
            "Routes": [
                {"DestinationCidrBlock": "172.31.0.0/16", "GatewayId": "local"},
                {"GatewayId": "vpce-1", "State": "active"},
            ],
        }
    ]
    with pytest.raises(ConfigError, match="no 0.0.0.0/0 route to an internet gateway"):
        AwsHostProvider().assert_public_ingress(ec2, _ingress_cfg())


def test_public_ingress_rejects_nat_only_subnet_with_a_specific_message():
    """NAT gives egress but no inbound, so it looks healthy while students still
    cannot reach the host. Worth its own message rather than the generic one."""
    ec2 = _FakeEC2()
    ec2.route_tables = [
        {
            "RouteTableId": "rtb-private",
            "Routes": [
                {
                    "DestinationCidrBlock": "0.0.0.0/0",
                    "NatGatewayId": "nat-1",
                    "State": "active",
                }
            ],
        }
    ]
    with pytest.raises(ConfigError, match="egress-only"):
        AwsHostProvider().assert_public_ingress(ec2, _ingress_cfg())


def test_public_ingress_ignores_blackholed_igw_route():
    """A detached gateway leaves a blackhole route behind; it must not count."""
    ec2 = _FakeEC2()
    ec2.route_tables = [
        {
            "RouteTableId": "rtb-stale",
            "Routes": [
                {
                    "DestinationCidrBlock": "0.0.0.0/0",
                    "GatewayId": "igw-gone",
                    "State": "blackhole",
                }
            ],
        }
    ]
    with pytest.raises(ConfigError, match="no 0.0.0.0/0 route"):
        AwsHostProvider().assert_public_ingress(ec2, _ingress_cfg())


def test_public_ingress_skipped_when_public_ip_explicitly_disabled():
    """Opting into a private topology (bastion / VPN / SSM) is legitimate — the
    guard only defends the default, public-IP workshop shape."""
    ec2 = _FakeEC2()
    ec2.route_tables = []
    AwsHostProvider().assert_public_ingress(
        ec2, _ingress_cfg(associate_public_ip=False)
    )


class _AwsClientError(Exception):
    """Shaped like botocore's ClientError (.response['Error']['Code'])."""

    def __init__(self, code: str):
        super().__init__(f"An error occurred ({code})")
        self.response = {"Error": {"Code": code, "Message": str(self)}}


class _LaggingEC2(_FakeEC2):
    """describe_instances does not see a just-launched instance for a few calls."""

    def __init__(self, misses: int, code: str = "InvalidInstanceID.NotFound"):
        super().__init__()
        self.misses, self.code, self.calls = misses, code, 0
        self.instances["i-new"] = {"InstanceId": "i-new", "State": {"Name": "running"},
                                   "PublicIpAddress": "192.0.2.10", "Tags": []}

    def describe_instances(self, Filters=None, InstanceIds=None):
        self.calls += 1
        if self.calls <= self.misses:
            raise _AwsClientError(self.code)
        return super().describe_instances(Filters=Filters, InstanceIds=InstanceIds)


def test_wait_running_tolerates_a_just_launched_instance_not_yet_visible():
    # EC2 is eventually consistent: DescribeInstances right after RunInstances
    # can say the id does not exist. Crashing there left a running, untracked host.
    fake = _LaggingEC2(misses=2)
    p = AwsHostProvider(ec2_client=fake, sleep=lambda s: None)
    inst = p._wait_running(fake, "i-new", timeout=60)
    assert inst["InstanceId"] == "i-new"
    assert fake.calls == 3


def test_wait_running_still_raises_other_aws_errors():
    fake = _LaggingEC2(misses=1, code="UnauthorizedOperation")
    p = AwsHostProvider(ec2_client=fake, sleep=lambda s: None)
    with pytest.raises(_AwsClientError):
        p._wait_running(fake, "i-new", timeout=60)
