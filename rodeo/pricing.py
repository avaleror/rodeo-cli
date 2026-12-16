"""On-demand AWS prices for `rodeo cloud ls` and `cloud cost` (issues #175, #423): instance
hours, EBS volumes and public IPv4. Never raises: no price is None."""
from __future__ import annotations

import json
import math
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .paths import rodeo_dir

_OS = {"SUSE Linux": "SUSE", "Linux/UNIX": "Linux"}
_TTL = timedelta(days=7)
# SLES pay-as-you-go instances showed up on AWS bills as whole hours, not per second.
_WHOLE_HOURS = frozenset({"SUSE Linux"})
# AWS charges every public IPv4 address by the hour, in every region, since February 2024.
PUBLIC_IPV4_HOURLY = 0.005
# AWS prices EBS per GB-month and bills it per second; a month is 730 hours.
HOURS_PER_MONTH = 730
# EBS bills while the volume exists: a stopped host still pays for its disks.
_HAS_DISKS = frozenset({"pending", "running", "stopping", "stopped"})


def billed_hours(seconds: float, platform: str | None, *, before: float = 0.0) -> float:
    """Hours AWS charges for *seconds* of running, *before* seconds after launch.

    SUSE Linux: every hour that starts in those seconds, the first one even at 0 s
    (an hour started before them was counted in an earlier window). Others: per second.
    """
    seconds, before = max(seconds, 0.0), max(before, 0.0)
    if platform not in _WHOLE_HOURS:
        return seconds / 3600
    started = max(math.ceil((before + seconds) / 3600), 1)
    return float(started - math.ceil(before / 3600))


def _price(key: str, fields: dict[str, str], unit: str | tuple[str, ...], *, service: str = "AmazonEC2",
           client: Any = None, cache_path: Path | None = None,
           now: datetime | None = None) -> float | None:
    """The first non-zero on-demand price in *unit* (or any of the units) for *fields*,
    from the AWS Pricing API, cached a week under *key*. None on no access, no network or no match."""
    now = now or datetime.now(timezone.utc)
    units = (unit,) if isinstance(unit, str) else unit
    path = cache_path or rodeo_dir() / "cache" / "aws-prices.json"
    try:
        cache = json.loads(path.read_text())
    except (OSError, ValueError):
        cache = {}
    hit = cache.get(key) if isinstance(cache, dict) else None
    try:
        if hit and now - datetime.fromisoformat(hit["time"]) < _TTL:
            return float(hit["usd"])
        if client is None:
            import boto3
            client = boto3.client("pricing", region_name="us-east-1")
        resp = client.get_products(ServiceCode=service, MaxResults=10, Filters=[
            {"Type": "TERM_MATCH", "Field": k, "Value": v} for k, v in fields.items()])
        for item in resp.get("PriceList") or []:
            terms = json.loads(item)["terms"]["OnDemand"]
            for term in terms.values():
                for dim in term["priceDimensions"].values():
                    usd = float(dim["pricePerUnit"]["USD"])
                    if dim.get("unit") in units and usd > 0:
                        cache = cache if isinstance(cache, dict) else {}
                        cache[key] = {"usd": usd, "time": now.isoformat()}
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(json.dumps(cache))
                        return usd
    except Exception:  # noqa: BLE001  # no permission, no network, odd answer: show "-"
        return None
    return None


def aws_hourly(region: str, instance_type: str, platform: str, *, client: Any = None,
               cache_path: Path | None = None, now: datetime | None = None) -> float | None:
    """USD per hour, on demand, licence included, from the AWS Pricing API (cached a week)."""
    os_name = _OS.get(platform)
    if os_name is None:
        return None
    fields = {"instanceType": instance_type, "regionCode": region, "operatingSystem": os_name,
              "tenancy": "Shared", "preInstalledSw": "NA", "capacitystatus": "Used"}
    return _price(f"{region}/{instance_type}/{os_name}", fields, "Hrs",
                  client=client, cache_path=cache_path, now=now)


def aws_ebs_hourly(region: str, volume_type: str, *, client: Any = None,
                   cache_path: Path | None = None, now: datetime | None = None) -> float | None:
    """USD per GiB per hour of an EBS volume: the GB-month price over 730 hours.
    Only the size is priced: gp3 IOPS and throughput above the free baseline are not.
    The Pricing API also lists a Multi-AZ product per type at twice the price, so the
    filter asks for single-AZ; it names the unit GB-Mo for some types and GB-month for others."""
    fields = {"productFamily": "Storage", "volumeApiName": volume_type, "regionCode": region,
              "ebsAzConfiguration": "single-az"}
    month = _price(f"{region}/ebs/{volume_type}", fields, ("GB-Mo", "GB-month"),
                   client=client, cache_path=cache_path, now=now)
    return None if month is None else month / HOURS_PER_MONTH


def extras_hourly(volumes: list[dict[str, Any]] | None, public_ipv4: bool, region: str,
                  ebs: Callable[[str, str], float | None] | None = None) -> float | None:
    """USD per hour of a host's EBS volumes and public IPv4; None if a volume has no price
    or its volumes are unknown."""
    if volumes is None:
        return None
    ebs = ebs or aws_ebs_hourly
    usd = PUBLIC_IPV4_HOURLY if public_ipv4 else 0.0
    for v in volumes:
        rate = ebs(region, str(v.get("type") or "gp2"))
        if rate is None:
            return None
        usd += rate * float(v.get("gib") or 0)
    return usd


def estimate(machines: list[dict[str, Any]], region: str, *, now: datetime,
             hourly: Callable[[str, str, str], float | None] | None = None,
             ebs: Callable[[str, str], float | None] | None = None,
             ) -> tuple[float | None, float | None]:
    """(USD per hour, USD so far) of the machines; (None, None) if any has no price.

    Compute and a public IPv4 count while a machine runs, its EBS volumes until it is
    terminated. A machine may carry its own ``region`` (deployments spread over regions),
    ``volumes`` ([{"type", "gib"}], None when they could not be read) and ``public_ipv4``.
    Without ``volumes`` it adds no disk cost."""
    hourly = hourly or aws_hourly
    per_hour = so_far = 0.0
    for m in machines:
        if m["state"] not in _HAS_DISKS:
            continue
        where = m.get("region") or region
        running = m["state"] == "running"
        if not isinstance(m["launched"], datetime):
            return None, None
        seconds = (now - m["launched"]).total_seconds()
        disks = extras_hourly(m.get("volumes", []), False, where, ebs)
        if disks is None:
            return None, None
        per_hour += disks
        so_far += disks * max(seconds, 0.0) / 3600
        if not running:
            continue
        usd = hourly(where, m["type"], m["platform"])
        if usd is None:
            return None, None
        ip = PUBLIC_IPV4_HOURLY if m.get("public_ipv4") else 0.0
        per_hour += usd + ip
        so_far += usd * billed_hours(seconds, m["platform"]) + ip * max(seconds, 0.0) / 3600
    return per_hour, so_far
