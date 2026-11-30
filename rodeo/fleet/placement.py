"""Multi-region placement for AWS fleets: where each lab goes, decided at deploy time.

``provider.placement: auto`` spreads a workshop's lab hosts over the regions of
one geo group (``emea``, ``apac``, ``americas``), nearest region first, without
taking more than ``provider.region_share`` (default 80%) of any region's free
vCPU quota, and evenly over the availability zones inside a region.

AWS has no API for free on-demand capacity: it is only known by trying. So the
plan is checked by reserving it first (targeted On-Demand Capacity
Reservations). A zone that has no room is dropped and its labs are planned
again elsewhere. Only when every lab has reserved capacity does provisioning
launch into the reservations, which are then cancelled (the instances keep
running as plain on-demand). If the group cannot hold the workshop, every
reservation is cancelled and nothing is launched.

The portal and the operator host stay in the home region (``provider.region``).
"""
from __future__ import annotations

import math
import socket
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

from ..config import ConfigError

GEO_GROUPS: dict[str, tuple[str, ...]] = {
    "emea": ("eu-", "me-", "il-", "af-"),
    "apac": ("ap-",),
    "americas": ("us-", "ca-", "sa-", "mx-"),
}
DEFAULT_REGION_SHARE = 0.8
QUOTA_CODE = "L-1216C47A"  # Running On-Demand Standard (A, C, D, H, I, M, R, T, Z) instances, vCPUs
MAX_ROUNDS = 8

# Instance types tried, in order, where the profile's type is not offered or has
# no room. Same vCPU count and at least the same memory and local NVMe.
# i7i.8xlarge has its NVMe as two devices: the kvm_host role joins them.
FALLBACK_TYPES: dict[str, tuple[str, ...]] = {
    "m8id.8xlarge": ("i7i.8xlarge",),
    "m8id.4xlarge": ("i7i.4xlarge",),
}


class PlacementError(ConfigError):
    """The geo group cannot hold the workshop."""


def geo_of(region: str) -> str | None:
    for geo, prefixes in GEO_GROUPS.items():
        if region.startswith(prefixes):
            return geo
    return None


def regions_in_geo(geo: str, enabled: list[str]) -> list[str]:
    if geo not in GEO_GROUPS:
        raise ConfigError(f"unknown geo {geo!r}: use one of {', '.join(GEO_GROUPS)}")
    return [r for r in enabled if geo_of(r) == geo]


def probe_latency(regions: list[str], *, tries: int = 3, timeout: float = 2.0,
                  connect: Callable[..., Any] = socket.create_connection) -> dict[str, float]:
    """Median TCP connect time (ms) from this machine to each region's EC2
    endpoint. Unreachable regions get ``inf``. A rough but real measure of
    which regions are near the person deploying."""

    def one(region: str) -> tuple[str, float]:
        samples = []
        for _ in range(tries):
            start = time.monotonic()
            try:
                connect((f"ec2.{region}.amazonaws.com", 443), timeout=timeout).close()
            except OSError:
                continue
            samples.append((time.monotonic() - start) * 1000)
        return region, statistics.median(samples) if samples else math.inf

    with ThreadPoolExecutor(max_workers=min(len(regions), 16) or 1) as pool:
        return dict(pool.map(one, regions))


@dataclass
class RegionView:
    """What one region offers this run, read from the caller's account."""

    region: str
    latency_ms: float = math.inf
    quota: int = 0
    used_vcpus: int = 0
    subnets: dict[str, str] = field(default_factory=dict)  # az -> public subnet
    offered: dict[str, list[str]] = field(default_factory=dict)  # instance type -> azs
    note: str = ""
    taken_vcpus: int = 0  # reserved by this run: the share is of the free quota at the start
    taken_labs: int = 0
    needs_vpc: bool = False  # no usable VPC yet: rodeo creates its own if labs land here

    @property
    def free_vcpus(self) -> int:
        return max(self.quota - self.used_vcpus, 0)


@dataclass
class Slot:
    region: str
    az: str
    subnet_id: str
    instance_type: str
    count: int
    reservation_id: str = ""


def discover(region: str, types: list[str], *, ec2: Any, quotas: Any,
             rodeo_subnets: dict[str, str] | None = None) -> RegionView:
    """Quota, vCPUs in use (running instances and open reservations), public
    subnets per AZ and which AZs offer ``types``. Read-only."""
    from .preflight import _running_types, _vcpus, quota_bucket

    view = RegionView(region)
    try:
        view.quota = int(quotas.get_service_quota(ServiceCode="ec2", QuotaCode=QUOTA_CODE)["Quota"]["Value"])
    except Exception as exc:  # noqa: BLE001 - a region we cannot size is not used
        view.note = f"quota unreadable ({exc.__class__.__name__})"
        return view
    running = [t for t in _running_types(ec2) if quota_bucket(t) == "standard"]
    reserved: list[str] = []
    for cr in ec2.describe_capacity_reservations(
            Filters=[{"Name": "state", "Values": ["active", "pending"]}]).get("CapacityReservations") or []:
        if quota_bucket(str(cr["InstanceType"])) == "standard":
            reserved += [str(cr["InstanceType"])] * int(cr.get("AvailableInstanceCount") or 0)
    sizes = _vcpus(ec2, set(running) | set(reserved)) if (running or reserved) else {}
    view.used_vcpus = sum(sizes[t] for t in running + reserved)
    vpcs = ec2.describe_vpcs(Filters=[{"Name": "is-default", "Values": ["true"]}]).get("Vpcs") or []
    if vpcs:
        for sn in ec2.describe_subnets(Filters=[
                {"Name": "vpc-id", "Values": [str(vpcs[0]["VpcId"])]},
                {"Name": "default-for-az", "Values": ["true"]}]).get("Subnets") or []:
            if sn.get("MapPublicIpOnLaunch"):
                view.subnets[str(sn["AvailabilityZone"])] = str(sn["SubnetId"])
    if not view.subnets:
        # No default VPC: the caller's rodeo VPC, planned on every AZ (a subnet
        # missing in an AZ, or the whole VPC, is created only if labs land there).
        view.subnets = dict(rodeo_subnets or {})
        for z in ec2.describe_availability_zones(Filters=[
                {"Name": "zone-type", "Values": ["availability-zone"]},
                {"Name": "state", "Values": ["available"]}]).get("AvailabilityZones") or []:
            view.subnets.setdefault(str(z["ZoneName"]), "")
        if not rodeo_subnets:
            view.needs_vpc = True
            view.note = "no default VPC: rodeo creates its own if labs land here"
    for o in ec2.describe_instance_type_offerings(
            LocationType="availability-zone",
            Filters=[{"Name": "instance-type", "Values": list(types)}]).get("InstanceTypeOfferings") or []:
        view.offered.setdefault(str(o["InstanceType"]), []).append(str(o["Location"]))
    for azs in view.offered.values():
        azs.sort()
    return view


def allocate(count: int, views: list[RegionView], types: list[str], vcpus: dict[str, int], *,
             share: float = DEFAULT_REGION_SHARE, per_region_max: int | None = None,
             exhausted: set[tuple[str, str, str]] | None = None) -> tuple[list[Slot], int]:
    """Spread ``count`` labs. The profile's type first, in every region of the
    geo (nearest first), before any fallback type anywhere: m8id costs less
    than i7i, so a farther m8id region beats a nearer i7i one. Each region
    gives up to ``share`` of its free vCPUs (and ``per_region_max`` labs),
    evenly over its AZs that offer the type. Returns the slots and how many
    labs did not fit."""
    exhausted = exhausted or set()
    left = count
    used = {v.region: v.taken_vcpus for v in views}
    labs = {v.region: v.taken_labs for v in views}
    found: dict[tuple[str, str, str], Slot] = {}
    for tier in types:
        for view in views:
            if left <= 0:
                break
            azs = [az for az in sorted(view.subnets)
                   if az in view.offered.get(tier, []) and (view.region, az, tier) not in exhausted]
            if not azs:
                continue
            room = max(int(view.free_vcpus * share) - used[view.region], 0) // vcpus[tier]
            if per_region_max is not None:
                room = min(room, per_region_max - labs[view.region])
            take = min(room, left)
            if take <= 0:
                continue
            base, extra = divmod(take, len(azs))
            for i, az in enumerate(azs):
                n = base + (1 if i < extra else 0)
                if n:
                    key = (view.region, az, tier)
                    if key in found:
                        found[key].count += n
                    else:
                        found[key] = Slot(view.region, az, view.subnets[az], tier, n)
            used[view.region] += take * vcpus[tier]
            labs[view.region] += take
            left -= take
    return list(found.values()), left


def capacity_table(views: list[RegionView], types: list[str], vcpus: dict[str, int],
                   share: float) -> str:
    rows = []
    for v in views:
        if not v.subnets:
            rows.append(f"  {v.region}: skipped ({v.note or 'no subnets'})")
            continue
        parts = []
        for t in types:
            azs = [az for az in v.subnets if az in v.offered.get(t, [])]
            if azs:
                parts.append(f"{int(v.free_vcpus * share) // vcpus[t]} x {t} ({len(azs)} AZs)")
        if not parts:
            rows.append(f"  {v.region}: none of {', '.join(types)} offered")
            continue
        vpc = ", rodeo VPC to create" if v.needs_vpc else ""
        rows.append(f"  {v.region}: {' or '.join(parts)}; {v.free_vcpus} of {v.quota} vCPU free, "
                    f"{v.latency_ms:.0f} ms{vpc}")
    return "\n".join(rows)


# AWS errors that mean "this AZ has no room for this type now".
_NO_ROOM = ("InsufficientInstanceCapacity", "InsufficientCapacity", "Unsupported",
            "InsufficientHostCapacity", "ReservationCapacityExceeded")


def reserve_plan(count: int, views: list[RegionView], types: list[str], vcpus: dict[str, int], *,
                 reserve: Callable[[Slot, int], str], cancel: Callable[[list[Slot]], None],
                 share: float = DEFAULT_REGION_SHARE, per_region_max: int | None = None,
                 echo: Callable[[str], None] = lambda _m: None) -> list[Slot]:
    """Reserve capacity for ``count`` labs, re-planning around zones without room.

    ``reserve(slot, n)`` creates a reservation for ``n`` instances of the slot and
    returns its id, or raises (the AWS error code in ``exc.response``). A slot
    that fails is retried at half its size before its zone is dropped. On
    failure every reservation made is cancelled and PlacementError raised."""

    import threading

    held: list[Slot] = []
    lock = threading.Lock()
    try:
        return _reserve_rounds(count, views, types, vcpus, reserve=reserve, cancel=cancel, share=share,
                               per_region_max=per_region_max, echo=echo, held=held, lock=lock)
    except BaseException:
        # Ctrl-C or an unexpected AWS error: nothing reserved may outlive the run.
        with lock:
            cancel(list(held))
        raise


def _reserve_rounds(count: int, views: list[RegionView], types: list[str], vcpus: dict[str, int], *,
                    reserve: Callable[[Slot, int], str], cancel: Callable[[list[Slot]], None],
                    share: float, per_region_max: int | None, echo: Callable[[str], None],
                    held: list[Slot], lock: Any) -> list[Slot]:
    from ..providers.aws import _aws_error_parts

    exhausted: set[tuple[str, str, str]] = set()
    by_region = {v.region: v for v in views}
    left = count
    for _ in range(MAX_ROUNDS):
        plan, _short = allocate(left, views, types, vcpus, share=share, per_region_max=per_region_max,
                               exhausted=exhausted)
        if not plan:
            break

        def attempt(slot: Slot) -> tuple[list[Slot], BaseException | None]:
            """Reservations for as much of ``slot`` as the zone takes: on no room,
            halve the request and keep going with what is left."""
            got: list[Slot] = []
            want, n = slot.count, slot.count
            try:
                while want > 0 and n >= 1:
                    n = min(n, want)
                    try:
                        rid = reserve(slot, n)
                    except Exception as exc:  # noqa: BLE001
                        code, msg = _aws_error_parts(exc)
                        if code == "InstanceLimitExceeded":
                            by_region[slot.region].quota = 0  # our quota math was off: leave the region
                            echo(f"  {slot.region}: quota reached ({msg[:120]})")
                            break
                        if code not in _NO_ROOM:
                            raise
                        n //= 2
                        continue
                    made = Slot(slot.region, slot.az, slot.subnet_id, slot.instance_type, n, rid)
                    with lock:  # recorded at once: an interrupt must still cancel it
                        held.append(made)
                    got.append(made)
                    want -= n
            except Exception as exc:  # noqa: BLE001 - reported after what was reserved is recorded
                return got, exc
            return got, None

        with ThreadPoolExecutor(max_workers=min(len(plan), 16)) as pool:
            outcomes = list(pool.map(attempt, plan))
        failure = None
        for slot, (got, exc) in zip(plan, outcomes):
            failure = failure or exc
            reserved = sum(g.count for g in got)
            left -= reserved
            by_region[slot.region].taken_vcpus += reserved * vcpus[slot.instance_type]
            by_region[slot.region].taken_labs += reserved
            if reserved < slot.count:
                exhausted.add((slot.region, slot.az, slot.instance_type))
                echo(f"  {slot.region} {slot.az} {slot.instance_type}: room for {reserved} of {slot.count}")
        if failure is not None:
            raise failure
        if left <= 0:
            return held
    fit = count - left
    raise PlacementError(
        f"the {geo_of(views[0].region) if views else '?'} regions have room for {fit} of {count} labs "
        "right now. Ask AWS for more 'Running On-Demand Standard instances' vCPUs (Service Quotas, "
        f"{QUOTA_CODE}) in these regions, deploy fewer labs, or allow other regions "
        "(--allow-other-geo).")


@dataclass
class PlacementPlan:
    home: str
    geo: str
    slots: list[Slot]

    def provider_placement(self, host_ids: list[str]) -> list[dict[str, Any]]:
        """``provider.placement`` entries assigning ``host_ids`` to the slots, in order."""
        out, it = [], iter(host_ids)
        for s in self.slots:
            hosts = [next(it) for _ in range(s.count)]
            out.append({"region": s.region, "subnet_id": s.subnet_id, "instance_type": s.instance_type,
                        "capacity_reservation_id": s.reservation_id, "hosts": hosts})
        return out


def plan_regions(provider_cfg: dict[str, Any], *, aws: Any, allow_other_geo: bool = False,
                 latency: Callable[[list[str]], dict[str, float]] = probe_latency,
                 quotas_for: Callable[[str], Any] | None = None) -> tuple[str, list[RegionView]]:
    """(geo, region views ordered nearest first) for ``provider_cfg``.

    The geo is ``provider.geo`` or the one nearest this machine; the home
    region (``provider.region``) is always first when it belongs to the geo."""
    enabled = aws.enabled_regions(provider_cfg)
    lat = latency(enabled)
    geo = str(provider_cfg.get("geo") or "") or geo_of(min(lat, key=lat.get)) or "emea"
    regions = enabled if allow_other_geo else regions_in_geo(geo, enabled)
    home = str(provider_cfg.get("region") or "")
    regions = sorted(regions, key=lambda r: (r != home, lat.get(r, math.inf)))
    if quotas_for is None:
        import boto3

        def quotas_for(region: str) -> Any:
            return boto3.client("service-quotas", region_name=region)

    types = candidate_types(str(provider_cfg["instance_type"]), provider_cfg)

    # Clients up front, one at a time: creating boto3 clients from many threads
    # at once is not safe, and a failure there would silently drop a region.
    clients = {r: (aws._client({**provider_cfg, "region": r}), quotas_for(r)) for r in regions}

    def look(region: str) -> RegionView:
        try:
            rcfg = {**provider_cfg, "region": region}
            ec2, quotas = clients[region]
            v = discover(region, types, ec2=ec2, quotas=quotas,
                         rodeo_subnets=aws.rodeo_vpc_subnets(rcfg))
        except Exception as exc:  # noqa: BLE001 - one broken region must not stop the plan
            v = RegionView(region, note=f"unreadable ({exc.__class__.__name__})")
        v.latency_ms = lat.get(region, math.inf)
        return v

    with ThreadPoolExecutor(max_workers=min(len(regions), 16) or 1) as pool:
        views = list(pool.map(look, regions))
    return geo, views


def candidate_types(primary: str, provider_cfg: dict[str, Any]) -> list[str]:
    """The profile's type, then its fallbacks unless ``provider.fallback_types: false``
    (or an explicit list there)."""
    fb = provider_cfg.get("fallback_types")
    if fb is False:
        return [primary]
    extra = list(fb) if isinstance(fb, list) else list(FALLBACK_TYPES.get(primary, ()))
    return list(dict.fromkeys([primary, *extra]))


def cancel_slots(provider: Any, provider_cfg: dict[str, Any], slots: list[Slot]) -> list[str]:
    """Cancel the reservations of ``slots`` (grouped by region). Returns the ids
    that could not be cancelled: they end on their own after RESERVATION_HOURS
    and `rodeo cloud prune` retries them."""
    by_region: dict[str, list[str]] = {}
    for s in slots:
        if s.reservation_id:
            by_region.setdefault(s.region, []).append(s.reservation_id)
    failed: list[str] = []
    for region, ids in by_region.items():
        failed += provider.cancel_reservations({**provider_cfg, "region": region}, ids)
    return failed


def nearest_home_region(geo: str | None = None, *, aws: Any = None,
                        latency: Callable[[list[str]], dict[str, float]] = probe_latency) -> str:
    """The enabled region nearest this machine, inside ``geo`` when given."""
    from ..providers.aws import AwsHostProvider, default_region

    aws = aws or AwsHostProvider()
    enabled = aws.enabled_regions({"region": default_region()})
    pool = regions_in_geo(geo, enabled) if geo else enabled
    if not pool:
        raise ConfigError(f"no enabled AWS region in geo {geo!r} for this account")
    lat = latency(pool)
    return min(pool, key=lambda r: lat.get(r, math.inf))


def fill_vpc_subnets(provider: Any, provider_cfg: dict[str, Any], slots: list[Slot]) -> None:
    """Create the rodeo VPC where a slot landed in a region without one, and
    set each such slot's subnet."""
    need: dict[str, list[str]] = {}
    for s in slots:
        if not s.subnet_id:
            need.setdefault(s.region, []).append(s.az)
    for region, azs in need.items():
        subnets = provider.ensure_rodeo_vpc({**provider_cfg, "region": region}, sorted(set(azs)))
        for s in slots:
            if s.region == region and not s.subnet_id:
                s.subnet_id = subnets[s.az]


def type_vcpus(aws: Any, provider_cfg: dict[str, Any], types: list[str],
               views: list[RegionView]) -> dict[str, int]:
    """vCPUs of each type, asked in a region that offers it: the home region may
    hold only the portal and not offer the lab type at all."""
    from .preflight import _vcpus

    out: dict[str, int] = {}
    for t in types:
        region = next((v.region for v in views if v.offered.get(t)), None)
        if region is not None:
            out.update(_vcpus(aws._client({**provider_cfg, "region": region}), {t}))
    missing = [t for t in types if t not in out]
    if missing == list(types):
        raise ConfigError(f"none of {', '.join(types)} is offered in these regions")
    for t in missing:  # never offered here: no zone will pick it
        out[t] = 10**6
    return out
