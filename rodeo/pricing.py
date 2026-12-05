"""On-demand EC2 prices for `rodeo cloud ls` (issue #175). Never raises: no price is None."""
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


def aws_hourly(region: str, instance_type: str, platform: str, *, client: Any = None,
               cache_path: Path | None = None, now: datetime | None = None) -> float | None:
    """USD per hour, on demand, licence included, from the AWS Pricing API (cached a week)."""
    os_name = _OS.get(platform)
    if os_name is None:
        return None
    now = now or datetime.now(timezone.utc)
    path = cache_path or rodeo_dir() / "cache" / "aws-prices.json"
    key = f"{region}/{instance_type}/{os_name}"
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
        fields = {"instanceType": instance_type, "regionCode": region, "operatingSystem": os_name,
                  "tenancy": "Shared", "preInstalledSw": "NA", "capacitystatus": "Used"}
        resp = client.get_products(ServiceCode="AmazonEC2", MaxResults=10, Filters=[
            {"Type": "TERM_MATCH", "Field": k, "Value": v} for k, v in fields.items()])
        for item in resp.get("PriceList") or []:
            terms = json.loads(item)["terms"]["OnDemand"]
            for term in terms.values():
                for dim in term["priceDimensions"].values():
                    usd = float(dim["pricePerUnit"]["USD"])
                    if dim.get("unit") == "Hrs" and usd > 0:
                        cache = cache if isinstance(cache, dict) else {}
                        cache[key] = {"usd": usd, "time": now.isoformat()}
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(json.dumps(cache))
                        return usd
    except Exception:  # noqa: BLE001  # no permission, no network, odd answer: show "-"
        return None
    return None


def estimate(machines: list[dict[str, Any]], region: str, *, now: datetime,
             hourly: Callable[[str, str, str], float | None] | None = None,
             ) -> tuple[float | None, float | None]:
    """(USD per hour, USD so far) of the running machines; (None, None) if any has no price.

    A machine may carry its own ``region`` (deployments spread over regions)."""
    hourly = hourly or aws_hourly
    per_hour = so_far = 0.0
    for m in machines:
        if m["state"] != "running":
            continue
        usd = hourly(m.get("region") or region, m["type"], m["platform"])
        if usd is None or not isinstance(m["launched"], datetime):
            return None, None
        per_hour += usd
        so_far += usd * billed_hours((now - m["launched"]).total_seconds(), m["platform"])
    return per_hour, so_far
