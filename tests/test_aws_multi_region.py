"""Multi-region placement in the AWS provider: one deployment, hosts in more
than one region, one key whose pair lives in every region it touched."""
from __future__ import annotations

import pytest
from click.testing import CliRunner

from rodeo.config import ConfigError
from rodeo.providers.aws import LABEL_REGION, AwsHostProvider
from rodeo.providers.base import DeprovisionResult, ProvisionSpec
from rodeo.ssh_key import lab_ssh_dir, load_lab_ssh_key
from tests.test_aws_managed_sg import _FakeEC2WithSG, _provider
from tests.test_aws_managed_sg import managed_ssh  # noqa: F401 (fixture)

HOME, OTHER = "eu-central-1", "eu-west-2"


@pytest.fixture
def no_wait(monkeypatch):
    monkeypatch.setattr("rodeo.providers.aws.AwsHostProvider._wait_ssh", lambda *a, **k: None)


@pytest.fixture
def fakes():
    home, other = _FakeEC2WithSG(), _FakeEC2WithSG()
    other._n = 1000  # instance ids must not collide across regions
    return {HOME: home, OTHER: other}


def _aws(fakes):
    return AwsHostProvider(ec2_factory=lambda r: fakes[r], sleep=lambda s: None,
                           caller_ip_fn=lambda: "203.0.113.9")


def _spec(hosts, workshop="ws"):
    return ProvisionSpec(workshop=workshop, host_ids=list(hosts), ssh_user="root", wait_ssh=False)


def _placed(**extra):
    return _provider(ami="", placement=[
        {"region": HOME, "subnet_id": "subnet-1", "hosts": ["s1", "s2"]},
        {"region": OTHER, "subnet_id": "subnet-1", "hosts": ["s3"], **extra},
    ])


def _live(fake):
    return [i for i in fake.instances.values() if i["State"]["Name"] not in ("terminated", "shutting-down")]


def test_hosts_land_in_their_regions_with_one_key(managed_ssh, no_wait, fakes):  # noqa: F811
    hosts = _aws(fakes).provision(_spec(["s1", "s2", "s3"]), _placed())
    assert [h.id for h in hosts] == ["s1", "s2", "s3"]
    assert len(_live(fakes[HOME])) == 2 and len(_live(fakes[OTHER])) == 1
    key = load_lab_ssh_key("ws")
    assert key.regions == (HOME, OTHER)
    assert key.key_name in fakes[HOME].key_pairs and key.key_name in fakes[OTHER].key_pairs
    assert {h.id: h.labels[LABEL_REGION] for h in hosts} == {"s1": HOME, "s2": HOME, "s3": OTHER}


def test_single_region_labels_are_unchanged(managed_ssh, no_wait, fakes):  # noqa: F811
    host = _aws(fakes).provision(_spec(["s1"]), _provider())[0]
    assert LABEL_REGION not in host.labels


def test_rerun_reuses_hosts_in_every_region(managed_ssh, no_wait, fakes):  # noqa: F811
    p = _aws(fakes)
    p.provision(_spec(["s1", "s2", "s3"]), _placed())
    key = load_lab_ssh_key("ws")
    again = p.provision(_spec(["s1", "s2", "s3"]), _placed())
    assert all(h.labels["provision_action"] == "reuse" for h in again)
    assert load_lab_ssh_key("ws") == key


def test_a_lab_living_only_outside_home_keeps_its_key(managed_ssh, no_wait, fakes):  # noqa: F811
    p = _aws(fakes)
    cfg = _provider(ami="", placement=[{"region": OTHER, "subnet_id": "subnet-1", "hosts": ["s1"]}])
    p.provision(_spec(["s1"]), cfg)
    key = load_lab_ssh_key("ws")
    assert not _live(fakes[HOME])
    p.provision(_spec(["s1"]), cfg)  # home has no instance, OTHER does
    assert load_lab_ssh_key("ws").key_name == key.key_name


def test_destroy_clears_every_region_and_the_key(managed_ssh, no_wait, fakes):  # noqa: F811
    p = _aws(fakes)
    p.provision(_spec(["s1", "s2", "s3"]), _placed())
    key = load_lab_ssh_key("ws")
    results = p.deprovision(_spec(["s1", "s2", "s3"]), _provider())
    assert {r.id for r in results if r.detail in ("shutting-down", "terminated")} == {"s1", "s2", "s3"}
    assert not _live(fakes[HOME]) and not _live(fakes[OTHER])
    assert key.key_name not in fakes[HOME].key_pairs
    assert key.key_name not in fakes[OTHER].key_pairs
    assert not lab_ssh_dir("ws").exists()


def test_partial_teardown_keeps_the_key_while_another_region_lives(  # noqa: F811
        managed_ssh, no_wait, fakes):  # noqa: F811
    p = _aws(fakes)
    p.provision(_spec(["s1", "s2", "s3"]), _placed())
    results = p.deprovision(_spec(["s1", "s2"]), _provider())
    assert not any(r.id == "key-pair" for r in results)
    assert len(_live(fakes[OTHER])) == 1
    assert load_lab_ssh_key("ws") is not None


def test_a_reserved_slot_launches_into_its_reservation(managed_ssh, no_wait, fakes, monkeypatch):  # noqa: F811
    seen = []
    orig = fakes[OTHER].run_instances
    monkeypatch.setattr(fakes[OTHER], "run_instances", lambda **kw: (seen.append(kw), orig(**kw))[1])
    checked = []
    monkeypatch.setattr(AwsHostProvider, "assert_available",
                        lambda self, cfg, count=1: checked.append(cfg["region"]))
    _aws(fakes).provision(_spec(["s1", "s2", "s3"]), _placed(capacity_reservation_id="cr-1"))
    real = [kw for kw in seen if not kw.get("DryRun")]
    assert real[0]["CapacityReservationSpecification"] == {
        "CapacityReservationPreference": "capacity-reservations-only",
        "CapacityReservationTarget": {"CapacityReservationId": "cr-1"},
    }
    assert checked == [HOME]  # the reserved slot needs no capacity probe


def test_unplaced_hosts_go_home(managed_ssh, no_wait, fakes):  # noqa: F811
    cfg = _provider(ami="", placement=[{"region": OTHER, "subnet_id": "subnet-1", "hosts": ["s2"]}])
    hosts = _aws(fakes).provision(_spec(["s1", "s2"]), cfg)
    assert {h.id: h.labels[LABEL_REGION] for h in hosts} == {"s1": HOME, "s2": OTHER}


def test_a_host_placed_twice_is_refused(managed_ssh, no_wait, fakes):  # noqa: F811
    cfg = _provider(ami="", placement=[{"region": HOME, "subnet_id": "subnet-1", "hosts": ["s1"]},
                               {"region": OTHER, "subnet_id": "subnet-1", "hosts": ["s1"]}])
    with pytest.raises(ConfigError, match="placed twice"):
        _aws(fakes).provision(_spec(["s1"]), cfg)


def test_a_stopped_reserved_host_is_untargeted_before_start(fakes):
    calls = []
    fake = fakes[HOME]
    fake.modify_instance_capacity_reservation_attributes = lambda **kw: calls.append(kw)
    inst = {"InstanceId": "i-1", "State": {"Name": "stopped"},
            "CapacityReservationSpecification": {"CapacityReservationTarget": {"CapacityReservationId": "cr-1"}}}
    AwsHostProvider._clear_reservation_target(fake, inst)
    assert calls == [{"InstanceId": "i-1",
                      "CapacityReservationSpecification": {"CapacityReservationPreference": "none"}}]
    AwsHostProvider._clear_reservation_target(fake, {**inst, "State": {"Name": "running"}})
    assert len(calls) == 1


def test_clients_and_alarms_are_per_region():
    made = []
    p = AwsHostProvider(ec2_factory=lambda r: made.append(("ec2", r)) or object(),
                        cloudwatch_factory=lambda r: made.append(("cw", r)) or object())
    a, b = p._client({"region": HOME}), p._client({"region": OTHER})
    assert a is not b and p._client({"region": HOME}) is a
    assert p._cw({"region": HOME}) is not p._cw({"region": OTHER})
    assert made == [("ec2", HOME), ("ec2", OTHER), ("cw", HOME), ("cw", OTHER)]


def test_cloud_prune_all_regions_walks_every_enabled_region(monkeypatch):
    from rodeo.commands.cloud_cmd import cloud_cmd

    walked = []
    monkeypatch.setattr(AwsHostProvider, "enabled_regions", lambda self, cfg: [HOME, OTHER])
    monkeypatch.setattr(AwsHostProvider, "terminate_expired",
                        lambda self, cfg, dry_run=False: walked.append(cfg["region"]) or [])
    monkeypatch.setattr(AwsHostProvider, "prune_orphans", lambda self, cfg, grace_hours=2.0, dry_run=False: [
        DeprovisionResult(id="key-pair", ok=True, provider_id="k", detail="deleted")])
    res = CliRunner().invoke(cloud_cmd, ["prune", "--region", HOME, "--all-regions"])
    assert res.exit_code == 0, res.output
    assert walked == [HOME, OTHER]
    assert f"(in {OTHER})" in res.output


def test_cloud_ls_all_regions_merges_one_deployment(monkeypatch):
    from rodeo.commands.cloud_cmd import cloud_cmd

    def rows(self, cfg):
        return [{"deployment": "3f9a1c22", "legacy": False, "workshop": "ws", "owner": "me",
                 "key_name": "k", "hosts": [cfg["region"]], "instances": ["i"], "states": ["running"],
                 "launched": "", "expires": ""}]

    monkeypatch.setattr(AwsHostProvider, "enabled_regions", lambda self, cfg: [HOME, OTHER])
    monkeypatch.setattr(AwsHostProvider, "list_deployments", rows)
    monkeypatch.setattr(AwsHostProvider, "owner", lambda self, cfg: "me")
    res = CliRunner().invoke(cloud_cmd, ["ls", "--region", HOME, "--all-regions"], env={"COLUMNS": "200"})
    assert res.exit_code == 0, res.output
    assert res.output.count("3f9a1c22") == 1
    assert f"{HOME},{OTHER}" in res.output


class _CrEc2:
    def __init__(self, crs=()):
        self.crs, self.created, self.cancelled = list(crs), [], []

    def create_capacity_reservation(self, **kw):
        self.created.append(kw)
        return {"CapacityReservation": {"CapacityReservationId": "cr-new"}}

    def cancel_capacity_reservation(self, CapacityReservationId):
        self.cancelled.append(CapacityReservationId)

    def describe_capacity_reservations(self, Filters=None):
        return {"CapacityReservations": self.crs}


def test_a_reservation_is_targeted_tagged_and_ends_on_its_own():
    import datetime as dt

    fake = _CrEc2()
    rid = AwsHostProvider(ec2_client=fake).reserve_capacity(
        {"region": HOME}, az="eu-central-1a", instance_type="m8id.8xlarge", count=3,
        platform="SUSE Linux", workshop="ws")
    kw = fake.created[0]
    assert rid == "cr-new"
    assert kw["InstanceMatchCriteria"] == "targeted"  # never absorbs anyone else's launch
    assert kw["InstancePlatform"] == "SUSE Linux" and kw["InstanceCount"] == 3
    assert kw["EndDateType"] == "limited"
    left = kw["EndDate"] - dt.datetime.now(dt.timezone.utc)
    assert dt.timedelta(hours=1) < left <= dt.timedelta(hours=2)
    tags = {t["Key"]: t["Value"] for t in kw["TagSpecifications"][0]["Tags"]}
    assert tags["ManagedBy"] == "rodeo" and tags["rodeo-resource"] == "capacity-reservation"
    assert tags["rodeo-owner"] and "ws" in tags.values()


def test_prune_cancels_only_old_rodeo_reservations():
    import datetime as dt

    old = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=2)
    new = dt.datetime.now(dt.timezone.utc)
    rodeo = [{"Key": "ManagedBy", "Value": "rodeo"}, {"Key": "rodeo-resource", "Value": "capacity-reservation"}]
    fake = _CrEc2([
        {"CapacityReservationId": "cr-old", "CreateDate": old, "Tags": rodeo},
        {"CapacityReservationId": "cr-new", "CreateDate": new, "Tags": rodeo},
        {"CapacityReservationId": "cr-other", "CreateDate": old, "Tags": rodeo[:1]},
    ])
    p = AwsHostProvider(ec2_client=fake)
    assert p.stale_reservations({"region": HOME}) == ["cr-old"]
    assert p.cancel_reservations({"region": HOME}, ["cr-old"]) == []
    assert fake.cancelled == ["cr-old"]


def test_rerun_with_live_hosts_needs_no_subnet_for_them(managed_ssh, no_wait, fakes):  # noqa: F811
    p = _aws(fakes)
    p.provision(_spec(["s1", "s2", "s3"]), _placed())
    rerun = _provider(ami="", placement=[{"region": HOME, "hosts": ["s1", "s2"]}, {"region": OTHER, "hosts": ["s3"]}])
    again = p.provision(_spec(["s1", "s2", "s3"]), rerun)
    assert [h.labels["provision_action"] for h in again] == ["reuse"] * 3


def test_two_slots_in_one_region_make_one_security_group(managed_ssh, no_wait, fakes):  # noqa: F811
    cfg = _provider(ami="", placement=[{"region": OTHER, "subnet_id": "subnet-1", "hosts": ["s1"]},
                                       {"region": OTHER, "subnet_id": "subnet-1", "instance_type": "m8id.8xlarge",
                                        "hosts": ["s2"]}])
    _aws(fakes).provision(_spec(["s1", "s2"]), cfg)
    managed = [g for g in fakes[OTHER].security_groups.values() if g["GroupName"] != "default"]
    assert len(managed) == 1


def test_a_failed_slot_still_returns_the_hosts_that_came_up(managed_ssh, no_wait, fakes, monkeypatch):  # noqa: F811
    from rodeo.providers.aws import PartialProvision

    def boom(**kw):
        raise RuntimeError("InsufficientInstanceCapacity")

    monkeypatch.setattr(fakes[OTHER], "run_instances", boom)
    monkeypatch.setattr(AwsHostProvider, "assert_available", lambda self, cfg, count=1: None)
    with pytest.raises(PartialProvision) as err:
        _aws(fakes).provision(_spec(["s1", "s2", "s3"]), _placed())
    assert [h.id for h in err.value.hosts] == ["s1", "s2"]


@pytest.mark.parametrize("extra", [{"ami": "ami-1"}, {"security_group_ids": ["sg-1"]}, {"host_to_host": True}])
def test_placement_refuses_one_region_only_settings(managed_ssh, no_wait, fakes, extra):  # noqa: F811
    cfg = {**_placed(), **extra}
    with pytest.raises(ConfigError, match="placement cannot be used"):
        _aws(fakes).provision(_spec(["s1", "s2", "s3"]), cfg)


def test_regions_recorded_in_the_inventory_are_destroyed_even_if_the_key_forgot_them(  # noqa: F811
        managed_ssh, no_wait, fakes):  # noqa: F811
    p = _aws(fakes)
    p.provision(_spec(["s1", "s2", "s3"]), _placed())
    # `fleet operator push` replaced the key's region list with the home one only.
    (lab_ssh_dir("ws") / "regions").unlink()
    results = p.deprovision(_spec(["s1", "s2", "s3"]), _provider(known_regions=[OTHER]))
    assert {r.id for r in results if r.detail in ("shutting-down", "terminated")} == {"s1", "s2", "s3"}
    assert not _live(fakes[OTHER])


def test_cloud_destroy_checks_every_region_before_terminating(monkeypatch):
    from rodeo.commands.cloud_cmd import cloud_cmd

    owners = {HOME: {"me"}, OTHER: {"someone-else"}}
    destroyed = []
    monkeypatch.setattr(AwsHostProvider, "enabled_regions", lambda self, cfg: [HOME, OTHER])
    monkeypatch.setattr(AwsHostProvider, "owner", lambda self, cfg: "me")
    monkeypatch.setattr(AwsHostProvider, "deployment_owners", lambda self, cfg, dep: owners[cfg["region"]])
    monkeypatch.setattr(AwsHostProvider, "destroy_deployment",
                        lambda self, cfg, dep, allow_foreign=False: destroyed.append(cfg["region"]) or [])
    res = CliRunner().invoke(cloud_cmd, ["destroy", "3f9a1c22", "--region", HOME, "--all-regions", "-y"])
    assert res.exit_code != 0 and destroyed == []  # the foreign part in OTHER stops it all
    owners[OTHER] = {"me"}
    res = CliRunner().invoke(cloud_cmd, ["destroy", "3f9a1c22", "--region", HOME, "--all-regions", "-y"])
    assert res.exit_code == 0, res.output
    assert destroyed == [HOME, OTHER]
