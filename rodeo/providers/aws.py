"""AWS EC2 HostProvider for Fleet F4a."""
from __future__ import annotations

import calendar
import math
import os
import sys
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable

from ..config import ConfigError
from ..tracking import tags as tracking_tags
from ..fleet.inventory import PLAYER_PORT, STUDENT_SSH_PORT, FleetHost, FleetInventory
from ..fleet.ssh_exec import forget_host_key, run_remote
from ..ssh_key import (
    DEFAULT_EC2_KEY_NAME,
    LabKey,
    build_ec2_userdata,
    delete_ec2_key_pair,
    delete_lab_ssh_key,
    ensure_ec2_key_pair,
    list_lab_ssh_keys,
    load_lab_ssh_key,
    add_lab_key_region,
    new_lab_ssh_key,
    plant_rodeo_ssh_key,
    planted_key,
)
from ..ssh_key import _safe_lab as safe_lab
from .. import ledger
from ..registration import PROVIDER_FLAG as REGISTRATION_FLAG
from . import deadman
from .base import (
    OWNER_ENV,
    NON_LAB_ROLES,
    PROTECT_HINT,
    ROLE_OPERATOR,
    ROLE_PORTAL,
    TAG_DEPLOYMENT,
    TAG_HOST_ID,
    TAG_OWNER,
    TAG_PROTECT,
    TAG_ROLE,
    TAG_MANAGED_BY,
    TAG_MANAGED_BY_VALUE,
    TAG_WORKSHOP,
    DeprovisionResult,
    ProvisionedHost,
    ProvisionSpec,
    check_owner,
    is_protected,
    deployment_tags,
    ownership_tags,
    reject_reserved_labels,
)

LIVE_STATES = ["pending", "running", "stopping", "stopped"]
TAG_RESOURCE = "rodeo-resource"
# When rodeo made a security group (EC2 does not record it; key pairs have
# CreateTime). The orphan prune leaves anything younger than its grace alone.
TAG_CREATED_AT = "rodeo-created-at"
ORPHAN_GRACE_HOURS = 2.0
# Capacity reservations (multi-region placement): a run reserves, launches into
# them within minutes and cancels them. One left open (a crashed run) ends on
# its own after RESERVATION_HOURS; `cloud prune` cancels it after the grace.
RESERVATION_RESOURCE = "capacity-reservation"
RESERVATION_HOURS = 2
RESERVATION_GRACE_MINUTES = 45.0
# The VPC rodeo creates in a region with no default VPC (one per owner, reused).
VPC_RESOURCE = "vpc"
RODEO_VPC_CIDR = "10.231.0.0/16"
# How long past its dead-man expiry an instance may live before a prune ends it.
EXPIRED_GRACE_MINUTES = 30.0
LAB_SG_RESOURCE = "security-group"

# AWS-side backstop for the guest dead-man timer (a hung host, or a timer that
# never armed or was stopped): one CloudWatch alarm per instance that counts
# hours with EC2 metrics and terminates it about an hour after its expiry.
TTL_ALARM_PREFIX = "rodeo-ttl-"
TTL_ALARM_PERIOD = 3600
# CloudWatch evaluates at most 7 days of 1 h periods.
TTL_ALARM_MAX_PERIODS = 168
_TERMINATE_ACTION = "arn:aws:automate:{region}:ec2:terminate"


def ttl_alarm_periods(expires_at: str, now: float | None = None) -> int | None:
    """Hourly periods the TTL alarm waits for, or None when it cannot help.

    The first period is the partial hour the instance launched in, so N
    periods fire about N-1 hours after launch (live test, 2026-11-28). The
    hours left plus two puts the alarm about an hour after the guest timer, so
    the two never race. None for ``never``, an unreadable expiry, or a TTL past
    what CloudWatch can count (the prune still covers those).
    """
    try:
        when = calendar.timegm(time.strptime(expires_at, "%Y-%m-%dT%H:%M:%SZ"))
    except (TypeError, ValueError):
        return None
    hours = max(1, math.ceil((when - (time.time() if now is None else now)) / 3600))
    periods = hours + 2
    return periods if periods <= TTL_ALARM_MAX_PERIODS else None

_REQUIRED = ("region", "subnet_id")

# `rodeo up --target aws` without a provider block: the region comes from
# RODEO_AWS_REGION, else this default, and the subnet is the region's default
# VPC public subnet. Not the AWS CLI's configured region on purpose: an account
# guardrail can leave that region without internet egress (seen on eu-west-1).
DEFAULT_REGION = "eu-north-1"
REGION_ENV = "RODEO_AWS_REGION"


def default_region() -> str:
    """Region for a plan that names none."""
    return os.environ.get(REGION_ENV, "").strip() or DEFAULT_REGION

# Mirrors the kvm_host firewalld rules a workshop host actually needs open:
# SSH, the Harvester UI DNAT (harvester_ui_port default), the Rancher NodePort
# DNAT (rancher_nodeport default). See rodeo/data/ansible/roles/kvm_host/
# defaults/main.yml and tasks/firewall.yml. If those ansible defaults ever
# change, this tuple should move with them.
MANAGED_SG_PORTS = (22, 8443, 30002)
# Source added to lab UI ports by `rodeo fleet open-access` (never port 22).
STUDENT_ACCESS_CIDR = "0.0.0.0/0"
# Claim portal VM (F5.2): its own SG. 80 is only for the ACME HTTP-01 challenge
# (Caddy redirects everything else to 443); 22 stays operator-only.
PORTAL_PUBLIC_PORTS = (80, 443)
PORTAL_SG_RESOURCE = "portal-security-group"
DEFAULT_PORTAL_INSTANCE_TYPE = "t3.small"
OPERATOR_SG_RESOURCE = "operator-security-group"
DEFAULT_OPERATOR_INSTANCE_TYPE = "t3.small"

# Recommended default for performance-first Harvester labs (local NVMe).
DEFAULT_INSTANCE_TYPE = "i7i.8xlarge"

# SLES 16 pay-as-you-go, published by SUSE through Amazon (owner 013907871322,
# UsageOperation RunInstances:000g). Pin with provider.ami when you need a fixed
# image; otherwise the newest match wins.
#
# Why not openSUSE Leap, and why not BYOS — both were tried and both fail:
#
#   * Leap 16 is a Marketplace product whose listing does not permit 7th-gen
#     Intel instance types. Nested virtualisation via CpuOptions needs exactly
#     those (i7i / m7i), so Leap + i7i.8xlarge — the two former defaults — is
#     rejected with UnsupportedOperation, in every account and region. Leap's
#     only nested-virt-capable option is *.metal, at 60-80% more per hour for
#     less local NVMe.
#   * The SLES BYOS images allow i7i, but carry no subscription, so zypper has
#     no repos until the host is registered. BYOS is used only when the plan has
#     a `registration:` block (BYOS_AMI_NAME_FILTER below), never as the default.
#
# PAYG resolves both: repos work with no registration, i7i is allowed, and the
# licence surcharge is ~$0.125/hr on i7i.8xlarge (~$1 per 8-hour workshop).
#
# The v???????? date anchor is deliberate: a looser "v*" also matches the -ecs-
# and -sapcal- variants, which are different images.
DEFAULT_AMI_NAME_FILTER = "suse-sles-16-0-v????????-hvm-ssd-x86_64"
DEFAULT_AMI_OWNERS = ("013907871322",)

# SLES 16 BYOS (#417): picked only when the plan has a `registration:` block, which
# is what makes BYOS work (rodeo up registers the host before install-deps). Owner is
# SUSE's Marketplace account; names carry a -prod-<id> suffix, hence the trailing *.
# The date anchor keeps out the chost, hardened, sap and ecs variants. Checked in
# eu-north-1 on 2026-12-15: suse-sles-16-0-byos-v20261030-hvm-ssd-x86_64-prod-jmoiuomj7bnek.
BYOS_AMI_NAME_FILTER = "suse-sles-16-0-byos-v????????-hvm-ssd-x86_64*"
BYOS_AMI_OWNERS = ("679593333241",)


def default_ami_filter(config: dict[str, Any], *, registration: bool) -> tuple[str, list[str]]:
    """(name filter, owners) for the AMI lookup. An explicit ami_name_filter or
    ami_owners always wins; otherwise PAYG, or BYOS when the lab registers its host."""
    filt = str(config.get("ami_name_filter") or "").strip()
    owners = config.get("ami_owners")
    default_filt, default_owners = (
        (BYOS_AMI_NAME_FILTER, BYOS_AMI_OWNERS) if registration
        else (DEFAULT_AMI_NAME_FILTER, DEFAULT_AMI_OWNERS)
    )
    if not filt:
        filt = default_filt
        if owners is None:
            owners = default_owners
    if owners is None:
        owners = DEFAULT_AMI_OWNERS
    return filt, list(owners)

# Instance type prefixes that cannot host full Harvester / Edge nested labs.
_TOO_SMALL_PREFIXES = (
    "t2.",
    "t3.",
    "t3a.",
    "t4g.",
    "m5.large",
    "m5.xlarge",
    "m6i.large",
    "m6i.xlarge",
    "m7i.large",
    "m7i.xlarge",
    "c5.large",
    "c5.xlarge",
    "c6i.large",
    "c6i.xlarge",
    "c7i.large",
    "c7i.xlarge",
)


def _aws_error_parts(exc: BaseException) -> tuple[str, str]:
    """Extract (Code, Message) from a boto ClientError or generic Exception."""
    resp = getattr(exc, "response", None)
    if isinstance(resp, dict):
        err = resp.get("Error") or {}
        if isinstance(err, dict):
            return str(err.get("Code") or ""), str(err.get("Message") or exc)
    return "", str(exc)


class PartialProvision(ConfigError):
    """Some placement slots failed; ``hosts`` are the ones that came up."""

    def __init__(self, message: str, hosts: list[ProvisionedHost]) -> None:
        super().__init__(message)
        self.hosts = hosts


def _sg_call(fn: Callable[..., Any], **kwargs: Any) -> None:
    """An SG rule change that another rodeo run (or slot) may already have made."""
    try:
        fn(**kwargs)
    except Exception as exc:  # noqa: BLE001
        code, _ = _aws_error_parts(exc)
        if code not in ("InvalidPermission.Duplicate", "InvalidPermission.NotFound"):
            raise


# Host labels multi-region placement writes into workshop.yaml (rodeo-* so a
# provider.labels entry can never fake one: reject_reserved_labels).
LABEL_REGION = "rodeo-region"
LABEL_AZ = "rodeo-az"
LABEL_SUBNET = "rodeo-subnet"
LABEL_TYPE = "rodeo-instance-type"

_CLIENT_LOCK = threading.Lock()  # boto3 client creation is not thread-safe
_KNOWN_HOSTS_LOCK = threading.Lock()


def _tag(inst: dict[str, Any], key: str) -> str | None:
    for t in inst.get("Tags") or []:
        if t.get("Key") == key:
            return str(t.get("Value"))
    return None


def _tags(resource: dict[str, Any]) -> dict[str, str]:
    return {str(t.get("Key")): str(t.get("Value")) for t in resource.get("Tags") or []}


def _tag_list(tags: dict[str, str]) -> list[dict[str, str]]:
    return [{"Key": k, "Value": v} for k, v in tags.items()]


def _rodeo_version() -> str:
    from .. import __version__

    return str(__version__)


def _sts_caller_arn(region: str) -> str:
    """The caller ARN from ``sts get-caller-identity`` (the ``Arn`` field).

    The whole ARN, not the session name: a shared role whose session name is
    ``aws-cli`` would otherwise give every caller the same owner."""
    _require_boto3()
    import boto3

    try:
        return str(boto3.client("sts", region_name=region or None).get_caller_identity()["Arn"])
    except Exception as exc:  # noqa: BLE001 — botocore errors vary
        raise ConfigError(
            f"could not read the AWS caller identity (sts get-caller-identity): {exc}. "
            f"Log in to AWS, or set {OWNER_ENV} in CI."
        ) from exc


def caller_owner(region: str = "", sts_fn: Callable[[str], str] = _sts_caller_arn) -> str:
    """``rodeo-owner`` for this caller: ``RODEO_OWNER`` when set (STS is not
    called), else the caller ARN."""
    env = os.environ.get(OWNER_ENV, "").strip()
    if env:
        return check_owner(env)
    return check_owner(sts_fn(region))


def is_mine(inst: dict[str, Any], *, workshop: str, key: LabKey | None, owner: str) -> bool:
    """Whether ``inst`` belongs to this caller's deployment of ``workshop``.

    Tagged instances (issue #175) match on deployment id + owner. Instances from
    before that match only when this machine holds the lab key they were
    launched with. Without a local key nothing matches by tag: the lab name is
    shared across people and proves nothing."""
    tags = _tags(inst)
    if tags.get(TAG_MANAGED_BY) != TAG_MANAGED_BY_VALUE or key is None:
        return False
    dep = tags.get(TAG_DEPLOYMENT)
    if dep:
        return bool(key.deployment) and dep == key.deployment and tags.get(TAG_OWNER) == owner
    return tags.get(TAG_WORKSHOP) == workshop and inst.get("KeyName") == key.key_name


def _require_boto3():
    try:
        import boto3  # noqa: F401
        import botocore  # noqa: F401
    except ImportError as exc:
        import sys

        # rodeo-cli is not on PyPI: install the extra into the environment rodeo
        # itself runs from (works for install.sh, a dev venv or pipx alike).
        raise ConfigError(
            "AWS provider requires boto3 (the [aws] extra). Install it with: "
            f"{sys.executable} -m pip install 'boto3[crt]>=1.34'"
        ) from exc


def _detect_caller_ip() -> str:
    """This machine's public IP, to scope the auto-managed security group to
    "operator only" — the same convention already used by hand-created
    rodeo-workshop SGs. Uses AWS's own checkip endpoint so auto-management
    adds no new third-party trust beyond AWS itself, which the provider
    already requires."""
    import urllib.error
    import urllib.request

    try:
        with urllib.request.urlopen("https://checkip.amazonaws.com", timeout=5) as resp:
            ip = resp.read().decode().strip()
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise ConfigError(
            "could not auto-detect this machine's public IP to scope the "
            "auto-managed security group (needed because "
            "provider.security_group_ids is unset). Set "
            "provider.security_group_ids explicitly to skip auto-detection. "
            f"Underlying error: {exc}"
        ) from exc
    if not ip or ("." not in ip and ":" not in ip):
        raise ConfigError(
            f"unexpected response from IP-detection service: {ip!r} — set "
            "provider.security_group_ids explicitly to skip auto-detection"
        )
    return ip


ALSO_ALLOW_ENV = "RODEO_ALSO_ALLOW_IP"


def _also_allowed() -> set[str]:
    """One more operator address for the managed SG's operator ports.

    ``rodeo fleet operator run`` sets it to the laptop's public IP, so a run
    from the operator host (the caller there) keeps the laptop's SSH to the
    labs. A public IPv4 address only; anything else is ignored."""
    import ipaddress

    raw = os.environ.get(ALSO_ALLOW_ENV, "").strip()
    try:
        ip = ipaddress.IPv4Address(raw)
    except ValueError:
        return set()
    return {f"{ip}/32"} if ip.is_global else set()


class AwsHostProvider:
    """Provision/reuse/terminate EC2 instances tagged for a workshop."""

    name = "aws"

    # The student UI (rodeo player): 443 in, lab names and the event certificate.
    supports_player = True

    def __init__(
        self,
        *,
        ec2_client: Any | None = None,
        cloudwatch_client: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
        caller_ip_fn: Callable[[], str] = _detect_caller_ip,
        sts_fn: Callable[[str], str] = _sts_caller_arn,
        ec2_factory: Callable[[str], Any] | None = None,
        cloudwatch_factory: Callable[[str], Any] | None = None,
    ) -> None:
        self._ec2 = ec2_client
        self._cloudwatch = cloudwatch_client
        # Per-region clients (multi-region placement). The factories are for
        # tests; real runs build boto3 clients and cache them by region.
        self._ec2_factory = ec2_factory
        self._cw_factory = cloudwatch_factory
        self._ec2_by_region: dict[str, Any] = {}
        self._cw_by_region: dict[str, Any] = {}
        self._sleep = sleep
        self._caller_ip_fn = caller_ip_fn
        self._sts_fn = sts_fn
        self._owner_cache: str | None = None

    def owner(self, config: dict[str, Any]) -> str:
        """This caller's ``rodeo-owner`` value (cached per provider)."""
        if self._owner_cache is None:
            self._owner_cache = caller_owner(str(config.get("region") or ""), self._sts_fn)
        return self._owner_cache

    def identity_tags(self, config: dict[str, Any], key: LabKey) -> dict[str, str]:
        if not key.deployment:
            raise ConfigError(
                f"lab key {key.key_name!r} has no deployment id; remove "
                f"{key.private.parent} and deploy again"
            )
        tags = deployment_tags(self.owner(config), key.deployment, _rodeo_version())
        if config.get("tracking"):
            tags.update(tracking_tags(config["tracking"]))
        return tags

    def _client(self, config: dict[str, Any]) -> Any:
        if self._ec2 is not None:
            return self._ec2
        region = str(config["region"])
        with _CLIENT_LOCK:
            return self._ec2_client_locked(region)

    def _ec2_client_locked(self, region: str) -> Any:
        if region not in self._ec2_by_region:
            if self._ec2_factory is not None:
                self._ec2_by_region[region] = self._ec2_factory(region)
            else:
                _require_boto3()
                import boto3

                self._ec2_by_region[region] = boto3.client("ec2", region_name=region)
        return self._ec2_by_region[region]

    def _client_in(self, config: dict[str, Any], region: str) -> Any:
        return self._client({**config, "region": region})

    @staticmethod
    def lab_regions(config: dict[str, Any], key: LabKey | None = None) -> tuple[str, ...]:
        """Every region a lab may have hosts in: home, the regions workshop.yaml
        records for its hosts (``known_regions``, set by the fleet layer) and
        the ones the lab key was imported into. The inventory travels with
        `fleet operator push/pull`; the key's own list may not."""
        regions = [str(config.get("region") or ""), *(config.get("known_regions") or []),
                   *(key.regions if key is not None else ())]
        return tuple(dict.fromkeys(r for r in regions if r))

    def _cw(self, config: dict[str, Any]) -> Any | None:
        """CloudWatch client for the TTL alarms. None when only an EC2 client
        was injected (tests): the alarms are a backstop, never required."""
        if self._cloudwatch is not None:
            return self._cloudwatch
        region = str(config["region"])
        with _CLIENT_LOCK:
            if self._cw_factory is not None:
                if region not in self._cw_by_region:
                    self._cw_by_region[region] = self._cw_factory(region)
                return self._cw_by_region[region]
            if self._ec2 is not None or self._ec2_factory is not None:
                return None
            if region not in self._cw_by_region:
                _require_boto3()
                import boto3

                self._cw_by_region[region] = boto3.client("cloudwatch", region_name=region)
            return self._cw_by_region[region]

    def _ami_facts(self, config: dict[str, Any], region: str, ami: str) -> dict[str, Any]:
        """{"platform", "root"} of an AMI, asked once per region+AMI. A failed lookup
        gives "" and None: the ledger records what it has."""
        memo = self.__dict__.setdefault("_ami_facts_memo", {})
        key = (region, ami)
        if key not in memo:
            facts: dict[str, Any] = {"platform": "", "root": None}
            try:
                facts["platform"] = self.image_platform(config, ami)
            except Exception:  # noqa: BLE001
                pass
            try:
                facts["root"] = self.image_root_volume(config, ami)
            except Exception:  # noqa: BLE001
                pass
            memo[key] = facts
        return memo[key]

    def _ledger(self, event: str, region: str, inst: dict[str, Any], tags: dict[str, str],
                itype: str = "", ami: str = "", config: dict[str, Any] | None = None,
                extra: dict[str, Any] | None = None) -> None:
        """Append one line to the local cost ledger; never raises. RunInstances does not
        answer PlatformDetails, so a launch row takes it from its AMI (once per region+AMI)."""
        try:
            platform = str(inst.get("PlatformDetails") or "")
            if not platform and ami and config is not None:
                platform = self._ami_facts(config, region, ami)["platform"]
            ledger.record({
                "event": event, "provider": "aws", "region": region,
                "instance": str(inst["InstanceId"]),
                "type": itype or str(inst.get("InstanceType") or ""),
                "platform": platform,
                "workshop": tags.get(TAG_WORKSHOP, ""), "deployment": tags.get(TAG_DEPLOYMENT, ""),
                "owner": tags.get(TAG_OWNER, ""),
                "kind": tags.get("rodeo-kind", ""), "event_name": tags.get("rodeo-event", ""),
                "cost_center": tags.get("rodeo-cost-center", ""),
                "expires_at": tags.get(deadman.TAG_EXPIRES_AT, ""),
                **(extra or {}),
            })
        except Exception:  # noqa: BLE001 - the ledger never fails a deploy or a destroy
            pass

    def _ledger_launch(self, config: dict[str, Any], inst: dict[str, Any],
                       run_kwargs: dict[str, Any]) -> None:
        tags = {t["Key"]: t["Value"] for t in run_kwargs["TagSpecifications"][0]["Tags"]}
        region, ami = str(config["region"]), str(run_kwargs.get("ImageId") or "")
        # What the disks and the address cost (#423): the size rodeo asked for, else the AMI's root.
        volumes: list[dict[str, Any]] | None = [
            {"type": str(b["Ebs"].get("VolumeType") or "gp2"), "gib": int(b["Ebs"]["VolumeSize"])}
            for b in run_kwargs.get("BlockDeviceMappings") or [] if (b.get("Ebs") or {}).get("VolumeSize")]
        if not volumes:
            root = self._ami_facts(config, region, ami)["root"] if ami else None
            volumes = [root] if root else None
        nics = run_kwargs.get("NetworkInterfaces") or [{}]
        extra = {"volumes": volumes, "public_ipv4": bool(nics[0].get("AssociatePublicIpAddress"))}
        self._ledger("launch", region, inst, tags, str(run_kwargs["InstanceType"]),
                     ami=ami, config=config, extra=extra)

    def _ledger_terminate(self, config: dict[str, Any], insts: list[dict[str, Any]]) -> None:
        for inst in insts:
            self._ledger("terminate", str(config["region"]), inst, _tags(inst))

    def _arm_ttl_alarm(self, config: dict[str, Any], inst: dict[str, Any],
                       run_kwargs: dict[str, Any]) -> None:
        """Terminate ``inst`` from AWS if it outlives its expiry by an hour.

        Best effort: a failure (no CloudWatch permission, no way to create the
        CloudWatch service-linked role) only warns; the guest timer and
        ``rodeo cloud prune`` still stand.
        """
        tags = {t["Key"]: t["Value"] for t in run_kwargs["TagSpecifications"][0]["Tags"]}
        periods = ttl_alarm_periods(tags.get(deadman.TAG_EXPIRES_AT, ""))
        cw = self._cw(config) if periods else None
        if cw is None:
            return
        iid = str(inst["InstanceId"])
        try:
            cw.put_metric_alarm(
                AlarmName=f"{TTL_ALARM_PREFIX}{iid}",
                AlarmDescription=(
                    f"rodeo dead-man backstop: terminates {iid} about an hour after "
                    f"its expiry {tags[deadman.TAG_EXPIRES_AT]}"
                ),
                Namespace="AWS/EC2", MetricName="CPUUtilization",
                Dimensions=[{"Name": "InstanceId", "Value": iid}],
                # SampleCount >= 1 in an hour means "the instance ran that hour".
                Statistic="SampleCount", Period=TTL_ALARM_PERIOD,
                EvaluationPeriods=periods, DatapointsToAlarm=periods,
                Threshold=1, ComparisonOperator="GreaterThanOrEqualToThreshold",
                # A stopped hour breaks the run: only running time counts.
                TreatMissingData="notBreaching",
                AlarmActions=[_TERMINATE_ACTION.format(region=config["region"])],
                Tags=[{"Key": k, "Value": tags[k]}
                      for k in (TAG_MANAGED_BY, TAG_OWNER, TAG_WORKSHOP, TAG_DEPLOYMENT)
                      if tags.get(k)],
            )
        except Exception as exc:  # noqa: BLE001 - a backstop never fails a provision
            code, msg = _aws_error_parts(exc)
            print(f"warning: no AWS-side TTL alarm for {iid} ({code or msg or exc}); "
                  "the guest dead-man timer and `rodeo cloud prune` still apply",
                  file=sys.stderr)

    def _drop_ttl_alarms(self, config: dict[str, Any], instance_ids: list[str]) -> None:
        """Delete the TTL alarms of instances rodeo just terminated."""
        cw = self._cw(config)
        if cw is None or not instance_ids:
            return
        names = [f"{TTL_ALARM_PREFIX}{i}" for i in instance_ids]
        try:
            for start in range(0, len(names), 100):
                cw.delete_alarms(AlarmNames=names[start:start + 100])
        except Exception:  # noqa: BLE001 - a later prune deletes what is left
            pass

    def stale_ttl_alarms(self, config: dict[str, Any]) -> list[str]:
        """Your TTL alarms whose instance is gone (terminated by its dead-man
        switch, the alarm itself, or by hand). Each one bills while it exists."""
        cw = self._cw(config)
        if cw is None:
            return []
        alarms: dict[str, tuple[str, str]] = {}  # instance id -> (name, arn)
        for page in cw.get_paginator("describe_alarms").paginate(
            AlarmNamePrefix=TTL_ALARM_PREFIX, AlarmTypes=["MetricAlarm"],
        ):
            for a in page.get("MetricAlarms") or []:
                name = str(a["AlarmName"])
                alarms[name[len(TTL_ALARM_PREFIX):]] = (name, str(a.get("AlarmArn") or ""))
        if not alarms:
            return []
        live: set[str] = set()
        ec2 = self._client(config)
        ids = sorted(alarms)
        for start in range(0, len(ids), 200):
            resp = ec2.describe_instances(Filters=[
                {"Name": "instance-id", "Values": ids[start:start + 200]},
                {"Name": "instance-state-name", "Values": LIVE_STATES},
            ])
            live |= {str(i["InstanceId"]) for r in resp.get("Reservations") or []
                     for i in r.get("Instances") or []}
        owner = self.owner(config)
        stale: list[str] = []
        for iid in ids:
            if iid in live:
                continue
            name, arn = alarms[iid]
            try:
                tags = {t["Key"]: t["Value"] for t in cw.list_tags_for_resource(
                    ResourceARN=arn).get("Tags") or []}
            except Exception:  # noqa: BLE001
                continue
            if tags.get(TAG_MANAGED_BY) == TAG_MANAGED_BY_VALUE and tags.get(TAG_OWNER) == owner:
                stale.append(name)
        return stale

    def default_subnet(self, config: dict[str, Any], *, instance_type: str = "") -> str:
        """The default VPC's public subnet for ``config['region']``.

        Picks a default-for-AZ subnet that auto-assigns public IPs, in an AZ
        that offers ``instance_type`` when one is given, first by AZ name so
        re-runs pick the same one. Fails with the fields to set when the region
        has no default VPC or no such subnet.
        """
        region = str(config["region"])
        ec2 = self._client(config)
        vpcs = ec2.describe_vpcs(Filters=[{"Name": "is-default", "Values": ["true"]}]).get("Vpcs") or []
        if not vpcs:
            raise ConfigError(
                f"no default VPC in {region}: set provider.subnet_id (and provider.region) "
                "in rodeo-plan.yaml, or export RODEO_AWS_REGION to a region that has one"
            )
        subnets = ec2.describe_subnets(
            Filters=[
                {"Name": "vpc-id", "Values": [str(vpcs[0]["VpcId"])]},
                {"Name": "default-for-az", "Values": ["true"]},
            ]
        ).get("Subnets") or []
        public = [s for s in subnets if s.get("MapPublicIpOnLaunch")]
        if instance_type and public:
            offered = ec2.describe_instance_type_offerings(
                LocationType="availability-zone",
                Filters=[{"Name": "instance-type", "Values": [instance_type]}],
            ).get("InstanceTypeOfferings") or []
            zones = {str(o.get("Location")) for o in offered}
            public = [s for s in public if s.get("AvailabilityZone") in zones]
        if not public:
            what = f" in an AZ that offers {instance_type}" if instance_type else ""
            raise ConfigError(
                f"no public default subnet{what} in {region}: set provider.subnet_id "
                "in rodeo-plan.yaml"
            )
        public.sort(key=lambda s: (str(s.get("AvailabilityZone", "")), str(s["SubnetId"])))
        return str(public[0]["SubnetId"])

    def validate(self, config: dict[str, Any]) -> None:
        if str(config.get("type") or "").lower() != "aws":
            raise ConfigError("AwsHostProvider requires provider.type: aws")
        deadman.ttl_hours(config)  # fail before anything is created
        for key in _REQUIRED:
            if key not in config or config[key] in (None, "", []):
                raise ConfigError(f"provider.{key} is required for AWS")
        itype = str(config.get("instance_type") or "").strip()
        tier = str(config.get("instance_tier") or "").strip()
        if not itype and not tier:
            raise ConfigError(
                "provider.instance_type or provider.instance_tier is required for AWS "
                "(tiers: budget | recommended | performance)"
            )
        if tier:
            from .instance_catalog import normalize_tier

            normalize_tier(tier)
        ami = str(config.get("ami") or "").strip()
        filt = str(config.get("ami_name_filter") or "").strip()
        if not ami and not filt:
            # OK — provision will use DEFAULT_AMI_NAME_FILTER (Leap 16).
            pass
        sgs = config.get("security_group_ids")
        if sgs is not None and (
            not isinstance(sgs, list) or not sgs or not all(isinstance(x, str) for x in sgs)
        ):
            raise ConfigError(
                "provider.security_group_ids, when set, must be a non-empty list of strings "
                "(omit it entirely to let rodeo create and manage one automatically)"
            )
        owners = config.get("ami_owners")
        if owners is not None and (
            not isinstance(owners, list) or not all(isinstance(x, str) for x in owners)
        ):
            raise ConfigError("provider.ami_owners must be a list of strings")
        if int(config.get("volume_size_gib") or 0) < 0:
            raise ConfigError("provider.volume_size_gib must be >= 0")
        if itype:
            self._reject_too_small(itype)
            # Nested virt is required on virtual (non-metal) types for KVM guests.
            if "metal" not in itype.lower() and config.get("nested_virtualization") is False:
                raise ConfigError(
                    "provider.nested_virtualization: false is only valid on metal "
                    "instance types — virtual Nitro types need NestedVirtualization=enabled"
                )

    def _validate_for_operator(self, config: dict[str, Any]) -> None:
        """The operator host has its own type: the lab's size rules do not apply."""
        rest = {k: v for k, v in config.items() if k not in ("instance_type", "instance_tier")}
        self.validate({**rest, "instance_tier": "recommended"})  # any valid lab size

    @staticmethod
    def _reject_too_small(itype: str) -> None:
        key = itype.lower()
        if any(key.startswith(p) or key == p.rstrip(".") for p in _TOO_SMALL_PREFIXES):
            raise ConfigError(
                f"provider.instance_type {itype!r} is too small "
                "for nested Harvester/Edge labs — prefer i7i.8xlarge (local NVMe) "
                "or metal (e.g. m7i.metal-24xl) / large Nitro (≥128 GiB RAM) "
                "with nested_virtualization: true"
            )

    def apply_instance_selection(
        self,
        config: dict[str, Any],
        *,
        profile: str,
    ) -> dict[str, Any]:
        """Fill ``instance_type`` from tier/catalog; return updated config copy."""
        from .instance_catalog import resolve_instance_type

        out = dict(config)
        itype, tier = resolve_instance_type(
            profile=profile,
            instance_type=str(out.get("instance_type") or "") or None,
            instance_tier=str(out.get("instance_tier") or "") or None,
        )
        self._reject_too_small(itype)
        out["instance_type"] = itype
        if tier is not None:
            out["instance_tier"] = tier
        return out

    def assert_public_ingress(self, ec2: Any, config: dict[str, Any]) -> None:
        """Fail closed when the subnet cannot give the host a *reachable* public IP.

        A workshop host is only useful if students can SSH to it, and rodeo hands
        out public-IP endpoints via ``AssociatePublicIpAddress``. AWS will happily
        assign a public IP in a subnet whose route table has no internet gateway:
        the address is allocated and routes nowhere, so provision "succeeds" and
        the deploy then hangs waiting for SSH. The host also has no egress, so
        ``install-deps`` cannot reach the distro repos even from the console.

        RunInstances DryRun does not catch this — it validates the request, not
        reachability — so this is a separate probe of the subnet's effective
        route table.

        Skipped when ``provider.associate_public_ip`` is explicitly false: the
        operator has opted into a private topology (bastion / VPN / SSM) and is
        not relying on public reachability.
        """
        if not bool(config.get("associate_public_ip", True)):
            return
        subnet_id = str(config["subnet_id"])
        region = str(config["region"])

        # The subnet's explicitly associated route table, else the VPC's main one.
        tables = (
            ec2.describe_route_tables(
                Filters=[{"Name": "association.subnet-id", "Values": [subnet_id]}]
            ).get("RouteTables")
            or []
        )
        vpc_id = ""
        if not tables:
            subnets = ec2.describe_subnets(SubnetIds=[subnet_id]).get("Subnets") or []
            if not subnets:
                raise ConfigError(f"provider.subnet_id {subnet_id} not found in {region}")
            vpc_id = str(subnets[0].get("VpcId") or "")
            tables = (
                ec2.describe_route_tables(
                    Filters=[
                        {"Name": "vpc-id", "Values": [vpc_id]},
                        {"Name": "association.main", "Values": ["true"]},
                    ]
                ).get("RouteTables")
                or []
            )

        via_nat = False
        for table in tables:
            for route in table.get("Routes") or []:
                if route.get("DestinationCidrBlock") != "0.0.0.0/0":
                    continue
                if str(route.get("State") or "active") != "active":
                    continue
                if str(route.get("GatewayId") or "").startswith("igw-"):
                    return
                if route.get("NatGatewayId") or str(
                    route.get("GatewayId") or ""
                ).startswith("nat-"):
                    via_nat = True

        where = f"subnet {subnet_id}" + (f" (vpc {vpc_id})" if vpc_id else "")
        if via_nat:
            raise ConfigError(
                f"{where} in {region} routes 0.0.0.0/0 through a NAT gateway, which "
                "is egress-only — the host can reach the internet but students "
                "cannot SSH in to a public IP. Use a subnet whose route table has "
                "an internet gateway route, or set provider.associate_public_ip: "
                "false if you front the lab with a bastion."
            )
        raise ConfigError(
            f"{where} in {region} has no 0.0.0.0/0 route to an internet gateway, so "
            "a public IP assigned there is unreachable: students could not SSH in "
            "and the host would have no egress for install-deps. Pick a subnet in a "
            "VPC with an internet gateway attached (check: an igw- route in the "
            "subnet's route table), or set provider.associate_public_ip: false if "
            "the lab is reached over a bastion / VPN instead."
        )

    @staticmethod
    def _vpc_id_for_subnet(ec2: Any, subnet_id: str) -> str:
        subnets = ec2.describe_subnets(SubnetIds=[subnet_id]).get("Subnets") or []
        if not subnets:
            raise ConfigError(f"provider.subnet_id {subnet_id} not found")
        return str(subnets[0].get("VpcId") or "")

    @staticmethod
    def _default_sg_for_vpc(ec2: Any, vpc_id: str) -> str:
        """The VPC's built-in 'default' SG — used only to give a capacity
        DryRun something real to reference when no workshop-scoped managed SG
        exists yet. Never created, tagged, or cleaned up by rodeo."""
        resp = ec2.describe_security_groups(
            Filters=[
                {"Name": "vpc-id", "Values": [vpc_id]},
                {"Name": "group-name", "Values": ["default"]},
            ]
        )
        groups = resp.get("SecurityGroups") or []
        if not groups:
            raise ConfigError(
                f"no default security group found in vpc {vpc_id} to probe "
                "capacity with — set provider.security_group_ids explicitly"
            )
        return str(groups[0]["GroupId"])

    @staticmethod
    def _find_managed_sg(
        ec2: Any, *, vpc_id: str | None, identity: dict[str, str], resource: str = LAB_SG_RESOURCE,
    ) -> str | None:
        """This deployment's rodeo-managed SG (lab or portal), by deployment +
        owner tags. Never by name: two people may run labs with the same name.
        ``vpc_id`` None searches the whole region (a placement region whose
        subnet the config does not carry)."""
        vpc_filter = [{"Name": "vpc-id", "Values": [vpc_id]}] if vpc_id else []
        resp = ec2.describe_security_groups(
            Filters=[
                *vpc_filter,
                {"Name": f"tag:{TAG_MANAGED_BY}", "Values": [TAG_MANAGED_BY_VALUE]},
                {"Name": f"tag:{TAG_DEPLOYMENT}", "Values": [identity[TAG_DEPLOYMENT]]},
                {"Name": f"tag:{TAG_OWNER}", "Values": [identity[TAG_OWNER]]},
                {"Name": f"tag:{TAG_RESOURCE}", "Values": [resource]},
            ]
        )
        groups = resp.get("SecurityGroups") or []
        return str(groups[0]["GroupId"]) if groups else None

    @staticmethod
    def _create_sg(
        ec2: Any, *, vpc_id: str, name: str, description: str, tags: dict[str, str],
    ) -> str:
        """Create a tagged SG. On a duplicate name, reuse the existing group only
        when it carries this deployment and owner; never reuse by name alone."""
        tags = {**tags, TAG_CREATED_AT: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        try:
            resp = ec2.create_security_group(
                GroupName=name,
                # EC2's GroupDescription rejects non-ASCII (rejected an em
                # dash live on 2026-09-11), so keep this string plain ASCII.
                Description=description,
                VpcId=vpc_id,
                TagSpecifications=[{"ResourceType": "security-group", "Tags": _tag_list(tags)}],
            )
            return str(resp["GroupId"])
        except Exception as exc:  # noqa: BLE001
            code, message = _aws_error_parts(exc)
            if code != "InvalidGroup.Duplicate":
                raise ConfigError(
                    f"could not create security group {name!r} in vpc {vpc_id}: {message}"
                ) from exc
            resp = ec2.describe_security_groups(
                Filters=[
                    {"Name": "vpc-id", "Values": [vpc_id]},
                    {"Name": "group-name", "Values": [name]},
                ]
            )
            groups = resp.get("SecurityGroups") or []
            if not groups:
                raise ConfigError(
                    f"security group {name!r} reported as duplicate but not found "
                    f"in vpc {vpc_id}: transient AWS inconsistency, retry"
                ) from exc
            found = _tags(groups[0])
            if (found.get(TAG_DEPLOYMENT) != tags.get(TAG_DEPLOYMENT)
                    or found.get(TAG_OWNER) != tags.get(TAG_OWNER)):
                raise ConfigError(
                    f"security group {name!r} already exists in vpc {vpc_id} and belongs "
                    f"to another deployment or owner ({found.get(TAG_OWNER) or 'untagged'}). "
                    "rodeo will not reuse it; delete it or deploy again for a new id."
                ) from exc
            return str(groups[0]["GroupId"])

    @classmethod
    def _create_managed_sg(
        cls, ec2: Any, *, vpc_id: str, workshop: str, identity: dict[str, str],
    ) -> str:
        return cls._create_sg(
            ec2,
            vpc_id=vpc_id,
            name=f"rodeo-{safe_lab(workshop)[:200]}-{identity[TAG_DEPLOYMENT]}",
            description=(
                f"rodeo-managed: {workshop} - SSH + Harvester UI + Rancher "
                f"NodePort ({', '.join(str(p) for p in MANAGED_SG_PORTS)})"
            ),
            tags={
                TAG_MANAGED_BY: TAG_MANAGED_BY_VALUE,
                TAG_WORKSHOP: workshop,
                TAG_RESOURCE: LAB_SG_RESOURCE,
                **identity,
            },
        )

    def _reconcile_managed_sg_ingress(
        self,
        ec2: Any,
        sg_id: str,
        caller_cidr: str,
        open_ports: tuple[int, ...] = (),
    ) -> None:
        """Desired state: exactly one ingress source (the caller's current
        public IP) per managed port, plus ``0.0.0.0/0`` on ``open_ports``.
        Revokes any other CIDR on those ports — safe because this SG is
        exclusively rodeo's, nothing else touches it — and authorizes the
        missing ones. No-ops on repeat runs from the same IP.

        Only ``rodeo fleet open-access`` passes ``open_ports``; every other
        caller keeps the operator-only default, so a re-provision closes any
        port a previous open-access opened."""
        resp = ec2.describe_security_groups(GroupIds=[sg_id])
        perms = (resp.get("SecurityGroups") or [{}])[0].get("IpPermissions") or []
        # The old student SSH port is never wanted: any rule on it (from an
        # older rodeo) is removed. The player port is like the UI ports: the
        # operator's address always, the world only while open-access has it
        # open, so the operator can check a lab's player before students come.
        for port in (*MANAGED_SG_PORTS, STUDENT_SSH_PORT, PLAYER_PORT):
            desired = set() if port == STUDENT_SSH_PORT else {caller_cidr, *_also_allowed()}
            if port in open_ports:
                desired.add(STUDENT_ACCESS_CIDR)
            current = {
                str(r.get("CidrIp"))
                for perm in perms
                if perm.get("IpProtocol") == "tcp"
                and perm.get("FromPort") == port
                and perm.get("ToPort") == port
                for r in perm.get("IpRanges") or []
                if r.get("CidrIp")
            }
            if current == desired:
                continue
            stale = current - desired
            if stale:
                _sg_call(ec2.revoke_security_group_ingress,
                    GroupId=sg_id,
                    IpPermissions=[
                        {
                            "IpProtocol": "tcp",
                            "FromPort": port,
                            "ToPort": port,
                            "IpRanges": [{"CidrIp": c} for c in stale],
                        }
                    ],
                )
            missing = sorted(desired - current)
            if missing:
                _sg_call(ec2.authorize_security_group_ingress,
                    GroupId=sg_id,
                    IpPermissions=[
                        {
                            "IpProtocol": "tcp",
                            "FromPort": port,
                            "ToPort": port,
                            "IpRanges": [
                                {
                                    "CidrIp": c,
                                    "Description": (
                                        "rodeo operator IP"
                                        if c == caller_cidr
                                        else "rodeo student access"
                                    ),
                                }
                                for c in missing
                            ],
                        }
                    ],
                )

    def _resolve_security_groups(
        self,
        ec2: Any,
        config: dict[str, Any],
        *,
        workshop: str | None = None,
        identity: dict[str, str] | None = None,
    ) -> list[str]:
        """``provider.security_group_ids`` if given (BYO SG, unchanged
        behaviour); otherwise a rodeo-managed SG scoped to this machine's
        current public IP on :data:`MANAGED_SG_PORTS`.

        Without a ``workshop`` — the standalone pre-flight capacity check,
        before any workshop-scoped resource should exist yet — falls back to
        the VPC's default SG so the DryRun probe has something real to
        reference. The real managed SG is only created once provisioning is
        actually about to happen (see ``provision``), so a capacity failure
        never leaves one behind.
        """
        sgs = config.get("security_group_ids")
        if sgs:
            return list(sgs)
        vpc_id = self._vpc_id_for_subnet(ec2, str(config["subnet_id"]))
        if not workshop or identity is None:
            return [self._default_sg_for_vpc(ec2, vpc_id)]
        sg_id = self._find_managed_sg(ec2, vpc_id=vpc_id, identity=identity)
        if sg_id is None:
            sg_id = self._create_managed_sg(
                ec2, vpc_id=vpc_id, workshop=workshop, identity=identity
            )
        caller_ip = self._caller_ip_fn()
        self._reconcile_managed_sg_ingress(ec2, sg_id, f"{caller_ip}/32")
        if config.get("host_to_host"):
            self._ensure_host_to_host(ec2, sg_id)
        return [sg_id]

    @staticmethod
    def _ensure_host_to_host(ec2: Any, sg_id: str) -> None:
        """All traffic between the workshop's own hosts (``provider.host_to_host``),
        for labs whose hosts form a cluster. A self-referencing rule: only members
        of this SG match it, nothing from outside. The port reconcile above only
        touches CIDR rules, so it never removes this one."""
        resp = ec2.describe_security_groups(GroupIds=[sg_id])
        perms = (resp.get("SecurityGroups") or [{}])[0].get("IpPermissions") or []
        for perm in perms:
            if perm.get("IpProtocol") == "-1" and any(
                p.get("GroupId") == sg_id for p in perm.get("UserIdGroupPairs") or []
            ):
                return
        ec2.authorize_security_group_ingress(
            GroupId=sg_id,
            IpPermissions=[
                {
                    "IpProtocol": "-1",
                    "UserIdGroupPairs": [
                        {"GroupId": sg_id, "Description": "rodeo host-to-host"}
                    ],
                }
            ],
        )

    def set_student_access(
        self,
        config: dict[str, Any],
        *,
        workshop: str,
        open_ports: tuple[int, ...],
    ) -> str:
        """Reconcile the workshop's managed SG to operator /32 plus
        ``0.0.0.0/0`` on ``open_ports`` (empty = close). Returns the SG id.

        Refuses BYO ``security_group_ids`` (not rodeo's to change) and a
        workshop without a managed SG yet (nothing provisioned)."""
        self.validate(config)
        if config.get("security_group_ids"):
            raise ConfigError(
                "provider.security_group_ids is set: rodeo does not change a "
                "security group it does not own. Open the lab ports on it yourself, "
                "or omit security_group_ids so rodeo manages one."
            )
        # Students never get SSH: :22 is the operator's (the rodeo key logs in
        # there) and the old student port is closed for good.
        bad = sorted(
            p for p in open_ports
            if p in (22, STUDENT_SSH_PORT) or p not in (*MANAGED_SG_PORTS, PLAYER_PORT)
        )
        if bad:
            raise ConfigError(f"ports {bad} cannot be opened to students")
        key = load_lab_ssh_key(workshop)
        if key is None:
            raise ConfigError(
                f"no rodeo-managed security group of yours for workshop {workshop!r} "
                "(run `rodeo fleet provision` first, from the machine that deployed it)"
            )
        identity = self.identity_tags(config, key)
        caller_ip = self._caller_ip_fn()
        home = str(config["region"])
        done: list[str] = []
        failed: list[str] = []
        # Every region of the lab: with placement the home region may hold no lab at all.
        for region in self.lab_regions(config, key):
            rec2 = self._client_in(config, region)
            try:
                vpc_id = (self._vpc_id_for_subnet(rec2, str(config["subnet_id"]))
                          if region == home and config.get("subnet_id") else None)
                sg_id = self._find_managed_sg(rec2, vpc_id=vpc_id, identity=identity)
                if sg_id:
                    self._reconcile_managed_sg_ingress(
                        rec2, sg_id, f"{caller_ip}/32", open_ports=tuple(open_ports)
                    )
                    done.append(sg_id)
            except Exception as exc:  # noqa: BLE001 - reported below with the others
                failed.append(f"{region}: {exc}")
        if failed:
            raise ConfigError(
                "student access changed only partly (done: "
                f"{', '.join(done) or 'none'}); failed in {'; '.join(failed)}. Run it again."
            )
        if not done:
            raise ConfigError(
                f"no rodeo-managed security group of yours for workshop {workshop!r} "
                "(run `rodeo fleet provision` first, from the machine that deployed it)"
            )
        return ",".join(done)

    def _cleanup_managed_sg(
        self,
        ec2: Any,
        config: dict[str, Any],
        *,
        identity: dict[str, str],
    ) -> DeprovisionResult | None:
        """Best-effort delete of this deployment's rodeo-managed lab SG.

        Only called when ``provider.security_group_ids`` was unset (rodeo
        owns the SG). SG deletion fails with DependencyViolation while any
        ENI is still attached. After ``terminate_instances`` that lasts until the
        instance is fully terminated, one to two minutes on large types such as
        i7i.4xlarge, so this retries every 10 s for about 5 minutes (counted
        through ``self._sleep``). It is never allowed to fail the destroy
        call: the SG costs nothing left behind, and a later
        `rodeo destroy` re-run or the tag-based sweep script will catch it.
        """
        try:
            subnet_id = str(config.get("subnet_id") or "")
            if not subnet_id and not config.get("_any_vpc"):
                return None
            vpc_id = self._vpc_id_for_subnet(ec2, subnet_id) if subnet_id else None
            sg_id = self._find_managed_sg(ec2, vpc_id=vpc_id, identity=identity)
            if not sg_id:
                return None
            return self._delete_sg_retrying(
                ec2,
                sg_id,
                attempts=31,  # 30 waits of 10 s: about 5 minutes
                still_attached="still attached (instance ENIs still detaching after ~5 min): "
                "re-run destroy, or it'll be caught by a tag-based sweep",
            )
        except Exception:  # noqa: BLE001 — cleanup must never fail the destroy call
            return None

    def assert_available(
        self,
        config: dict[str, Any],
        *,
        count: int = 1,
    ) -> None:
        """Fail closed if the instance type is not offered or has no capacity.

        Uses DescribeInstanceTypeOfferings (region) then RunInstances DryRun
        with the resolved AMI / subnet / SGs. ``count`` is reserved for fleet;
        single-host v1 always passes 1.
        """
        if count < 1:
            raise ConfigError("availability count must be >= 1")
        self.validate(config)
        itype = str(config.get("instance_type") or "").strip()
        if not itype:
            raise ConfigError("provider.instance_type is required before availability check")
        region = str(config["region"])
        ec2 = self._client(config)

        offerings = ec2.describe_instance_type_offerings(
            LocationType="region",
            Filters=[{"Name": "instance-type", "Values": [itype]}],
        )
        if not (offerings.get("InstanceTypeOfferings") or []):
            raise ConfigError(
                f"instance type {itype} is not offered in region {region}. "
                "Pick another region (e.g. eu-west-1, us-east-1) or a different "
                "provider.instance_tier / provider.instance_type."
            )

        # Reachability before capacity: a host students can't SSH to is useless
        # even when the instance type is available.
        self.assert_public_ingress(ec2, config)

        # Capacity probe: DryRun with real networking + AMI.
        cfg = dict(config)
        cfg["ami"] = self.resolve_ami(ec2, cfg)
        # No workshop context here (standalone pre-flight): fall back to the
        # VPC's default SG rather than create the real managed one this early
        # — a capacity failure below must not leave a security group behind.
        cfg["security_group_ids"] = self._resolve_security_groups(ec2, cfg)
        try:
            # MinCount=count would request N; AWS DryRun still validates capacity path.
            kwargs = self._run_instances_kwargs(
                cfg,
                host_id="capacity-probe",
                workshop=str(cfg.get("workshop") or "rodeo-capacity-probe"),
                dry_run=True,
                min_count=count,
                max_count=count,
            )
            # The key pair may not exist yet: provisioning imports it after this
            # check (ensure_ec2_key_pair), so a first deploy with a custom
            # provider.key_name failed here with InvalidKeyPair.NotFound. The
            # probe is about capacity; the key is checked before the real launch.
            kwargs.pop("KeyName", None)
            ec2.run_instances(**kwargs)
        except Exception as exc:  # noqa: BLE001 — boto ClientError varies by install
            code, message = _aws_error_parts(exc)
            if code == "DryRunOperation":
                return
            if code in (
                "InsufficientInstanceCapacity",
                "InstanceLimitExceeded",
                "MaxSpotInstanceCountExceeded",
                "VcpuLimitExceeded",
                "Unsupported",
            ):
                raise ConfigError(
                    f"not enough capacity for {count}× {itype} in region {region} "
                    f"({code}). Try another region, lower provider.count, or pick a "
                    f"different instance tier/type. AWS said: {message}"
                ) from exc
            # InvalidAMI / auth / bad subnet should surface clearly too
            raise ConfigError(
                f"AWS availability check failed for {itype} in {region} "
                f"({code or type(exc).__name__}): {message}"
            ) from exc

    def resolve_ami(self, ec2: Any, config: dict[str, Any]) -> str:
        """Return ImageId: explicit ``ami`` or newest match for ``ami_name_filter``."""
        ami = str(config.get("ami") or "").strip()
        if ami:
            return ami
        filt, owners = default_ami_filter(config, registration=bool(config.get(REGISTRATION_FLAG)))
        resp = ec2.describe_images(
            Owners=list(owners),
            Filters=[
                {"Name": "name", "Values": [filt]},
                {"Name": "state", "Values": ["available"]},
                {"Name": "architecture", "Values": ["x86_64"]},
            ],
        )
        images = list(resp.get("Images") or [])
        if not images:
            raise ConfigError(
                f"no AMI matched ami_name_filter={filt!r} owners={owners!r} — "
                + ("subscribe to SLES 16 BYOS on AWS Marketplace once, or set "
                   if config.get(REGISTRATION_FLAG) else
                   "subscribe to openSUSE Leap on AWS Marketplace once, or set ")
                + "provider.ami to an explicit ami-… id (SLES 16 / Leap 16)"
            )
        images.sort(key=lambda i: str(i.get("CreationDate") or ""), reverse=True)
        chosen = images[0]
        image_id = str(chosen.get("ImageId") or "").strip()
        if not image_id:
            raise ConfigError(f"matched AMI missing ImageId for filter {filt!r}")
        return image_id

    def provision(
        self,
        spec: ProvisionSpec,
        config: dict[str, Any],
    ) -> list[ProvisionedHost]:
        """Create or reuse the lab hosts of ``spec``.

        Without ``config['placement']`` every host goes to ``config['region']``
        and ``config['subnet_id']``, exactly as before placement existed. With
        it (multi-region placement, ``rodeo/fleet/placement.py``) each entry
        ``{region, subnet_id, instance_type?, capacity_reservation_id?, hosts}``
        says where its new hosts are created. A host that already runs anywhere
        in the lab's regions stays where it is.

        Slots run in parallel. If one fails, the hosts the others brought up are
        still returned, on the raised PartialProvision, so the caller records them.
        """
        profile = str(config.get("lab_profile") or config.get("profile") or "harvester")
        cfg = self.apply_instance_selection(config, profile=profile)
        self.validate(cfg)
        reject_reserved_labels(cfg.get("labels"))
        placed_mode = bool(cfg.get("placement"))
        if placed_mode:
            if cfg.get("ami") or cfg.get("security_group_ids"):
                raise ConfigError("provider.placement cannot be used with provider.ami or "
                                  "provider.security_group_ids: both exist in one region only")
            if cfg.get("host_to_host"):
                raise ConfigError("provider.placement cannot be used with host_to_host: hosts in "
                                  "different regions do not share a network")
        slots = self._placement_slots(cfg, spec.host_ids)
        home = str(cfg["region"])
        ec2 = self._client(cfg)
        cfg = dict(cfg)
        if not placed_mode and not cfg.get("ami"):
            # Before the key: a bad AMI filter must not leave a fresh key pair behind.
            cfg["ami"] = self.resolve_ami(ec2, cfg)
        slot_regions = tuple(dict.fromkeys(str(sl["region"]) for sl in slots))
        lab_key, mine = self._lab_key(ec2, cfg, spec.workshop, regions=slot_regions)
        identity = self.identity_tags(cfg, lab_key)
        key_path = str(lab_key.private)
        # The lab's own key for the SSH wait, whatever ProvisionSpec carried.
        wait_spec = ProvisionSpec(
            workshop=spec.workshop,
            host_ids=spec.host_ids,
            ssh_user=spec.ssh_user,
            identity_file=key_path,
            extra_labels=spec.extra_labels,
            wait_ssh=spec.wait_ssh,
            ssh_timeout=spec.ssh_timeout,
        )
        cfg["key_name"] = lab_key.key_name
        cfg["public_key"] = lab_key.public.read_text()
        # Hosts that already exist, in any region of this lab.
        existing: dict[str, tuple[str, dict[str, Any]]] = {}
        by_region = {home: mine}
        for r in (*self.lab_regions(cfg, lab_key), *slot_regions):
            if r not in by_region:
                by_region[r] = self._mine(self._client_in(cfg, r), spec.workshop, lab_key)
        for r, insts in by_region.items():
            for inst in insts:
                tags = _tags(inst)
                if tags.get(TAG_ROLE) in NON_LAB_ROLES:
                    continue
                hid = tags.get(TAG_HOST_ID)
                if hid and hid not in existing:
                    existing[hid] = (r, inst)
        # One work item per (region, subnet, type, reservation): its new hosts,
        # plus hosts alive in that region. A live host stays where it runs.
        work: list[tuple[dict[str, Any], list[str]]] = []
        if not placed_mode:
            # One region, one subnet: one work item for every host, as before placement.
            scfg = dict(cfg)
            if any(h not in existing for h in wait_spec.host_ids) and not scfg.get("security_group_ids"):
                self.assert_available(scfg, count=sum(1 for h in wait_spec.host_ids if h not in existing))
                scfg["security_group_ids"] = self._resolve_security_groups(
                    ec2, scfg, workshop=wait_spec.workshop, identity=identity)
            elif any(h not in existing for h in wait_spec.host_ids):
                self.assert_available(scfg, count=sum(1 for h in wait_spec.host_ids if h not in existing))
            return self._provision_slot(ec2, scfg, wait_spec, list(wait_spec.host_ids), existing,
                                        identity, lab_key, key_path, placed_mode=False)
        for sl in slots:
            r = str(sl["region"])
            new = [h for h in sl["hosts"] if h not in existing]
            if not new:
                continue
            scfg = {k: v for k, v in cfg.items() if k not in ("subnet_id", "capacity_reservation_id")}
            scfg["region"] = r
            if r != home:
                scfg.pop("ami", None)
            subnet = sl.get("subnet_id") or (cfg.get("subnet_id") if r == home else "")
            if not subnet:
                raise ConfigError(f"placement for region {r} needs a subnet_id")
            scfg["subnet_id"] = subnet
            for k in ("instance_type", "capacity_reservation_id"):
                if sl.get(k):
                    scfg[k] = sl[k]
            work.append((scfg, new))
        live_by_region: dict[str, list[str]] = {}
        for hid in wait_spec.host_ids:
            if hid in existing:
                live_by_region.setdefault(existing[hid][0], []).append(hid)
        for r, hids in live_by_region.items():
            scfg = {k: v for k, v in cfg.items() if k not in ("subnet_id", "capacity_reservation_id")}
            scfg["region"] = r
            if r == home and cfg.get("subnet_id"):
                scfg["subnet_id"] = cfg["subnet_id"]
            work.append((scfg, hids))
        if not work:
            return []
        # Security groups once per region and VPC, before the slots run in
        # parallel: two slots creating or editing the same SG would race.
        sg_cache: dict[tuple[str, str], list[str]] = {}
        reconciled: set[str] = set()
        for scfg, hids in work:
            if not any(h not in existing for h in hids):
                # Only reused hosts here: their SG still follows this machine's IP.
                r = str(scfg["region"])
                if r not in reconciled:
                    reconciled.add(r)
                    rec2 = self._client(scfg)
                    sg = self._find_managed_sg(rec2, vpc_id=None, identity=identity)
                    if sg:
                        self._reconcile_managed_sg_ingress(rec2, sg, f"{self._caller_ip_fn()}/32")
                continue
            if not scfg.get("subnet_id"):
                continue
            sec2 = self._client(scfg)
            if not scfg.get("capacity_reservation_id"):
                if "ami" not in scfg:
                    scfg["ami"] = self.resolve_ami(sec2, scfg)
                # Capacity before any SG is made: a failed check leaves nothing behind.
                self.assert_available(scfg, count=sum(1 for h in hids if h not in existing))
            vpc = self._vpc_id_for_subnet(sec2, str(scfg["subnet_id"]))
            if (scfg["region"], vpc) not in sg_cache:
                sg_cache[(scfg["region"], vpc)] = self._resolve_security_groups(
                    sec2, scfg, workshop=wait_spec.workshop, identity=identity)
            scfg["security_group_ids"] = sg_cache[(scfg["region"], vpc)]

        def run(item: tuple[dict[str, Any], list[str]]) -> list[ProvisionedHost]:
            scfg, hosts = item
            sec2 = self._client(scfg)
            return self._provision_slot(sec2, scfg, wait_spec, hosts, existing, identity, lab_key,
                                        key_path, placed_mode=placed_mode)

        done: list[ProvisionedHost] = []
        errors: list[BaseException] = []
        if len(work) == 1:
            done = run(work[0])
        else:
            from concurrent.futures import ThreadPoolExecutor, as_completed

            with ThreadPoolExecutor(max_workers=min(len(work), 8)) as pool:
                futures = [pool.submit(run, item) for item in work]
                for fut in as_completed(futures):
                    try:
                        done += fut.result()
                    except Exception as exc:  # noqa: BLE001 - raised below, after the others
                        errors.append(exc)
        got = {h.id: h for h in done}
        ordered = [got[h] for h in wait_spec.host_ids if h in got]
        if errors:
            raise PartialProvision(str(errors[0]), ordered) from errors[0]
        return ordered

    @staticmethod
    def _placement_slots(cfg: dict[str, Any], host_ids: list[str]) -> list[dict[str, Any]]:
        placement = cfg.get("placement")
        if not placement:
            return [{"region": str(cfg["region"]), "subnet_id": cfg.get("subnet_id"),
                     "hosts": list(host_ids)}]
        if not isinstance(placement, list):
            raise ConfigError("provider.placement must be a list of {region, subnet_id, hosts}")
        slots: list[dict[str, Any]] = []
        seen: set[str] = set()
        for entry in placement:
            if not isinstance(entry, dict) or not entry.get("region"):
                raise ConfigError("each provider.placement entry needs a region")
            hosts = [str(h) for h in entry.get("hosts") or []]
            dup = seen.intersection(hosts)
            if dup:
                raise ConfigError(f"hosts placed twice: {sorted(dup)}")
            seen.update(hosts)
            slots.append({**entry, "region": str(entry["region"]), "hosts": hosts})
        missing = [h for h in host_ids if h not in seen]
        if missing:
            # Unplaced hosts (an older inventory, a host added by hand) go home.
            slots.append({"region": str(cfg["region"]), "subnet_id": cfg.get("subnet_id"),
                          "hosts": missing})
        for sl in slots:
            sl["hosts"] = [h for h in sl["hosts"] if h in host_ids]
        return [sl for sl in slots if sl["hosts"]]

    def _provision_slot(
        self,
        ec2: Any,
        cfg: dict[str, Any],
        wait_spec: ProvisionSpec,
        host_ids: list[str],
        existing: dict[str, tuple[str, dict[str, Any]]],
        identity: dict[str, str],
        lab_key: LabKey,
        key_path: str,
        *,
        placed_mode: bool = False,
    ) -> list[ProvisionedHost]:
        """Create or reuse ``host_ids`` in ``cfg['region']`` / ``cfg['subnet_id']``.
        AMI, capacity and security group were settled by ``provision``."""
        cfg = dict(cfg)
        if any(h not in existing for h in host_ids) and "ami" not in cfg:
            cfg["ami"] = self.resolve_ami(ec2, cfg)
        if not placed_mode and cfg.get("subnet_id") and not cfg.get("security_group_ids"):
            # Single region, only reused hosts: reconcile the SG to this
            # machine's IP as before.
            cfg["security_group_ids"] = self._resolve_security_groups(
                ec2, cfg, workshop=wait_spec.workshop, identity=identity
            )
        # Launch (or start) every host first, then wait for each: a hundred labs
        # boot in parallel, and the capacity reserved for them is used within
        # minutes instead of one host at a time.
        launched: dict[str, tuple[dict[str, Any], str]] = {}
        for host_id in host_ids:
            if host_id in existing:
                inst = existing[host_id][1]
                if inst["State"]["Name"] in ("stopped", "stopping"):
                    self._clear_reservation_target(ec2, inst)
                    ec2.start_instances(InstanceIds=[inst["InstanceId"]])
                launched[host_id] = (inst, "reuse")
            else:
                launched[host_id] = (self._create(ec2, wait_spec, cfg, host_id, identity), "create")
        out: list[ProvisionedHost] = []
        try:
            self._finish_slot(ec2, cfg, wait_spec, host_ids, launched, identity, lab_key, key_path,
                              placed_mode, out)
        except PartialProvision:
            raise
        except Exception as exc:
            if not placed_mode:
                raise  # one region: fails exactly as before placement existed
            # The hosts that are up go back to the caller to be recorded.
            raise PartialProvision(str(exc), out) from exc
        return out

    def _finish_slot(self, ec2: Any, cfg: dict[str, Any], wait_spec: ProvisionSpec, host_ids: list[str],
                     launched: dict[str, tuple[dict[str, Any], str]], identity: dict[str, str],
                     lab_key: LabKey, key_path: str, placed_mode: bool, out: list[ProvisionedHost]) -> None:
        for host_id in host_ids:
            inst, action = launched[host_id]
            inst = self._wait_running(ec2, inst["InstanceId"], timeout=float(cfg.get("wait_timeout") or 600))
            public_ip = (inst.get("PublicIpAddress") or "").strip()
            if action == "create":
                with _KNOWN_HOSTS_LOCK:  # slots run in parallel; one known_hosts file
                    forget_host_key(wait_spec.workshop, public_ip)  # EC2 reuses public IPs
            if not public_ip:
                raise ConfigError(
                    f"AWS instance {inst['InstanceId']} ({host_id}) has no public IP: "
                    "enable associate_public_ip or use a subnet that assigns one"
                )
            labels = {
                "provider": "aws",
                **wait_spec.extra_labels,
                **(cfg.get("labels") or {}),
                "deployment": identity[TAG_DEPLOYMENT],
            }
            if placed_mode:
                labels[LABEL_REGION] = str(cfg["region"])
                az = str((inst.get("Placement") or {}).get("AvailabilityZone") or "")
                if az:
                    labels[LABEL_AZ] = az
                subnet = str(inst.get("SubnetId") or cfg.get("subnet_id") or "")
                if subnet:
                    labels[LABEL_SUBNET] = subnet
                labels[LABEL_TYPE] = str(inst.get("InstanceType") or cfg.get("instance_type") or "")
            expiry_tag = _tag(inst, deadman.TAG_EXPIRES_AT)
            if expiry_tag:
                labels["expires_at"] = expiry_tag
            labels = {str(k): str(v) for k, v in labels.items()}
            host = ProvisionedHost(
                id=host_id,
                ssh=public_ip,
                public_ip=public_ip,
                labels=labels,
                provider_id=inst["InstanceId"],
            )
            if wait_spec.wait_ssh:
                self._wait_ssh(wait_spec, host, timeout=wait_spec.ssh_timeout)
                if not cfg.get(REGISTRATION_FLAG):  # BYOS has no repos until rodeo up registers it
                    self._wait_repos(wait_spec, host, timeout=float(cfg.get("repo_timeout") or 600))
                inv = FleetInventory(
                    name=wait_spec.workshop,
                    lab_dir="/",
                    defaults={
                        "ssh_user": wait_spec.ssh_user,
                        "identity_file": key_path,
                    },
                    hosts=[],
                )
                fh = FleetHost(id=host.id, ssh=host.ssh, public_ip=host.public_ip)
                plant_rodeo_ssh_key(inv, fh, key=planted_key(cfg, lab_key, host.id))
            host = ProvisionedHost(
                id=host.id,
                ssh=host.ssh,
                public_ip=host.public_ip,
                labels={**host.labels, "provision_action": action},
                provider_id=host.provider_id,
            )
            out.append(host)

    @staticmethod
    def _clear_reservation_target(ec2: Any, inst: dict[str, Any]) -> None:
        """A host launched into a capacity reservation keeps targeting it, and
        once the reservation is cancelled it cannot start again. While it is
        stopped, point it at no reservation."""
        target = (inst.get("CapacityReservationSpecification") or {}).get("CapacityReservationTarget")
        if not target or inst["State"]["Name"] != "stopped":
            return
        try:
            ec2.modify_instance_capacity_reservation_attributes(
                InstanceId=inst["InstanceId"],
                CapacityReservationSpecification={"CapacityReservationPreference": "none"},
            )
        except Exception:  # noqa: BLE001 - start_instances reports the real problem
            pass

    def deprovision(
        self,
        spec: ProvisionSpec,
        config: dict[str, Any],
    ) -> list[DeprovisionResult]:
        """Terminate this caller's deployment of ``spec.workshop`` (never a
        teammate's lab with the same name): matched by deployment id + owner,
        by the local key for labs from before issue #175, or, without a local
        key, only the instance ids this machine recorded.

        A multi-region lab is torn down in every region its key was imported
        into; the key goes once no instance is left in any of them."""
        self.validate(config)
        ec2 = self._client(config)
        owner = self.owner(config)
        key = load_lab_ssh_key(spec.workshop)
        home = str(config["region"])
        regions = list(self.lab_regions(config, key))
        results: list[DeprovisionResult] = []
        terminated_ids: set[str] = set()
        want = set(spec.host_ids) if spec.host_ids else None
        found_any = False
        for region in regions:
            rcfg = config if region == home else {
                k: v for k, v in config.items() if k not in ("subnet_id", "placement")
            } | {"region": region, "_any_vpc": True}
            rec2 = ec2 if region == home else self._client(rcfg)
            if key is not None:
                lab = self._mine(rec2, spec.workshop, key)
                self._adopt(rec2, rcfg, spec.workshop, key, lab)
                identity: dict[str, str] | None = self.identity_tags(rcfg, key)
            else:
                lab = self._recorded(rec2, spec, owner)
                deps = {_tags(i).get(TAG_DEPLOYMENT) for i in lab} - {None}
                identity = (
                    deployment_tags(owner, deps.pop(), _rodeo_version()) if len(deps) == 1 else None
                )
            targets: list[tuple[str, str]] = []  # host_id, instance_id
            for inst in lab:
                tags = _tags(inst)
                hid = tags.get(TAG_HOST_ID) or inst["InstanceId"]
                if tags.get(TAG_ROLE) in NON_LAB_ROLES:
                    continue  # the portal and the operator host have their own teardown
                if want is not None and hid not in want:
                    continue
                if is_protected(tags):
                    found_any = True
                    results.append(DeprovisionResult(id=hid, ok=False, error=PROTECT_HINT,
                                                     provider_id=inst["InstanceId"]))
                    continue
                targets.append((hid, inst["InstanceId"]))
            if targets:
                found_any = True
                ids = [iid for _, iid in targets]
                try:
                    rec2.terminate_instances(InstanceIds=ids)
                    states = self._confirm_terminating(rec2, ids)
                    confirmed = {
                        iid for iid, st in states.items()
                        if st in ("terminated", "shutting-down")
                    }
                    terminated_ids.update(confirmed)
                    self._ledger_terminate(rcfg, [i for i in lab if i["InstanceId"] in ids])
                    self._drop_ttl_alarms(rcfg, ids)
                    results += [
                        self._terminate_result(hid, iid, states) for hid, iid in targets
                    ]
                except Exception as exc:  # noqa: BLE001
                    results += [
                        DeprovisionResult(id=hid, ok=False, error=str(exc), provider_id=iid)
                        for hid, iid in targets
                    ]

            # Managed-SG cleanup (only ours to delete when the operator didn't
            # supply provider.security_group_ids), and only once nothing else of
            # this deployment is still alive in this region: `spec.host_ids` can
            # scope a partial teardown (Fleet destroying one student while others
            # keep running). A fresh re-query is the authoritative check, correct
            # whether termination above succeeded, failed or found nothing to do.
            if not config.get("security_group_ids") and identity is not None:
                remaining = self._deployment_instances(rec2, identity)
                if key is not None:
                    remaining += self._mine(rec2, spec.workshop, key)
                # The portal VM (F5.2) has its own SG and lifecycle: it must not keep
                # the lab SG alive, or `fleet deprovision --keep-portal` leaks it.
                still_alive = any(
                    inst["InstanceId"] not in terminated_ids
                    and _tag(inst, TAG_ROLE) not in NON_LAB_ROLES
                    for inst in remaining
                )
                if not still_alive:
                    cleanup = self._cleanup_managed_sg(rec2, rcfg, identity=identity)
                    if cleanup:
                        results.append(cleanup)

        if not found_any:
            no_match = [
                DeprovisionResult(id=hid, ok=True, detail="no matching instance")
                for hid in (spec.host_ids or [])
            ] or [
                DeprovisionResult(id="*", ok=True, detail="no matching instances")
            ]
            results = no_match + results
        # The lab key lives exactly as long as the lab: gone with its last
        # instance in any region. The portal counts here (it was launched with
        # this key).
        if key is not None and not self._mine(ec2, spec.workshop, key, exclude=terminated_ids) \
                and not self._mine_elsewhere(config, spec.workshop, key, exclude=terminated_ids):
            key_result = self._delete_lab_key(ec2, spec.workshop, config)
            if key_result:
                results.append(key_result)
        return results

    def _live_instances(self, ec2: Any, filters: list[dict[str, Any]]) -> list[dict[str, Any]]:
        resp = ec2.describe_instances(Filters=[
            *filters,
            {"Name": "instance-state-name", "Values": LIVE_STATES},
        ])
        return [
            inst
            for res in resp.get("Reservations") or []
            for inst in res.get("Instances") or []
        ]

    def _deployment_instances(self, ec2: Any, identity: dict[str, str]) -> list[dict[str, Any]]:
        """Live instances tagged with this deployment id and owner."""
        return self._live_instances(ec2, [
            {"Name": f"tag:{TAG_MANAGED_BY}", "Values": [TAG_MANAGED_BY_VALUE]},
            {"Name": f"tag:{TAG_DEPLOYMENT}", "Values": [identity[TAG_DEPLOYMENT]]},
            {"Name": f"tag:{TAG_OWNER}", "Values": [identity[TAG_OWNER]]},
        ])

    def _lab_hosts(self, spec: ProvisionSpec, config: dict[str, Any]) -> list[tuple[Any, str, dict]]:
        """(ec2 client, host id, instance) of this caller's lab hosts, in every region
        the lab uses, portal and operator left out. Read-only: adopts nothing."""
        self.validate(config)
        owner = self.owner(config)
        key = load_lab_ssh_key(spec.workshop)
        home = str(config["region"])
        want = set(spec.host_ids) if spec.host_ids else None
        out = []
        for region in self.lab_regions(config, key):
            rcfg = config if region == home else {
                k: v for k, v in config.items() if k not in ("subnet_id", "placement")
            } | {"region": region, "_any_vpc": True}
            ec2 = self._client(rcfg)
            lab = self._mine(ec2, spec.workshop, key) if key is not None \
                else self._recorded(ec2, spec, owner)
            for inst in lab:
                tags = _tags(inst)
                hid = tags.get(TAG_HOST_ID) or inst["InstanceId"]
                if tags.get(TAG_ROLE) in NON_LAB_ROLES or (want is not None and hid not in want):
                    continue
                out.append((ec2, hid, inst))
        return out

    def protected_host_ids(self, spec: ProvisionSpec, config: dict[str, Any]) -> set[str]:
        """Host ids of this lab that carry the protect tag."""
        return {hid for _, hid, inst in self._lab_hosts(spec, config) if is_protected(_tags(inst))}

    def set_protect(self, spec: ProvisionSpec, config: dict[str, Any], on: bool) -> list[DeprovisionResult]:
        """Tag (or untag) this lab's hosts with the protect tag. Nothing else changes."""
        results = []
        for ec2, hid, inst in self._lab_hosts(spec, config):
            iid = inst["InstanceId"]
            try:
                if on:
                    ec2.create_tags(Resources=[iid], Tags=[{"Key": TAG_PROTECT, "Value": "true"}])
                else:
                    ec2.delete_tags(Resources=[iid], Tags=[{"Key": TAG_PROTECT}])
                results.append(DeprovisionResult(id=hid, ok=True, provider_id=iid,
                                                 detail="protected" if on else "unprotected"))
            except Exception as exc:  # noqa: BLE001
                results.append(DeprovisionResult(id=hid, ok=False, provider_id=iid, error=str(exc)))
        return results

    def _mine(
        self, ec2: Any, workshop: str, key: LabKey | None, *, exclude: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Live instances of this caller's deployment of ``workshop``, portal
        included: tagged with the key's deployment id + this owner, plus
        untagged ones from before issue #175 launched with this key."""
        if key is None:
            return []
        owner = self._owner_cache or ""
        found: dict[str, dict[str, Any]] = {}
        if key.deployment:
            for inst in self._live_instances(ec2, [
                {"Name": f"tag:{TAG_MANAGED_BY}", "Values": [TAG_MANAGED_BY_VALUE]},
                {"Name": f"tag:{TAG_DEPLOYMENT}", "Values": [key.deployment]},
            ]):
                found[inst["InstanceId"]] = inst
        for inst in self._live_instances(ec2, [
            {"Name": f"tag:{TAG_MANAGED_BY}", "Values": [TAG_MANAGED_BY_VALUE]},
            {"Name": f"tag:{TAG_WORKSHOP}", "Values": [workshop]},
        ]):
            found.setdefault(inst["InstanceId"], inst)
        skip = exclude or set()
        return [
            inst for iid, inst in found.items()
            if iid not in skip and is_mine(inst, workshop=workshop, key=key, owner=owner)
        ]

    def _recorded(self, ec2: Any, spec: ProvisionSpec, owner: str) -> list[dict[str, Any]]:
        """Destroy without the lab key: only instance ids this machine recorded,
        and only those still tagged for this lab and not owned by someone else."""
        ids = [i for i in spec.known_instance_ids if i]
        if not ids:
            raise ConfigError(
                f"lab {spec.workshop!r} has no SSH key on this machine and no recorded "
                "instance ids, so rodeo cannot tell which instances are yours. List "
                "your deployments with `rodeo cloud ls` and remove one with "
                "`rodeo cloud destroy <deployment>`."
            )
        out = []
        for inst in self._live_instances(ec2, [{"Name": "instance-id", "Values": ids}]):
            tags = _tags(inst)
            if tags.get(TAG_MANAGED_BY) != TAG_MANAGED_BY_VALUE:
                continue
            if tags.get(TAG_WORKSHOP) != spec.workshop:
                continue
            if tags.get(TAG_OWNER) not in (None, owner):
                continue
            out.append(inst)
        return out

    def _adopt(
        self,
        ec2: Any,
        config: dict[str, Any],
        workshop: str,
        key: LabKey,
        lab: list[dict[str, Any]],
    ) -> None:
        """Add the deployment tags to this caller's instances from before issue
        #175 (matched by the local key), plus their volumes, network interfaces,
        rodeo security groups and the key pair. Old resource names stay."""
        legacy = [i for i in lab if not _tag(i, TAG_DEPLOYMENT)]
        if not legacy:
            return
        identity = self.identity_tags(config, key)
        tag_list = _tag_list(identity)
        ec2.create_tags(Resources=[i["InstanceId"] for i in legacy], Tags=tag_list)
        for inst in legacy:
            inst["Tags"] = [*(inst.get("Tags") or []), *tag_list]
        extra: list[str] = []
        sg_ids: set[str] = set()
        for inst in legacy:
            for bdm in inst.get("BlockDeviceMappings") or []:
                vid = (bdm.get("Ebs") or {}).get("VolumeId")
                if vid:
                    extra.append(str(vid))
            for eni in inst.get("NetworkInterfaces") or []:
                if eni.get("NetworkInterfaceId"):
                    extra.append(str(eni["NetworkInterfaceId"]))
            sg_ids.update(str(g["GroupId"]) for g in inst.get("SecurityGroups") or [] if g.get("GroupId"))
        try:
            if sg_ids:
                groups = ec2.describe_security_groups(GroupIds=sorted(sg_ids)).get("SecurityGroups") or []
                for g in groups:
                    gt = _tags(g)
                    if (gt.get(TAG_MANAGED_BY) == TAG_MANAGED_BY_VALUE
                            and gt.get(TAG_WORKSHOP) == workshop
                            and not gt.get(TAG_DEPLOYMENT)):
                        extra.append(str(g["GroupId"]))
            pairs = ec2.describe_key_pairs(KeyNames=[key.key_name]).get("KeyPairs") or []
            extra.extend(str(p["KeyPairId"]) for p in pairs if p.get("KeyPairId"))
            if extra:
                ec2.create_tags(Resources=extra, Tags=tag_list)
        except Exception:  # noqa: BLE001 — the instances carry the tags; the rest is best-effort
            pass

    def _lab_key(
        self, ec2: Any, cfg: dict[str, Any], workshop: str,
        *, regions: tuple[str, ...] = (),
    ) -> tuple[LabKey, list[dict[str, Any]]]:
        """The SSH key this deployment of ``workshop`` uses, and its live instances.

        A lab with live instances of this caller keeps the key it was created
        with (older untagged ones get adopted). Otherwise this is a new
        deployment: a freshly generated key and deployment id, after the
        previous key is deleted locally and in EC2. A teammate's lab with the
        same name is not ours and does not block this.

        "Live instances" counts every region the key was imported into, so a
        multi-region lab whose hosts are all outside ``cfg['region']`` keeps
        its key. The key pair is imported into ``cfg['region']`` and into each
        of ``regions``; the instances returned are those in ``cfg['region']``."""
        region = str(cfg.get("region") or "")
        self.owner(cfg)
        self._sweep_stale_lab_keys(ec2, region, skip=workshop)
        key = load_lab_ssh_key(workshop)
        mine = self._mine(ec2, workshop, key)
        elsewhere = self._mine_elsewhere(cfg, workshop, key)
        if (mine or elsewhere) and key is not None:
            self._adopt(ec2, cfg, workshop, key, mine)
        else:
            if key is not None:
                self._delete_key_pairs(cfg, key)
            key = new_lab_ssh_key(workshop, region=region)
            mine = []
        for r in dict.fromkeys((region, *regions)):
            ensure_ec2_key_pair(
                self._client_in(cfg, r) if r != region else ec2,
                key_name=key.key_name,
                public_key=key.public,
                tags={TAG_MANAGED_BY: TAG_MANAGED_BY_VALUE, TAG_WORKSHOP: workshop,
                      **self.identity_tags(cfg, key)},
            )
            key = add_lab_key_region(workshop, r) or key
        return key, mine

    def _mine_elsewhere(
        self, cfg: dict[str, Any], workshop: str, key: LabKey | None,
        *, exclude: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        """This deployment's live instances in the key's regions other than
        ``cfg['region']``."""
        if key is None:
            return []
        home = str(cfg.get("region") or "")
        out: list[dict[str, Any]] = []
        for r in self.lab_regions(cfg, key):
            if r != home:
                out += self._mine(self._client_in(cfg, r), workshop, key, exclude=exclude)
        return out

    def _deployment_alive_anywhere(self, cfg: dict[str, Any], key: LabKey) -> bool:
        """Any live instance of the key's deployment in any enabled region. The
        sweep has no inventory, and a key's region list can be stale (an
        operator push), so before a key goes it looks everywhere."""
        if not key.deployment:
            return False
        try:
            regions = self.enabled_regions(cfg)
        except Exception:  # noqa: BLE001 - cannot tell: keep the key
            return True
        flt = [{"Name": f"tag:{TAG_MANAGED_BY}", "Values": [TAG_MANAGED_BY_VALUE]},
               {"Name": f"tag:{TAG_DEPLOYMENT}", "Values": [key.deployment]}]
        for r in regions:
            try:
                if self._live_instances(self._client_in(cfg, r), flt):
                    return True
            except Exception:  # noqa: BLE001
                return True
        return False

    def _delete_key_pairs(self, cfg: dict[str, Any], key: LabKey) -> bool:
        """Delete the key pair in every region it lives in. True when all went."""
        ok = True
        for r in self.lab_regions(cfg, key):
            ok = delete_ec2_key_pair(self._client_in(cfg, r), key.key_name) and ok
        return ok

    def _delete_lab_key(
        self, ec2: Any, workshop: str, cfg: dict[str, Any] | None = None,
    ) -> DeprovisionResult | None:
        key = load_lab_ssh_key(workshop)
        if key is None:
            return None
        if cfg is not None and len(self.lab_regions(cfg, key)) > 1:
            deleted = self._delete_key_pairs(cfg, key)
        else:
            deleted = delete_ec2_key_pair(ec2, key.key_name)
        if not deleted:
            return DeprovisionResult(
                id="key-pair", ok=True, provider_id=key.key_name,
                detail="delete failed - re-run destroy to retry",
            )
        delete_lab_ssh_key(workshop)
        return DeprovisionResult(id="key-pair", ok=True, provider_id=key.key_name,
                                 detail="deleted")

    def _sweep_stale_lab_keys(self, ec2: Any, region: str, *, skip: str) -> None:
        """Delete this machine's lab keys whose lab is gone (dead-man switch,
        console termination): the key pair in EC2 and the private key here.
        Only keys recorded for ``region``, older than ORPHAN_GRACE_HOURS, and
        only when no instance of that key's own deployment is left in any of
        its regions; never fails the caller. The grace keeps a second ``fleet
        up`` on this machine from deleting the key of a lab still provisioning
        (no instances yet)."""
        try:
            cutoff = time.time() - ORPHAN_GRACE_HOURS * 3600
            for key in list_lab_ssh_keys():
                if key.workshop == skip or not key.region or key.region != region:
                    continue
                if key.private.stat().st_mtime > cutoff:
                    continue
                if self._mine(ec2, key.workshop, key):
                    continue
                cfg = {"region": region}
                if self._mine_elsewhere(cfg, key.workshop, key):
                    continue
                if self._deployment_alive_anywhere(cfg, key):
                    continue
                gone = (self._delete_key_pairs(cfg, key) if len(key.regions) > 1
                        else delete_ec2_key_pair(ec2, key.key_name))
                if gone:
                    delete_lab_ssh_key(key.workshop)
        except Exception:  # noqa: BLE001 — housekeeping only
            pass

    def _create(
        self,
        ec2: Any,
        spec: ProvisionSpec,
        config: dict[str, Any],
        host_id: str,
        identity: dict[str, str],
    ) -> dict[str, Any]:
        kwargs = self._run_instances_kwargs(
            config,
            host_id=host_id,
            workshop=spec.workshop,
            ssh_user=spec.ssh_user,
            extra_labels=spec.extra_labels,
            identity=identity,
            dry_run=False,
            min_count=1,
            max_count=1,
            lab_host=True,
        )
        inst = ec2.run_instances(**kwargs)["Instances"][0]
        self._ledger_launch(config, inst, kwargs)
        self._arm_ttl_alarm(config, inst, kwargs)
        return inst

    def _run_instances_kwargs(
        self,
        config: dict[str, Any],
        *,
        host_id: str,
        workshop: str,
        ssh_user: str = "ec2-user",
        extra_labels: dict[str, str] | None = None,
        identity: dict[str, str] | None = None,
        dry_run: bool = False,
        min_count: int = 1,
        max_count: int = 1,
        lab_host: bool = False,
    ) -> dict[str, Any]:
        reject_reserved_labels(config.get("labels"))
        tags = {"Name": f"{workshop}-{host_id}"}
        for k, v in (config.get("labels") or {}).items():
            tags[str(k)] = str(v)
        for k, v in (extra_labels or {}).items():
            tags[str(k)] = str(v)
        # Identity, ownership and expiry go last so no label can replace them:
        # deprovision finds instances by these tags, and a lost one would leak
        # the instance or let someone else's destroy match it.
        tags.update(identity or {})
        tags.update(ownership_tags(workshop, host_id))
        # Dead-man switch (deadman.py): every instance rodeo creates expires,
        # except kvm-hosts labs that turned it off (tagged "never").
        expiry = deadman.expires_at(config)
        tags[deadman.TAG_EXPIRES_AT] = deadman.iso(expiry) if expiry else deadman.NEVER

        ni: dict[str, Any] = {
            "DeviceIndex": 0,
            "SubnetId": str(config["subnet_id"]),
            "Groups": list(config["security_group_ids"]),
            "AssociatePublicIpAddress": bool(config.get("associate_public_ip", True)),
        }
        kwargs: dict[str, Any] = {
            "ImageId": str(config["ami"]),
            "InstanceType": str(config["instance_type"]),
            "KeyName": str(config.get("key_name") or DEFAULT_EC2_KEY_NAME),
            "MinCount": min_count,
            "MaxCount": max_count,
            "NetworkInterfaces": [ni],
            # Instance first (tests read index 0). AWS does not copy instance
            # tags onto the root volume or the ENI, so both get their own entry
            # and the disk shows up under the same tags on the bill (#175).
            "TagSpecifications": [
                {"ResourceType": rtype, "Tags": _tag_list(tags)}
                for rtype in ("instance", "volume", "network-interface")
            ],
            "DryRun": dry_run,
            # The guest's dead-man timer powers it off; AWS then terminates it
            # instead of keeping a stopped instance that still bills its disks.
            # Without a switch, a poweroff from inside only stops the host, so a
            # week-long lab survives it; `rodeo fleet destroy` terminates it.
            "InstanceInitiatedShutdownBehavior": "terminate" if expiry else "stop",
        }
        vol = int(config.get("volume_size_gib") or 0)
        if vol > 0:
            kwargs["BlockDeviceMappings"] = [
                {
                    "DeviceName": "/dev/sda1",
                    "Ebs": {"VolumeSize": vol, "VolumeType": "gp3", "DeleteOnTermination": True},
                }
            ]
        reservation = str(config.get("capacity_reservation_id") or "")
        if reservation:
            # Launch only into the capacity reserved for this host (fleet
            # placement reserves first, then launches).
            kwargs["CapacityReservationSpecification"] = {
                "CapacityReservationPreference": "capacity-reservations-only",
                "CapacityReservationTarget": {"CapacityReservationId": reservation},
            }
        itype = str(config["instance_type"]).lower()
        nested = config.get("nested_virtualization")
        if nested is None:
            nested = "metal" not in itype
        if nested:
            kwargs["CpuOptions"] = {"NestedVirtualization": "enabled"}
        if not dry_run:
            # Lab hosts start installing the KVM stack at boot, while the
            # laptop still waits for SSH. Not the portal VM: it runs no labs.
            boot_script = None
            if lab_host:
                from ..commands.install_deps import zypper_boot_install_script

                boot_script = zypper_boot_install_script()
            kwargs["UserData"] = build_ec2_userdata(
                ssh_user=ssh_user, expires_at=expiry, boot_script=boot_script,
                public_key=config.get("public_key"),
            )
        return kwargs

    def _wait_running(self, ec2: Any, instance_id: str, *, timeout: float) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                resp = ec2.describe_instances(InstanceIds=[instance_id])
            except Exception as exc:  # noqa: BLE001 — boto ClientError varies by install
                # EC2 is eventually consistent: right after RunInstances the new
                # id can be reported as not found. Keep polling instead of
                # crashing and leaving a running host nobody tracks.
                if _aws_error_parts(exc)[0] != "InvalidInstanceID.NotFound":
                    raise
                self._sleep(5)
                continue
            reservations = resp.get("Reservations") or []
            if not reservations or not reservations[0].get("Instances"):
                self._sleep(5)
                continue
            inst = reservations[0]["Instances"][0]
            state = inst["State"]["Name"]
            if state == "running" and inst.get("PublicIpAddress"):
                return inst
            if state in ("terminated", "shutting-down"):
                raise ConfigError(f"AWS instance {instance_id} entered state {state}")
            self._sleep(5)
        raise ConfigError(f"timed out waiting for AWS instance {instance_id} to be running")

    def _confirm_terminating(
        self, ec2: Any, instance_ids: list[str], *, timeout: float = 45.0,
    ) -> dict[str, str]:
        """Poll until each id is shutting-down/terminated (or timeout).

        Returns ``{instance_id: state}``. ``ok`` destroy results must use these
        observed states, not the TerminateInstances API ack alone.
        """
        pending = set(instance_ids)
        states: dict[str, str] = {}
        if not pending:
            return states
        deadline = time.monotonic() + timeout
        while pending and time.monotonic() < deadline:
            try:
                resp = ec2.describe_instances(InstanceIds=sorted(pending))
            except Exception as exc:  # noqa: BLE001
                if _aws_error_parts(exc)[0] != "InvalidInstanceID.NotFound":
                    raise
                # One unknown id fails the whole batch: ask per id so only the
                # ids EC2 really lost count as terminated.
                instances: list[dict[str, Any]] = []
                for iid in sorted(pending):
                    try:
                        one = ec2.describe_instances(InstanceIds=[iid])
                    except Exception as one_exc:  # noqa: BLE001
                        if _aws_error_parts(one_exc)[0] != "InvalidInstanceID.NotFound":
                            raise
                        states[iid] = "terminated"
                        pending.discard(iid)
                        continue
                    for res in one.get("Reservations") or []:
                        instances += res.get("Instances") or []
                resp = {"Reservations": [{"Instances": instances}]}
            seen: set[str] = set()
            for res in resp.get("Reservations") or []:
                for inst in res.get("Instances") or []:
                    iid = str(inst["InstanceId"])
                    seen.add(iid)
                    state = str(inst.get("State", {}).get("Name") or "")
                    if state in ("terminated", "shutting-down"):
                        states[iid] = state
                        pending.discard(iid)
                    elif state:
                        states[iid] = state
            for iid in list(pending - seen):
                states[iid] = "terminated"
                pending.discard(iid)
            if pending:
                self._sleep(2)
        for iid in pending:
            states.setdefault(iid, "unknown")
        return states

    def _terminate_result(
        self, host_id: str, instance_id: str, states: dict[str, str],
    ) -> DeprovisionResult:
        """Build a DeprovisionResult from observed terminate state."""
        state = states.get(instance_id, "unknown")
        if state in ("terminated", "shutting-down"):
            return DeprovisionResult(
                id=host_id, ok=True, provider_id=instance_id, detail=state,
            )
        if state == "unknown":
            return DeprovisionResult(
                id=host_id, ok=False, provider_id=instance_id,
                error="terminate accepted but instance state not observed",
                detail="pending",
            )
        return DeprovisionResult(
            id=host_id, ok=False, provider_id=instance_id,
            error=f"terminate accepted but instance still {state}",
            detail="pending",
        )

    # SLES PAYG on EC2 registers its repositories (guestregister) up to a minute after
    # sshd answers, and the installer's zypper fails with "No repositories defined"
    # (exit 104) until then. Same wait as the GCP provider. Count enabled repo rows
    # instead of trusting the exit code: `zypper lr -E` also exits 0 when repos exist
    # but none is enabled. Images without zypper pass at once.
    _REPOS_READY = ("command -v zypper >/dev/null || exit 0; "
                    "sudo -n zypper -n lr -E 2>/dev/null | grep -qE '^ *[0-9]+ *\\|'")

    def _wait_repos(self, spec: ProvisionSpec, host: ProvisionedHost, *, timeout: float) -> None:
        inv = FleetInventory(name=spec.workshop, lab_dir="/", hosts=[],
                             defaults={"ssh_user": spec.ssh_user, "identity_file": spec.identity_file})
        fh = FleetHost(id=host.id, ssh=host.ssh, public_ip=host.public_ip)
        deadline = time.monotonic() + timeout
        while True:
            result = run_remote(inv, fh, ["bash", "-c", self._REPOS_READY], timeout=60.0, as_root=False)
            if result.ok:
                return
            if time.monotonic() >= deadline:
                raise ConfigError(
                    f"{host.public_ip}: the image's package repositories are still not "
                    f"registered after {int(timeout)} s (SLES PAYG registers them at boot; "
                    "check `sudo systemctl status guestregister` on the host)"
                )
            self._sleep(10)

    def _wait_ssh(self, spec: ProvisionSpec, host: ProvisionedHost, *, timeout: float) -> None:
        inventory = FleetInventory(
            name=spec.workshop,
            lab_dir="/",
            defaults={
                "ssh_user": spec.ssh_user,
                "identity_file": spec.identity_file,
            },
            hosts=[],
        )
        fh = FleetHost(id=host.id, ssh=host.ssh, public_ip=host.public_ip)
        deadline = time.monotonic() + timeout
        last_err = "no attempt"
        need_sudo = str(spec.ssh_user or "").strip() not in ("", "root")
        while time.monotonic() < deadline:
            result = run_remote(inventory, fh, ["true"], timeout=20.0, as_root=False)
            if result.ok and need_sudo:
                # cloud-init may finish SSH before sudoers drop-in is in place
                sudo_ok = run_remote(
                    inventory, fh, ["sudo", "-n", "true"], timeout=20.0, as_root=False
                )
                if sudo_ok.ok:
                    return
                last_err = (sudo_ok.stderr or sudo_ok.stdout or "sudo -n not ready").strip()
            elif result.ok:
                return
            else:
                last_err = (result.stderr or result.stdout or f"exit {result.rc}").strip()
            self._sleep(10)
        raise ConfigError(
            f"SSH not ready on {host.id} ({host.public_ip}): {last_err[:200]} "
            "(waiting for login + passwordless sudo from cloud-init)"
        )

    # ------------------------------------------------------------------ portal VM (F5.2)
    def _ensure_portal_sg(
        self, ec2: Any, *, vpc_id: str, workshop: str, identity: dict[str, str],
    ) -> str:
        """Own SG for the portal: 80/443 from anywhere, 22 from the operator /32.

        Tagged ``rodeo-resource: portal-security-group`` so the lab SG lookup
        (filters on ``security-group``) can never return it."""
        sg_id = self._find_managed_sg(
            ec2, vpc_id=vpc_id, identity=identity, resource=PORTAL_SG_RESOURCE
        )
        if sg_id is None:
            sg_id = self._create_sg(
                ec2,
                vpc_id=vpc_id,
                name=f"rodeo-{safe_lab(workshop)[:200]}-{identity[TAG_DEPLOYMENT]}-portal",
                description=f"rodeo-managed: {workshop} claim portal - HTTPS 443, ACME 80, SSH operator",
                tags={
                    TAG_MANAGED_BY: TAG_MANAGED_BY_VALUE,
                    TAG_WORKSHOP: workshop,
                    TAG_RESOURCE: PORTAL_SG_RESOURCE,
                    **identity,
                },
            )
        caller = f"{self._caller_ip_fn()}/32"
        desired = {22: {caller}, **{p: {STUDENT_ACCESS_CIDR} for p in PORTAL_PUBLIC_PORTS}}
        perms = (ec2.describe_security_groups(GroupIds=[sg_id]).get("SecurityGroups") or [{}])[0]
        current: dict[int, set[str]] = {}
        for perm in perms.get("IpPermissions") or []:
            if perm.get("IpProtocol") == "tcp" and perm.get("FromPort") == perm.get("ToPort"):
                current.setdefault(int(perm["FromPort"]), set()).update(
                    str(r["CidrIp"]) for r in perm.get("IpRanges") or [] if r.get("CidrIp")
                )
        for port in sorted(set(desired) | set(current)):
            want, have = desired.get(port, set()), current.get(port, set())
            if have - want:
                ec2.revoke_security_group_ingress(GroupId=sg_id, IpPermissions=[{
                    "IpProtocol": "tcp", "FromPort": port, "ToPort": port,
                    "IpRanges": [{"CidrIp": c} for c in sorted(have - want)]}])
            if want - have:
                ec2.authorize_security_group_ingress(GroupId=sg_id, IpPermissions=[{
                    "IpProtocol": "tcp", "FromPort": port, "ToPort": port,
                    "IpRanges": [{"CidrIp": c, "Description": "rodeo portal"}
                                 for c in sorted(want - have)]}])
        return sg_id

    @staticmethod
    def _portal_of(lab: list[dict[str, Any]]) -> dict[str, Any] | None:
        for inst in lab:
            if _tag(inst, TAG_ROLE) == ROLE_PORTAL:
                return inst
        return None

    def provision_portal(
        self,
        config: dict[str, Any],
        *,
        workshop: str,
        ssh_user: str,
        instance_type: str | None = None,
        wait_ssh: bool = True,
        ssh_timeout: float = 600.0,
    ) -> ProvisionedHost:
        """Create or reuse the workshop's claim portal VM.

        Unlike lab hosts: small instance, no nested virtualisation, its own SG, and
        **no** ``plant_rodeo_ssh_key`` - only the public key reaches the portal (via
        cloud-init), so a compromised portal cannot reach any lab host."""
        self.validate(config)
        ec2 = self._client(config)
        cfg = dict(config)
        cfg["ami"] = self.resolve_ami(ec2, cfg)
        lab_key, mine = self._lab_key(ec2, cfg, workshop)
        tags_identity = self.identity_tags(cfg, lab_key)
        identity = str(lab_key.private)
        vpc_id = self._vpc_id_for_subnet(ec2, str(cfg["subnet_id"]))
        sg_id = self._ensure_portal_sg(ec2, vpc_id=vpc_id, workshop=workshop,
                                       identity=tags_identity)
        inst = self._portal_of(mine)
        action = "reuse"
        if inst is None:
            portal_cfg = {
                **cfg,
                "key_name": lab_key.key_name,
                "public_key": lab_key.public.read_text(),
                "instance_type": instance_type or DEFAULT_PORTAL_INSTANCE_TYPE,
                "nested_virtualization": False,
                "volume_size_gib": int(cfg.get("portal_volume_size_gib") or 20),
                "security_group_ids": [sg_id],
                "labels": {},
            }
            kwargs = self._run_instances_kwargs(
                portal_cfg, host_id=ROLE_PORTAL, workshop=workshop, ssh_user=ssh_user,
                extra_labels={TAG_ROLE: ROLE_PORTAL},
                identity=tags_identity,
            )
            inst = ec2.run_instances(**kwargs)["Instances"][0]
            self._ledger_launch(cfg, inst, kwargs)
            self._arm_ttl_alarm(cfg, inst, kwargs)
            action = "create"
        elif inst["State"]["Name"] in ("stopped", "stopping"):
            ec2.start_instances(InstanceIds=[inst["InstanceId"]])
        inst = self._wait_running(ec2, inst["InstanceId"], timeout=float(cfg.get("wait_timeout") or 600))
        ip = str(inst.get("PublicIpAddress") or "")
        if action == "create":
            forget_host_key(workshop, ip)
        portal_labels = {"provider": "aws", "provision_action": action}
        expiry_tag = _tag(inst, deadman.TAG_EXPIRES_AT)
        if expiry_tag:
            portal_labels["expires_at"] = expiry_tag
        host = ProvisionedHost(id=ROLE_PORTAL, ssh=ip, public_ip=ip,
                               labels=portal_labels,
                               provider_id=inst["InstanceId"])
        if wait_ssh:
            spec = ProvisionSpec(workshop=workshop, host_ids=[ROLE_PORTAL], ssh_user=ssh_user,
                                 identity_file=identity)
            self._wait_ssh(spec, host, timeout=ssh_timeout)
        return host

    # ------------------------------------------------------------------ operator host
    def _ensure_operator_sg(
        self, ec2: Any, *, vpc_id: str, workshop: str, identity: dict[str, str],
    ) -> str:
        """Own SG for the operator host: SSH from this machine's /32, nothing else.

        It holds the lab keys and an AWS session, so nothing is open to the world."""
        sg_id = self._find_managed_sg(
            ec2, vpc_id=vpc_id, identity=identity, resource=OPERATOR_SG_RESOURCE
        )
        if sg_id is None:
            sg_id = self._create_sg(
                ec2,
                vpc_id=vpc_id,
                name=f"rodeo-{safe_lab(workshop)[:200]}-{identity[TAG_DEPLOYMENT]}-operator",
                description=f"rodeo-managed: {workshop} operator host - SSH from the operator only",
                tags={
                    TAG_MANAGED_BY: TAG_MANAGED_BY_VALUE,
                    TAG_WORKSHOP: workshop,
                    TAG_RESOURCE: OPERATOR_SG_RESOURCE,
                    **identity,
                },
            )
        caller = f"{self._caller_ip_fn()}/32"
        perms = (ec2.describe_security_groups(GroupIds=[sg_id]).get("SecurityGroups") or [{}])[0]
        stale: dict[int, set[str]] = {}
        have22: set[str] = set()
        for perm in perms.get("IpPermissions") or []:
            cidrs = {str(r["CidrIp"]) for r in perm.get("IpRanges") or [] if r.get("CidrIp")}
            port = perm.get("FromPort")
            if perm.get("IpProtocol") == "tcp" and port == 22 and perm.get("ToPort") == 22:
                have22 |= cidrs
                stale[22] = cidrs - {caller}
            elif cidrs and port is not None:
                stale[int(port)] = cidrs
        for port, cidrs in stale.items():
            if cidrs:
                ec2.revoke_security_group_ingress(GroupId=sg_id, IpPermissions=[{
                    "IpProtocol": "tcp", "FromPort": port, "ToPort": port,
                    "IpRanges": [{"CidrIp": c} for c in sorted(cidrs)]}])
        if caller not in have22:
            ec2.authorize_security_group_ingress(GroupId=sg_id, IpPermissions=[{
                "IpProtocol": "tcp", "FromPort": 22, "ToPort": 22,
                "IpRanges": [{"CidrIp": caller, "Description": "rodeo operator"}]}])
        return sg_id

    @staticmethod
    def _operator_of(lab: list[dict[str, Any]]) -> dict[str, Any] | None:
        for inst in lab:
            if _tag(inst, TAG_ROLE) == ROLE_OPERATOR and inst["State"]["Name"] not in (
                    "shutting-down", "terminated"):
                return inst
        return None

    def provision_operator(
        self,
        config: dict[str, Any],
        *,
        workshop: str,
        ssh_user: str,
        instance_type: str | None = None,
        wait_ssh: bool = True,
        ssh_timeout: float = 600.0,
    ) -> ProvisionedHost:
        """Create or reuse the workshop's operator host.

        A small instance in the workshop's subnet that runs fleet commands so
        they do not depend on the laptop. Like the portal: its own SG, no
        nested virtualisation, the dead-man switch, and only the lab's public
        key through cloud-init. The lab's private key reaches it later, with
        ``rodeo fleet operator push``."""
        self._validate_for_operator(config)
        ec2 = self._client(config)
        cfg = dict(config)
        cfg["ami"] = self.resolve_ami(ec2, cfg)
        lab_key, mine = self._lab_key(ec2, cfg, workshop)
        tags_identity = self.identity_tags(cfg, lab_key)
        identity = str(lab_key.private)
        vpc_id = self._vpc_id_for_subnet(ec2, str(cfg["subnet_id"]))
        sg_id = self._ensure_operator_sg(ec2, vpc_id=vpc_id, workshop=workshop,
                                         identity=tags_identity)
        inst = self._operator_of(mine)
        action = "reuse"
        if inst is None:
            op_cfg = {
                **cfg,
                "key_name": lab_key.key_name,
                "public_key": lab_key.public.read_text(),
                "instance_type": instance_type or DEFAULT_OPERATOR_INSTANCE_TYPE,
                "nested_virtualization": False,
                "volume_size_gib": 30,
                "security_group_ids": [sg_id],
                "labels": {},
            }
            kwargs = self._run_instances_kwargs(
                op_cfg, host_id=ROLE_OPERATOR, workshop=workshop, ssh_user=ssh_user,
                extra_labels={TAG_ROLE: ROLE_OPERATOR},
                identity=tags_identity,
            )
            inst = ec2.run_instances(**kwargs)["Instances"][0]
            self._ledger_launch(cfg, inst, kwargs)
            self._arm_ttl_alarm(cfg, inst, kwargs)
            action = "create"
        elif inst["State"]["Name"] in ("stopped", "stopping"):
            ec2.start_instances(InstanceIds=[inst["InstanceId"]])
        inst = self._wait_running(ec2, inst["InstanceId"], timeout=float(cfg.get("wait_timeout") or 600))
        ip = str(inst.get("PublicIpAddress") or "")
        if action == "create":
            forget_host_key(workshop, ip)
        labels = {"provider": "aws", "provision_action": action}
        expiry_tag = _tag(inst, deadman.TAG_EXPIRES_AT)
        if expiry_tag:
            labels["expires_at"] = expiry_tag
        host = ProvisionedHost(id=ROLE_OPERATOR, ssh=ip, public_ip=ip, labels=labels,
                               provider_id=inst["InstanceId"])
        if wait_ssh:
            spec = ProvisionSpec(workshop=workshop, host_ids=[ROLE_OPERATOR], ssh_user=ssh_user,
                                 identity_file=identity)
            self._wait_ssh(spec, host, timeout=ssh_timeout)
        return host

    def deprovision_operator(self, config: dict[str, Any], *, workshop: str) -> list[DeprovisionResult]:
        """Terminate the operator host, then delete its SG once its ENI is gone."""
        self._validate_for_operator(config)
        ec2 = self._client(config)
        key = load_lab_ssh_key(workshop)
        if key is None:
            raise ConfigError(
                f"lab {workshop!r} has no SSH key on this machine, so rodeo cannot tell "
                "which operator host is yours. Use `rodeo cloud ls` and `rodeo cloud destroy "
                "<deployment>`."
            )
        tags_identity = self.identity_tags(config, key)  # first: it loads the owner _mine checks
        lab = self._mine(ec2, workshop, key)
        inst = self._operator_of(lab)
        results: list[DeprovisionResult] = []
        if inst is not None:
            iid = inst["InstanceId"]
            ec2.terminate_instances(InstanceIds=[iid])
            states = self._confirm_terminating(ec2, [iid])
            self._ledger_terminate(config, [inst])
            self._drop_ttl_alarms(config, [iid])
            results.append(self._terminate_result(ROLE_OPERATOR, iid, states))
        else:
            results.append(DeprovisionResult(id=ROLE_OPERATOR, ok=True, detail="no operator host"))
        try:
            vpc_id = self._vpc_id_for_subnet(ec2, str(config["subnet_id"]))
            sg_id = self._find_managed_sg(
                ec2, vpc_id=vpc_id, identity=tags_identity, resource=OPERATOR_SG_RESOURCE
            )
        except Exception:  # noqa: BLE001 - cleanup never fails the teardown
            sg_id = None
        if sg_id:
            detail = "still attached - run `fleet operator down` again in a minute"
            for _ in range(24):
                try:
                    ec2.delete_security_group(GroupId=sg_id)
                    detail = "deleted"
                    break
                except Exception as exc:  # noqa: BLE001
                    code, _msg = _aws_error_parts(exc)
                    if code != "DependencyViolation":
                        detail = f"not deleted: {code or exc.__class__.__name__}"
                        break
                    self._sleep(10)
            results.append(DeprovisionResult(id=OPERATOR_SG_RESOURCE, ok=detail == "deleted",
                                             provider_id=sg_id, detail=detail))
        exclude = {inst["InstanceId"]} if inst is not None else set()
        if not self._mine(ec2, workshop, key, exclude=exclude) \
                and not self._mine_elsewhere(config, workshop, key, exclude=exclude):
            key_result = self._delete_lab_key(ec2, workshop, config)
            if key_result:
                results.append(key_result)
        return results

    def deprovision_portal(self, config: dict[str, Any], *, workshop: str) -> list[DeprovisionResult]:
        """Terminate the portal VM, then delete its SG once its ENI is gone."""
        self.validate(config)
        ec2 = self._client(config)
        self.owner(config)
        key = load_lab_ssh_key(workshop)
        if key is None:
            raise ConfigError(
                f"lab {workshop!r} has no SSH key on this machine, so rodeo cannot tell "
                "which portal is yours. Use `rodeo cloud ls` and `rodeo cloud destroy "
                "<deployment>`."
            )
        lab = self._mine(ec2, workshop, key)
        self._adopt(ec2, config, workshop, key, lab)
        tags_identity = self.identity_tags(config, key)
        results: list[DeprovisionResult] = []
        inst = self._portal_of(lab)
        if inst is not None:
            iid = inst["InstanceId"]
            ec2.terminate_instances(InstanceIds=[iid])
            states = self._confirm_terminating(ec2, [iid])
            self._ledger_terminate(config, [inst])
            self._drop_ttl_alarms(config, [iid])
            results.append(self._terminate_result(ROLE_PORTAL, iid, states))
        else:
            results.append(DeprovisionResult(id=ROLE_PORTAL, ok=True, detail="no portal instance"))
        try:
            vpc_id = self._vpc_id_for_subnet(ec2, str(config["subnet_id"]))
            sg_id = self._find_managed_sg(
                ec2, vpc_id=vpc_id, identity=tags_identity, resource=PORTAL_SG_RESOURCE
            )
        except Exception:  # noqa: BLE001 - cleanup never fails the teardown
            sg_id = None
        if sg_id:
            detail = "still attached - re-run deprovision in a minute"
            for attempt in range(12):
                try:
                    ec2.delete_security_group(GroupId=sg_id)
                    detail = "deleted"
                    break
                except Exception as exc:  # noqa: BLE001
                    code, _ = _aws_error_parts(exc)
                    if code != "DependencyViolation":
                        detail = f"cleanup skipped ({code or 'error'})"
                        break
                    if attempt < 11:
                        self._sleep(10)
            results.append(DeprovisionResult(id="portal-security-group", ok=True,
                                             provider_id=sg_id, detail=detail))
        exclude = {inst["InstanceId"]} if inst is not None else set()
        if not self._mine(ec2, workshop, key, exclude=exclude) \
                and not self._mine_elsewhere(config, workshop, key, exclude=exclude):
            key_result = self._delete_lab_key(ec2, workshop, config)
            if key_result:
                results.append(key_result)
        return results

    # ------------------------------------------------------------------ rodeo cloud (issue #175)
    def enabled_regions(self, config: dict[str, Any]) -> list[str]:
        """Every region this account can use (enabled by default or opted in)."""
        ec2 = self._client(config)
        resp = ec2.describe_regions(Filters=[
            {"Name": "opt-in-status", "Values": ["opt-in-not-required", "opted-in"]},
        ])
        return sorted(str(r["RegionName"]) for r in resp.get("Regions") or [])

    def list_deployments(self, config: dict[str, Any]) -> list[dict[str, Any]]:
        """Every live rodeo instance in the region, grouped by deployment.

        Instances from before issue #175 have no deployment id: they are grouped
        by lab name + key pair and flagged ``legacy``."""
        ec2 = self._client(config)
        groups: dict[str, dict[str, Any]] = {}
        for inst in self._live_instances(ec2, [
            {"Name": f"tag:{TAG_MANAGED_BY}", "Values": [TAG_MANAGED_BY_VALUE]},
        ]):
            tags = _tags(inst)
            dep = tags.get(TAG_DEPLOYMENT) or ""
            gid = dep or f"legacy:{tags.get(TAG_WORKSHOP, '')}:{inst.get('KeyName') or ''}"
            row = groups.setdefault(gid, {
                "deployment": dep,
                "legacy": not dep,
                "workshop": tags.get(TAG_WORKSHOP, ""),
                "owner": tags.get(TAG_OWNER, ""),
                "key_name": str(inst.get("KeyName") or ""),
                "hosts": [],
                "instances": [],
                "states": [],
                "machines": [],
                "launched": "",
                "expires": "",
            })
            row["hosts"].append(tags.get(TAG_HOST_ID) or inst["InstanceId"])
            row["instances"].append(inst["InstanceId"])
            row["states"].append(str((inst.get("State") or {}).get("Name") or ""))
            launched = inst.get("LaunchTime") or ""
            row["machines"].append({
                "type": str(inst.get("InstanceType") or ""),
                "platform": str(inst.get("PlatformDetails") or ""),
                "state": row["states"][-1],
                "launched": launched,
                "public_ipv4": bool(inst.get("PublicIpAddress")),
                "volume_ids": [str(b["Ebs"]["VolumeId"]) for b in inst.get("BlockDeviceMappings") or []
                               if (b.get("Ebs") or {}).get("VolumeId")],
            })
            if launched and (not row["launched"] or launched < row["launched"]):
                row["launched"] = launched
            expires = tags.get(deadman.TAG_EXPIRES_AT, "")
            if expires and (not row["expires"] or expires > row["expires"]):
                row["expires"] = expires
        sizes = self._volume_sizes(ec2, [v for g in groups.values() for m in g["machines"]
                                         for v in m["volume_ids"]])
        for g in groups.values():
            for m in g["machines"]:
                ids = m.pop("volume_ids")
                m["volumes"] = ([sizes[v] for v in ids]
                                if sizes is not None and all(v in sizes for v in ids) else None)
        return sorted(groups.values(), key=lambda r: (r["workshop"], r["deployment"]))

    @staticmethod
    def _volume_sizes(ec2: Any, ids: list[str]) -> dict[str, dict[str, Any]] | None:
        """{volume id: {"type", "gib"}} for the cost estimate (#423); None if unreadable."""
        out: dict[str, dict[str, Any]] = {}
        try:
            for i in range(0, len(ids), 200):
                for v in ec2.describe_volumes(VolumeIds=ids[i:i + 200]).get("Volumes") or []:
                    out[str(v["VolumeId"])] = {"type": str(v.get("VolumeType") or ""),
                                               "gib": int(v.get("Size") or 0)}
        except Exception:  # noqa: BLE001 - no permission or a volume just went: no estimate
            return None
        return out

    def deployment_owners(self, config: dict[str, Any], deployment: str) -> set[str]:
        """Owner tags on anything of ``deployment`` in ``config['region']``
        (instances, security groups, key pairs). Empty: nothing there."""
        ec2 = self._client(config)
        dep_filter = [
            {"Name": f"tag:{TAG_MANAGED_BY}", "Values": [TAG_MANAGED_BY_VALUE]},
            {"Name": f"tag:{TAG_DEPLOYMENT}", "Values": [deployment]},
        ]
        insts = self._live_instances(ec2, dep_filter)
        sgs = ec2.describe_security_groups(Filters=dep_filter).get("SecurityGroups") or []
        try:
            pairs = ec2.describe_key_pairs(Filters=dep_filter).get("KeyPairs") or []
        except Exception:  # noqa: BLE001
            pairs = []
        return {_tags(r).get(TAG_OWNER, "") for r in [*insts, *sgs, *pairs]}

    def destroy_deployment(
        self, config: dict[str, Any], deployment: str, *, allow_foreign: bool = False,
    ) -> list[DeprovisionResult]:
        """Terminate every instance of one deployment, then its security groups
        and key pair. Refuses a deployment owned by someone else unless
        ``allow_foreign`` (the CLI asks for the owner to be typed first)."""
        ec2 = self._client(config)
        owner = self.owner(config)
        insts = self._live_instances(ec2, [
            {"Name": f"tag:{TAG_MANAGED_BY}", "Values": [TAG_MANAGED_BY_VALUE]},
            {"Name": f"tag:{TAG_DEPLOYMENT}", "Values": [deployment]},
        ])
        if any(is_protected(_tags(i)) for i in insts):
            raise ConfigError(f"deployment {deployment} has a protected host, nothing removed: "
                              "run `rodeo unprotect --cloud` in its lab first")
        dep_filter = [
            {"Name": f"tag:{TAG_MANAGED_BY}", "Values": [TAG_MANAGED_BY_VALUE]},
            {"Name": f"tag:{TAG_DEPLOYMENT}", "Values": [deployment]},
        ]
        sgs = ec2.describe_security_groups(Filters=dep_filter).get("SecurityGroups") or []
        try:
            pairs = ec2.describe_key_pairs(Filters=dep_filter).get("KeyPairs") or []
        except Exception:  # noqa: BLE001 — a missing pair is not an error here
            pairs = []
        owners = {_tags(r).get(TAG_OWNER, "") for r in [*insts, *sgs, *pairs]}
        if not owners:
            return [DeprovisionResult(id=deployment, ok=True, detail="nothing found")]
        foreign = sorted(o for o in owners if o != owner)
        if foreign and not allow_foreign:
            raise ConfigError(
                f"deployment {deployment} belongs to {', '.join(foreign)}, not to you "
                f"({owner}). Pass --not-mine to remove it anyway."
            )
        results: list[DeprovisionResult] = []
        if insts:
            ids = [i["InstanceId"] for i in insts]
            ec2.terminate_instances(InstanceIds=ids)
            states = self._confirm_terminating(ec2, ids)
            self._ledger_terminate(config, insts)
            self._drop_ttl_alarms(config, ids)
            results += [
                self._terminate_result(_tag(i, TAG_HOST_ID) or i["InstanceId"], i["InstanceId"], states)
                for i in insts
            ]
        for sg in sgs:
            results.append(self._delete_sg_retrying(ec2, str(sg["GroupId"])))
        for pair in pairs:
            name = str(pair.get("KeyName") or "")
            ok = delete_ec2_key_pair(ec2, name)
            results.append(DeprovisionResult(
                id="key-pair", ok=True, provider_id=name,
                detail="deleted" if ok else "delete failed - re-run to retry",
            ))
        return results

    def orphans(self, config: dict[str, Any], *, grace_hours: float = ORPHAN_GRACE_HOURS,
                now: float | None = None) -> list[dict[str, Any]]:
        """Your rodeo security groups and key pairs whose deployment has no
        instance left (a dead-man switch terminates instances, nothing else).

        Only resources tagged ``ManagedBy=rodeo`` with a deployment id and your
        ``rodeo-owner``. A deployment with any instance not terminated (anyone's)
        is kept, and so is anything younger than ``grace_hours``, so a deploy
        that is still launching is never touched. Untagged key pairs and groups
        (made by hand, or by rodeo before deployment ids) are never listed.
        """
        ec2 = self._client(config)
        owner = self.owner(config)
        now = time.time() if now is None else now
        cutoff = now - grace_hours * 3600
        # Any instance that carries a deployment id keeps it, whatever its other
        # tags, until it is terminated (one shutting down still holds its group).
        live: set[str | None] = set()
        for page in ec2.get_paginator("describe_instances").paginate(Filters=[
            {"Name": "tag-key", "Values": [TAG_DEPLOYMENT]},
            {"Name": "instance-state-name", "Values": [*LIVE_STATES, "shutting-down"]},
        ]):
            live |= {_tags(i).get(TAG_DEPLOYMENT) for res in page.get("Reservations") or []
                     for i in res.get("Instances") or []}
        mine = [
            {"Name": f"tag:{TAG_MANAGED_BY}", "Values": [TAG_MANAGED_BY_VALUE]},
            {"Name": f"tag:{TAG_OWNER}", "Values": [owner]},
        ]
        rows: dict[str, dict[str, Any]] = {}

        def row(tags: dict[str, str]) -> dict[str, Any]:
            dep = tags[TAG_DEPLOYMENT]
            return rows.setdefault(dep, {"deployment": dep, "workshop": tags.get(TAG_WORKSHOP, ""),
                                         "security_groups": [], "key_pairs": []})

        def old(stamp: Any) -> bool:
            if not stamp:
                return True  # made before rodeo stamped it: hours old at least
            if isinstance(stamp, str):
                try:
                    stamp = calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))
                except ValueError:
                    return False
            else:
                stamp = stamp.timestamp()
            return stamp <= cutoff

        for page in ec2.get_paginator("describe_security_groups").paginate(Filters=mine):
            for sg in page.get("SecurityGroups", []):
                tags = _tags(sg)
                if tags.get(TAG_DEPLOYMENT) and tags[TAG_DEPLOYMENT] not in live \
                        and old(tags.get(TAG_CREATED_AT)):
                    row(tags)["security_groups"].append(str(sg["GroupId"]))
        for pair in ec2.describe_key_pairs(Filters=mine).get("KeyPairs") or []:
            tags = _tags(pair)
            if tags.get(TAG_DEPLOYMENT) and tags[TAG_DEPLOYMENT] not in live \
                    and old(pair.get("CreateTime")):
                row(tags)["key_pairs"].append(str(pair["KeyName"]))
        return sorted(rows.values(), key=lambda r: (r["workshop"], r["deployment"]))

    def expired(self, config: dict[str, Any], *, grace_minutes: float = EXPIRED_GRACE_MINUTES,
                now: float | None = None) -> list[dict[str, str]]:
        """Your rodeo instances still alive more than ``grace_minutes`` after
        their dead-man expiry (``rodeo-expires-at``).

        The guest timer should have powered them off; one that hung, failed its
        boot script or had the timer stopped keeps billing. Only instances tagged
        ``ManagedBy=rodeo`` with your ``rodeo-owner``. ``never`` (no switch) and
        an unreadable expiry are never listed.
        """
        ec2 = self._client(config)
        cutoff = (time.time() if now is None else now) - grace_minutes * 60
        rows: list[dict[str, str]] = []
        for page in ec2.get_paginator("describe_instances").paginate(Filters=[
            {"Name": f"tag:{TAG_MANAGED_BY}", "Values": [TAG_MANAGED_BY_VALUE]},
            {"Name": f"tag:{TAG_OWNER}", "Values": [self.owner(config)]},
            {"Name": "instance-state-name", "Values": LIVE_STATES},
        ]):
            for res in page.get("Reservations") or []:
                for inst in res.get("Instances") or []:
                    tags = _tags(inst)
                    stamp = tags.get(deadman.TAG_EXPIRES_AT, "")
                    try:
                        when = calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))
                    except ValueError:
                        continue  # "never", missing or garbled: not ours to judge
                    if when <= cutoff:
                        rows.append({"instance": str(inst["InstanceId"]), "expires_at": stamp,
                                     "workshop": tags.get(TAG_WORKSHOP, ""),
                                     "deployment": tags.get(TAG_DEPLOYMENT, "")})
        return sorted(rows, key=lambda r: (r["workshop"], r["instance"]))

    def terminate_expired(self, config: dict[str, Any], *,
                          grace_minutes: float = EXPIRED_GRACE_MINUTES,
                          dry_run: bool = False) -> list[DeprovisionResult]:
        """Terminate what ``expired`` lists: the backstop for a dead-man switch
        that did not fire. Their groups and keys go on a later prune."""
        rows = self.expired(config, grace_minutes=grace_minutes)
        if not rows:
            return []
        if dry_run:
            return [DeprovisionResult(
                id="instance", ok=True, provider_id=r["instance"],
                detail=f"would terminate: expired {r['expires_at']} ({r['workshop']} {r['deployment']})",
            ) for r in rows]
        ec2 = self._client(config)
        ids = [r["instance"] for r in rows]
        ec2.terminate_instances(InstanceIds=ids)
        states = self._confirm_terminating(ec2, ids)
        self._ledger_terminate(config, [
            {"InstanceId": r["instance"],
             "Tags": [{"Key": TAG_WORKSHOP, "Value": r["workshop"]},
                      {"Key": TAG_DEPLOYMENT, "Value": r["deployment"]},
                      {"Key": TAG_OWNER, "Value": self.owner(config)},
                      {"Key": deadman.TAG_EXPIRES_AT, "Value": r["expires_at"]}]}
            for r in rows])
        self._drop_ttl_alarms(config, ids)
        out: list[DeprovisionResult] = []
        for r in rows:
            base = self._terminate_result("instance", r["instance"], states)
            stamp = f"expired {r['expires_at']} ({r['workshop']} {r['deployment']})"
            detail = f"{base.detail}: {stamp}" if base.detail else stamp
            out.append(DeprovisionResult(
                id=base.id, ok=base.ok, error=base.error,
                provider_id=base.provider_id, detail=detail,
            ))
        return out

    def prune_orphans(self, config: dict[str, Any], *, grace_hours: float = ORPHAN_GRACE_HOURS,
                      dry_run: bool = False) -> list[DeprovisionResult]:
        """Delete what ``orphans`` lists, and your TTL alarms whose instance is
        gone. Never terminates an instance."""
        ec2 = self._client(config)
        results: list[DeprovisionResult] = []
        for r in self.orphans(config, grace_hours=grace_hours):
            for sg_id in r["security_groups"]:
                if dry_run:
                    results.append(DeprovisionResult(id="security-group", ok=True, provider_id=sg_id,
                                                     detail=f"would delete ({r['workshop']} {r['deployment']})"))
                    continue
                try:
                    ec2.delete_security_group(GroupId=sg_id)
                    detail = f"deleted ({r['workshop']} {r['deployment']})"
                except Exception as exc:  # noqa: BLE001
                    code, _ = _aws_error_parts(exc)
                    detail = f"kept ({code or 'error'})"
                results.append(DeprovisionResult(id="security-group", ok=True, provider_id=sg_id,
                                                 detail=detail))
            for name in r["key_pairs"]:
                if dry_run:
                    detail = f"would delete ({r['workshop']} {r['deployment']})"
                else:
                    ok = delete_ec2_key_pair(ec2, name)
                    detail = f"deleted ({r['workshop']} {r['deployment']})" if ok else "delete failed"
                results.append(DeprovisionResult(id="key-pair", ok=True, provider_id=name, detail=detail))
        try:
            stale = self.stale_ttl_alarms(config)
            if stale and not dry_run:
                self._drop_ttl_alarms(config, [n[len(TTL_ALARM_PREFIX):] for n in stale])
        except Exception:  # noqa: BLE001 - alarms are a backstop; never fail a prune
            stale = []
        verb = "would delete" if dry_run else "deleted"
        results += [DeprovisionResult(id="ttl-alarm", ok=True, provider_id=n,
                                      detail=f"{verb} (its instance is gone)") for n in stale]
        failed: set[str] = set()
        try:
            held = self.stale_reservations(config)
            if held and not dry_run:
                failed = set(self.cancel_reservations(config, held))
        except Exception:  # noqa: BLE001 - they also expire on their own (RESERVATION_HOURS)
            held = []
        verb = "would cancel" if dry_run else "cancelled"
        # A failed cancel bills until the reservation ends: say so (#284).
        results += [
            DeprovisionResult(id="capacity-reservation", ok=False, provider_id=cr,
                              error=f"cancel failed; it ends on its own within {RESERVATION_HOURS} h")
            if cr in failed else
            DeprovisionResult(id="capacity-reservation", ok=True, provider_id=cr,
                              detail=f"{verb} (left by a placement run)")
            for cr in held
        ]
        try:
            results += self.prune_rodeo_vpc(config, grace_hours=grace_hours, dry_run=dry_run)
        except Exception:  # noqa: BLE001 - a VPC costs nothing; the next prune retries
            pass
        return results

    # ------------------------------------------------------------------ rodeo VPC
    def rodeo_vpc_subnets(self, config: dict[str, Any]) -> dict[str, str]:
        """az -> public subnet of this caller's rodeo VPC in ``config['region']``
        (empty when there is none)."""
        ec2 = self._client(config)
        vpc = self._rodeo_vpc(ec2, self.owner(config))
        if vpc is None:
            return {}
        subnets = ec2.describe_subnets(Filters=[{"Name": "vpc-id", "Values": [vpc]}]).get("Subnets") or []
        return {str(sn["AvailabilityZone"]): str(sn["SubnetId"]) for sn in subnets
                if sn.get("MapPublicIpOnLaunch") and _tags(sn).get(TAG_MANAGED_BY) == TAG_MANAGED_BY_VALUE}

    @staticmethod
    def _rodeo_vpc(ec2: Any, owner: str) -> str | None:
        vpcs = ec2.describe_vpcs(Filters=[
            {"Name": f"tag:{TAG_MANAGED_BY}", "Values": [TAG_MANAGED_BY_VALUE]},
            {"Name": f"tag:{TAG_RESOURCE}", "Values": [VPC_RESOURCE]},
            {"Name": f"tag:{TAG_OWNER}", "Values": [owner]},
        ]).get("Vpcs") or []
        return str(vpcs[0]["VpcId"]) if vpcs else None

    def ensure_rodeo_vpc(self, config: dict[str, Any], azs: list[str]) -> dict[str, str]:
        """A public VPC of this caller's in a region without a default VPC:
        an internet gateway, a default route and one public subnet per AZ in
        ``azs``. Reused by later deployments (VPCs cost nothing); `rodeo cloud
        prune` deletes it once no instance is left in it. Returns az -> subnet."""
        import ipaddress

        ec2 = self._client(config)
        owner = self.owner(config)
        tags = {TAG_MANAGED_BY: TAG_MANAGED_BY_VALUE, TAG_OWNER: owner, TAG_RESOURCE: VPC_RESOURCE,
                TAG_CREATED_AT: deadman.iso(datetime.now(timezone.utc)), "Name": "rodeo"}

        def spec(rtype: str) -> list[dict[str, Any]]:
            return [{"ResourceType": rtype, "Tags": _tag_list(tags)}]

        vpc = self._rodeo_vpc(ec2, owner)
        if vpc is None:
            vpc = str(ec2.create_vpc(CidrBlock=RODEO_VPC_CIDR, TagSpecifications=spec("vpc"))["Vpc"]["VpcId"])
            ec2.get_waiter("vpc_available").wait(VpcIds=[vpc])
            ec2.modify_vpc_attribute(VpcId=vpc, EnableDnsHostnames={"Value": True})
        else:
            # Prune keeps a VPC used recently: a run is about to launch into it.
            ec2.create_tags(Resources=[vpc], Tags=_tag_list({TAG_CREATED_AT: tags[TAG_CREATED_AT]}))
        igws = ec2.describe_internet_gateways(
            Filters=[{"Name": "attachment.vpc-id", "Values": [vpc]}]).get("InternetGateways") or []
        if igws:
            igw = str(igws[0]["InternetGatewayId"])
        else:
            igw = str(ec2.create_internet_gateway(
                TagSpecifications=spec("internet-gateway"))["InternetGateway"]["InternetGatewayId"])
            ec2.attach_internet_gateway(InternetGatewayId=igw, VpcId=vpc)
        main = ec2.describe_route_tables(Filters=[
            {"Name": "vpc-id", "Values": [vpc]}, {"Name": "association.main", "Values": ["true"]},
        ]).get("RouteTables") or []
        if main:
            rtb = main[0]
            if not any(r.get("DestinationCidrBlock") == "0.0.0.0/0" for r in rtb.get("Routes") or []):
                ec2.create_route(RouteTableId=str(rtb["RouteTableId"]), DestinationCidrBlock="0.0.0.0/0",
                                 GatewayId=igw)
        have = self.rodeo_vpc_subnets(config)
        existing = ec2.describe_subnets(Filters=[{"Name": "vpc-id", "Values": [vpc]}]).get("Subnets") or []
        used = {str(sn["CidrBlock"]) for sn in existing}
        blocks = (str(b) for b in ipaddress.ip_network(RODEO_VPC_CIDR).subnets(new_prefix=20))
        for az in azs:
            if az in have:
                continue
            cidr = next(b for b in blocks if b not in used)
            sid = str(ec2.create_subnet(VpcId=vpc, CidrBlock=cidr, AvailabilityZone=az,
                                        TagSpecifications=spec("subnet"))["Subnet"]["SubnetId"])
            ec2.modify_subnet_attribute(SubnetId=sid, MapPublicIpOnLaunch={"Value": True})
            have[az] = sid
        return {az: have[az] for az in azs if az in have}

    def prune_rodeo_vpc(self, config: dict[str, Any], *, grace_hours: float = ORPHAN_GRACE_HOURS,
                        dry_run: bool = False) -> list[DeprovisionResult]:
        """Delete this caller's rodeo VPC when nothing runs in it any more
        (no network interface at all) and it is older than the grace."""
        ec2 = self._client(config)
        vpc = self._rodeo_vpc(ec2, self.owner(config))
        if vpc is None:
            return []
        if ec2.describe_network_interfaces(
                Filters=[{"Name": "vpc-id", "Values": [vpc]}]).get("NetworkInterfaces"):
            return []
        try:
            if self.stale_reservations(config, grace_minutes=0):
                return []  # a placement run holds capacity here and may launch any moment
        except Exception:  # noqa: BLE001 - unknown: keep the VPC
            return []
        info = (ec2.describe_vpcs(VpcIds=[vpc]).get("Vpcs") or [{}])[0]
        created = _tags(info).get(TAG_CREATED_AT, "")
        try:
            age_ok = (datetime.now(timezone.utc) - datetime.fromisoformat(created.replace("Z", "+00:00"))
                      ).total_seconds() > grace_hours * 3600
        except ValueError:
            age_ok = True
        if not age_ok:
            return []
        if dry_run:
            return [DeprovisionResult(id="vpc", ok=True, provider_id=vpc, detail="would delete (empty)")]
        try:
            for sg in ec2.describe_security_groups(
                    Filters=[{"Name": "vpc-id", "Values": [vpc]}]).get("SecurityGroups") or []:
                if sg.get("GroupName") != "default":
                    ec2.delete_security_group(GroupId=sg["GroupId"])
            for sn in ec2.describe_subnets(Filters=[{"Name": "vpc-id", "Values": [vpc]}]).get("Subnets") or []:
                ec2.delete_subnet(SubnetId=sn["SubnetId"])
            for igw in ec2.describe_internet_gateways(
                    Filters=[{"Name": "attachment.vpc-id", "Values": [vpc]}]).get("InternetGateways") or []:
                ec2.detach_internet_gateway(InternetGatewayId=igw["InternetGatewayId"], VpcId=vpc)
                ec2.delete_internet_gateway(InternetGatewayId=igw["InternetGatewayId"])
            ec2.delete_vpc(VpcId=vpc)
            detail = "deleted (empty)"
        except Exception as exc:  # noqa: BLE001 - retried by the next prune
            code, _ = _aws_error_parts(exc)
            detail = f"kept ({code or 'error'})"
        return [DeprovisionResult(id="vpc", ok=True, provider_id=vpc, detail=detail)]

    # ------------------------------------------------------------------ capacity reservations
    def image_root_volume(self, config: dict[str, Any], ami: str) -> dict[str, Any] | None:
        """{"type", "gib"} of the root EBS volume ``ami`` launches with, or None."""
        images = self._client(config).describe_images(ImageIds=[ami]).get("Images") or []
        img = images[0] if images else {}
        for bdm in img.get("BlockDeviceMappings") or []:
            ebs = bdm.get("Ebs") or {}
            if bdm.get("DeviceName") == img.get("RootDeviceName") and ebs.get("VolumeSize"):
                return {"type": str(ebs.get("VolumeType") or "gp2"), "gib": int(ebs["VolumeSize"])}
        return None

    def image_platform(self, config: dict[str, Any], ami: str) -> str:
        """The billing platform of ``ami`` (``SUSE Linux`` for the SLES PAYG
        default). A reservation only takes instances of its own platform."""
        images = self._client(config).describe_images(ImageIds=[ami]).get("Images") or []
        return str((images[0] if images else {}).get("PlatformDetails") or "Linux/UNIX")

    def reserve_capacity(
        self, config: dict[str, Any], *, az: str, instance_type: str, count: int,
        platform: str, workshop: str,
    ) -> str:
        """A targeted On-Demand Capacity Reservation in ``config['region']``.

        Targeted: only instances that name it use it, so it never absorbs
        anyone else's launch. It ends on its own after RESERVATION_HOURS, and
        `rodeo cloud prune` cancels one left behind sooner. Raises the AWS
        error (``InsufficientInstanceCapacity``, ``InstanceLimitExceeded``)."""
        import datetime as _dt

        tags = {TAG_MANAGED_BY: TAG_MANAGED_BY_VALUE, TAG_OWNER: self.owner(config),
                TAG_WORKSHOP: workshop, TAG_RESOURCE: RESERVATION_RESOURCE,
                TAG_CREATED_AT: deadman.iso(_dt.datetime.now(_dt.timezone.utc))}
        resp = self._client(config).create_capacity_reservation(
            InstanceType=instance_type,
            InstancePlatform=platform,
            AvailabilityZone=az,
            InstanceCount=count,
            InstanceMatchCriteria="targeted",
            EndDateType="limited",
            EndDate=_dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(hours=RESERVATION_HOURS),
            TagSpecifications=[{"ResourceType": "capacity-reservation", "Tags": _tag_list(tags)}],
        )
        return str(resp["CapacityReservation"]["CapacityReservationId"])

    def cancel_reservations(self, config: dict[str, Any], ids: list[str]) -> list[str]:
        """Cancel ``ids`` in ``config['region']``; returns the ones that failed.
        Instances already running in them keep running as plain on-demand."""
        ec2 = self._client(config)
        failed = []
        for cr in ids:
            try:
                ec2.cancel_capacity_reservation(CapacityReservationId=cr)
            except Exception as exc:  # noqa: BLE001
                code, _ = _aws_error_parts(exc)
                if code not in ("InvalidCapacityReservationId.NotFound",):
                    failed.append(cr)
        return failed

    def stale_reservations(self, config: dict[str, Any], *,
                           grace_minutes: float = RESERVATION_GRACE_MINUTES) -> list[str]:
        """This caller's rodeo reservations still open after ``grace_minutes``:
        a placement run that crashed between reserving and launching."""
        ec2 = self._client(config)
        owner = self.owner(config)
        cutoff = time.time() - grace_minutes * 60
        out = []
        resp = ec2.describe_capacity_reservations(Filters=[
            {"Name": "state", "Values": ["active", "pending"]},
            {"Name": f"tag:{TAG_MANAGED_BY}", "Values": [TAG_MANAGED_BY_VALUE]},
            {"Name": f"tag:{TAG_OWNER}", "Values": [owner]},
        ])
        for cr in resp.get("CapacityReservations") or []:
            tags = _tags(cr)
            if tags.get(TAG_RESOURCE) != RESERVATION_RESOURCE:
                continue
            created = cr.get("CreateDate")
            stamp = created.timestamp() if hasattr(created, "timestamp") else 0.0
            if stamp and stamp > cutoff:
                continue
            out.append(str(cr["CapacityReservationId"]))
        return out

    def _delete_sg_retrying(
        self,
        ec2: Any,
        sg_id: str,
        attempts: int = 12,
        still_attached: str = "still attached - re-run in a minute",
    ) -> DeprovisionResult:
        detail = still_attached
        for attempt in range(attempts):
            try:
                ec2.delete_security_group(GroupId=sg_id)
                detail = "deleted"
                break
            except Exception as exc:  # noqa: BLE001
                code, _ = _aws_error_parts(exc)
                if code != "DependencyViolation":
                    detail = f"cleanup skipped ({code or 'error'})"
                    break
                if attempt < attempts - 1:
                    self._sleep(10)
        return DeprovisionResult(id="security-group", ok=True, provider_id=sg_id, detail=detail)
