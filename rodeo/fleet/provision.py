"""Fleet provision / deprovision orchestration (F4)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ..config import ConfigError
from ..deployment import lifecycle, stores
from ..providers import DeprovisionResult, ProvisionedHost, get_provider
from ..ssh_key import resolve_ssh_identity
from .inventory import (
    FleetInventory,
    desired_host_ids,
    merge_provisioned_hosts,
    require_provider,
)


def _provider_cfg(inventory: FleetInventory) -> dict[str, Any]:
    """Provider config shared by provision and deprovision."""
    cfg = require_provider(inventory)
    if inventory.lab_profile and not cfg.get("lab_profile"):
        # instance_tier resolves through the lab profile's catalog entry; without
        # it the AWS provider falls back to harvester sizing (m8id.8xlarge for a
        # rancher lab that needs m8id.4xlarge).
        cfg = {**cfg, "lab_profile": inventory.lab_profile}
    return cfg


class _NoStore:
    """write_inventory=False: provision without recording."""

    def load(self) -> list[ProvisionedHost]:
        return []

    def save(self, hosts: list[ProvisionedHost]) -> None:
        pass

    def forget(self, ids: list[str]) -> None:
        pass


class _InventoryStore(_NoStore):
    """The hosts of an already loaded inventory (deprovision has no workshop.yaml path)."""

    def __init__(self, inventory: FleetInventory):
        self.inventory = inventory

    def load(self) -> list[ProvisionedHost]:
        return [ProvisionedHost(id=h.id, ssh=h.ssh, public_ip=h.public_ip, labels=dict(h.labels),
                                provider_id=h.labels.get("provider_id"))
                for h in self.inventory.hosts]


def fleet_provision(
    inventory: FleetInventory,
    inventory_path: Path,
    *,
    host_ids: list[str] | None = None,
    wait_ssh: bool = True,
    write_inventory: bool = True,
    echo: Callable[[str], None] = lambda _m: None,
) -> list[ProvisionedHost]:
    """Ensure cloud hosts exist; optionally merge into workshop.yaml."""
    provider_cfg = _provider_cfg(inventory)
    identity = resolve_ssh_identity(workshop=inventory.name)
    ids = desired_host_ids(inventory, host_ids=host_ids)
    extra = provider_cfg.get("labels") or {}
    if extra and not isinstance(extra, dict):
        raise ConfigError("provider.labels must be a mapping")
    provider = get_provider(str(provider_cfg["type"]))
    dep = lifecycle.Deployment(
        name=inventory.name, host_ids=ids, ssh_user=inventory.ssh_user, identity_file=identity,
        provider_cfg=provider_cfg, store=stores.WorkshopStore(inventory_path) if write_inventory else _NoStore(),
        extra_labels={str(k): str(v) for k, v in dict(extra).items()}, wait_ssh=wait_ssh,
        forget_on_release=False, require_hosts=False,
    )
    reservations: list[Any] = []
    if str(provider_cfg.get("placement") or "") == "auto":
        try:
            provider_cfg, reservations = plan_placement(inventory, provider, provider_cfg, ids, echo=echo)
        except ConfigError:
            raise
        except Exception as exc:  # an AWS API error: a message, not a traceback
            from ..providers.aws import _aws_error_parts

            code, msg = _aws_error_parts(exc)
            raise ConfigError(f"placement failed ({code or exc.__class__.__name__}): {msg}") from exc
    try:
        try:
            # placement may have rewritten provider_cfg after the deployment was described
            dep.provider_cfg = provider_cfg
            hosts = lifecycle.acquire(dep, get_provider_fn=lambda _t: provider)
        except Exception as exc:
            # Some regions came up, another failed: record what runs before
            # failing, so the next run reuses it instead of launching it again.
            partial = getattr(exc, "hosts", None)
            if partial and write_inventory:
                merge_provisioned_hosts(inventory_path, partial)
            raise
    finally:
        # Launched instances keep running; what is left of a reservation is
        # released (and if the launch failed, the whole reservation).
        if reservations:
            from .placement import cancel_slots

            cancel_slots(provider, provider_cfg, reservations)
    return hosts


def plan_placement(
    inventory: FleetInventory,
    provider: Any,
    provider_cfg: dict[str, Any],
    host_ids: list[str],
    *,
    echo: Callable[[str], None] = lambda _m: None,
) -> tuple[dict[str, Any], list[Any]]:
    """``provider.placement: auto``: plan the new hosts over the geo's regions and
    reserve their capacity. Returns the provider config with a concrete
    placement and the reservations to cancel once the hosts are launched."""
    from .placement import (DEFAULT_REGION_SHARE, PlacementPlan, candidate_types, capacity_table,
                            fill_vpc_subnets, plan_regions, reserve_plan)

    if str(provider_cfg.get("type")) != "aws":
        raise ConfigError("provider.placement: auto is only for AWS")
    if provider_cfg.get("host_to_host"):
        raise ConfigError("provider.placement: auto cannot spread a kvm-hosts cluster (host_to_host): "
                          "its hosts must share one network")
    geo = provider_cfg.get("geo")
    if geo and geo not in ("emea", "apac", "americas"):
        raise ConfigError("provider.geo must be emea, apac or americas")
    profile = str(provider_cfg.get("lab_profile") or "harvester")
    cfg = provider.apply_instance_selection(provider_cfg, profile=profile)
    known = {h.id: h for h in inventory.hosts}
    new = [h for h in host_ids if not (known.get(h) and known[h].labels.get("provider_id"))]
    # A recorded host whose subnet is gone (its rodeo VPC was pruned after the
    # host itself went) is planned again like a new one.
    gone = _hosts_with_missing_subnet(provider, cfg, [known[h] for h in host_ids if h not in new])
    new += [h for h in host_ids if h in gone]
    placed = []
    for h in host_ids:
        if h in new:
            continue
        labels = known[h].labels
        entry = {"region": str(labels.get("rodeo-region") or cfg["region"]), "hosts": [h]}
        if labels.get("rodeo-subnet"):
            entry["subnet_id"] = str(labels["rodeo-subnet"])  # to re-create it if it is gone
        if labels.get("rodeo-instance-type"):
            entry["instance_type"] = str(labels["rodeo-instance-type"])
        placed.append(entry)
    if not new:
        return {**cfg, "placement": placed}, []
    share = float(cfg.get("region_share") or DEFAULT_REGION_SHARE)
    if not 0 < share <= 1:
        raise ConfigError("provider.region_share must be between 0 and 1")
    per_region = cfg.get("max_per_region")
    geo, views = plan_regions(cfg, aws=provider, allow_other_geo=bool(cfg.get("allow_other_geo")))
    types = candidate_types(str(cfg["instance_type"]), cfg)
    from .placement import type_vcpus

    vcpus = type_vcpus(provider, cfg, types, views)
    echo(f"  Placement: {len(new)} lab(s) over the {geo} regions, nearest first, "
         f"at most {share:.0%} of each region's free quota")
    echo(capacity_table(views, types, vcpus, share))
    platforms: dict[str, str] = {}

    def reserve(slot: Any, n: int) -> str:
        rcfg = {**cfg, "region": slot.region, "subnet_id": slot.subnet_id}
        if slot.region not in platforms:
            ec2 = provider._client(rcfg)
            platforms[slot.region] = provider.image_platform(rcfg, provider.resolve_ami(ec2, rcfg))
        return provider.reserve_capacity(rcfg, az=slot.az, instance_type=slot.instance_type, count=n,
                                         platform=platforms[slot.region], workshop=inventory.name)

    def cancel(slots: list[Any]) -> None:
        from .placement import cancel_slots

        cancel_slots(provider, cfg, slots)

    slots = reserve_plan(len(new), views, types, vcpus, reserve=reserve, cancel=cancel, share=share,
                         per_region_max=int(per_region) if per_region else None, echo=echo)
    try:
        fill_vpc_subnets(provider, cfg, slots)
    except BaseException:
        cancel(slots)
        raise
    plan = PlacementPlan(home=str(cfg["region"]), geo=geo, slots=slots)
    for s in slots:
        echo(f"  reserved {s.count} x {s.instance_type} in {s.az}")
    return {**cfg, "placement": [*placed, *plan.provider_placement(new)]}, slots


def fleet_deprovision(
    inventory: FleetInventory,
    *,
    host_ids: list[str] | None = None,
) -> list[DeprovisionResult]:
    """Terminate ownership-tagged cloud instances for this workshop."""
    provider_cfg = _provider_cfg(inventory)
    ids = host_ids if host_ids is not None else desired_host_ids(inventory)
    dep = lifecycle.Deployment(
        name=inventory.name, host_ids=ids, ssh_user=inventory.ssh_user,
        identity_file=inventory.identity_file, provider_cfg=provider_cfg,
        # provision writes the instance id into each host's labels
        # (workshop.yaml hosts[].labels.provider_id); FleetHost has no field for it.
        store=_InventoryStore(inventory), forget_on_release=False,
    )
    return lifecycle.release(dep, get_provider_fn=get_provider)


def provision_payload(
    workshop: str,
    hosts: list[ProvisionedHost],
    *,
    inventory_path: Path | None = None,
) -> dict[str, Any]:
    return {
        "workshop": workshop,
        "inventory": str(inventory_path) if inventory_path else None,
        "hosts": [
            {
                "id": h.id,
                "ssh": h.ssh,
                "public_ip": h.public_ip,
                "provider_id": h.provider_id,
                "labels": h.labels,
                "action": h.labels.get("provision_action"),
            }
            for h in hosts
        ],
    }


def deprovision_payload(
    workshop: str,
    results: list[DeprovisionResult],
) -> dict[str, Any]:
    return {
        "workshop": workshop,
        "hosts": [
            {
                "id": r.id,
                "ok": r.ok,
                "error": r.error,
                "provider_id": r.provider_id,
                "detail": r.detail,
            }
            for r in results
        ],
    }


def _hosts_with_missing_subnet(provider: Any, cfg: dict[str, Any], hosts: list[Any]) -> set[str]:
    by_region: dict[str, dict[str, list[str]]] = {}
    for h in hosts:
        region, subnet = h.labels.get("rodeo-region"), h.labels.get("rodeo-subnet")
        if region and subnet:
            by_region.setdefault(str(region), {}).setdefault(str(subnet), []).append(h.id)
    gone: set[str] = set()
    for region, subnets in by_region.items():
        ec2 = provider._client({**cfg, "region": region})
        found = {str(sn["SubnetId"]) for sn in ec2.describe_subnets(
            Filters=[{"Name": "subnet-id", "Values": sorted(subnets)}]).get("Subnets") or []}
        for subnet, ids in subnets.items():
            if subnet not in found:
                gone.update(ids)
    return gone
