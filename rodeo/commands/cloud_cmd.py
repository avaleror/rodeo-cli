"""rodeo cloud — what you deployed on a shared cloud account (issue #175).

    rodeo cloud ls                       # your deployments in the region
    rodeo cloud ls --all                 # everyone's, with owners
    rodeo cloud destroy 3f9a1c22         # remove one of yours, from any machine
    rodeo cloud destroy 3f9a1c22 --not-mine   # someone else's: type their owner to confirm
    rodeo cloud ls --provider gcp        # the same on GCP (whole project, every region)
    rodeo cloud prune                    # expired instances, then SGs and key pairs of labs that are gone

Every resource rodeo launches carries ``rodeo-owner`` (the caller ARN, or
``RODEO_OWNER``) and ``rodeo-deployment`` (8 hex chars per deployment). These
commands read them from the cloud, so they work after the local lab key is gone.
"""
from __future__ import annotations

import functools
import os
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import click
import yaml
from rich.console import Console
from rich.prompt import Confirm
from rich.table import Table

from .. import pricing
from ..config import ConfigError
from ..providers.aws import AwsHostProvider, REGION_ENV
from ..ssh_key import delete_lab_ssh_key, list_lab_ssh_keys

console = Console()
_REGION_ENVS = (REGION_ENV, "AWS_REGION", "AWS_DEFAULT_REGION")


def _plan_region(config_dir: str | None) -> str:
    base = Path(config_dir).expanduser() if config_dir else Path.cwd()
    for name in ("rodeo-plan.yaml", "workshop.yaml"):
        path = base / name
        if not path.is_file():
            continue
        try:
            data = yaml.safe_load(path.read_text()) or {}
        except (OSError, yaml.YAMLError):
            continue
        provider = data.get("provider") if isinstance(data, dict) else None
        if isinstance(provider, dict) and provider.get("region"):
            return str(provider["region"])
    return ""


def resolve_region(region: str | None, config_dir: str | None = None) -> str:
    """--region, else the plan's provider.region, else the AWS region env vars."""
    if region:
        return region
    found = _plan_region(config_dir)
    if found:
        return found
    for var in _REGION_ENVS:
        if os.environ.get(var, "").strip():
            return os.environ[var].strip()
    raise ConfigError(
        "no AWS region: pass --region, run from a lab with provider.region, "
        f"or set one of {', '.join(_REGION_ENVS)}"
    )


def _short_owner(owner: str) -> str:
    return owner.rsplit("/", 1)[-1] if owner else "?"


def _age(launched: Any) -> str:
    if isinstance(launched, str) and launched:
        try:
            launched = datetime.fromisoformat(launched)
        except ValueError:
            return "-"
    if not isinstance(launched, datetime):
        return "-"
    delta = datetime.now(timezone.utc) - launched.astimezone(timezone.utc)
    hours, rem = divmod(int(delta.total_seconds()) // 60, 60)
    return f"{hours}h{rem:02d}"


def _cost_cells(row: dict[str, Any], provider: str, cfg: dict[str, Any],
                now: datetime, hourly: Any = None) -> tuple[str, str]:
    """("$/h", "so far") of a deployment; "-" where there is no price (GCP, no access)."""
    if provider != "aws":
        return "-", "-"
    per_hour, so_far = pricing.estimate(row.get("machines", []), cfg["region"], now=now, hourly=hourly)
    if per_hour is None or so_far is None:
        return "-", "-"
    return f"{per_hour:.2f}", f"{so_far:.2f}"


def _local_keys() -> dict[str, Any]:
    return {k.key_name: k for k in list_lab_ssh_keys()}


def _is_mine(row: dict[str, Any], owner: str, local: dict[str, Any]) -> bool:
    if row["legacy"]:
        if row.get("ssh_keys"):  # GCP: the lab public key sits in the ssh-keys metadata
            blobs = []
            for key in local.values():
                try:
                    blobs.append(key.public.read_text().split()[1])
                except (OSError, IndexError):
                    continue
            return any(b in row["ssh_keys"] for b in blobs)
        return row["key_name"] in local
    return row["owner"] == owner


def _target(provider: str, region: str | None, project: str | None,
            config_dir: str | None) -> tuple[Any, dict[str, Any], str]:
    """(provider object, its config, where) for --provider aws|gcp."""
    if provider == "gcp":
        from ..providers.gcp import GcpHostProvider, default_project

        cfg = {"type": "gcp", "project": project or default_project()}
        return GcpHostProvider(), cfg, f"GCP project {cfg['project']}"
    cfg = {"region": resolve_region(region, config_dir)}
    return AwsHostProvider(), cfg, cfg["region"]


_ALL_REGIONS_OPT = click.option(
    "--all-regions", "all_regions", is_flag=True,
    help="AWS: every region the account has enabled (multi-region labs, a timer).")


def _aws_regions(prov: Any, cfg: dict[str, Any], all_regions: bool) -> list[str]:
    if all_regions:
        return prov.enabled_regions(cfg)
    elsewhere = sorted({r for k in list_lab_ssh_keys() for r in k.regions} - {cfg["region"]})
    if elsewhere:
        console.print(f"[dim]  Your labs on this machine also use {', '.join(elsewhere)}: "
                      "add --all-regions to include them.[/dim]")
    return [cfg["region"]]


_PROVIDER_OPT = click.option("--provider", "provider", type=click.Choice(["aws", "gcp"]),
                             default="aws", show_default=True, help="Which cloud.")
_PROJECT_OPT = click.option("--project", default=None,
                            help="GCP project (default: environment / gcloud).")


def _merge_regions(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per deployment even when its hosts span regions."""
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        gid = r["deployment"] or f"legacy:{r['workshop']}:{r['key_name']}:{r.get('region', '')}"
        if gid not in out:
            out[gid] = {**r, "regions": [r["region"]] if r.get("region") else [],
                        "hosts": list(r["hosts"]), "instances": list(r["instances"]),
                        "states": list(r["states"]),
                        "machines": [{**x, "region": r.get("region", "")} for x in r.get("machines", [])]}
            continue
        m = out[gid]
        m["regions"].append(r["region"])
        for k in ("hosts", "instances", "states"):
            m[k] += r[k]
        m["machines"] += [{**x, "region": r.get("region", "")} for x in r.get("machines", [])]
        if r["launched"] and (not m["launched"] or r["launched"] < m["launched"]):
            m["launched"] = r["launched"]
        if r["expires"] and (not m["expires"] or r["expires"] > m["expires"]):
            m["expires"] = r["expires"]
    return sorted(out.values(), key=lambda r: (r["workshop"], r["deployment"]))


_COST_NOTE = ("Cost is an on-demand estimate: compute (SUSE licence included), EBS volume size "
              "and public IPv4. Data transfer, snapshots, extra gp3 IOPS or throughput and "
              "capacity reservations are not included.")


@click.group("cloud")
def cloud_cmd() -> None:
    """Your rodeo deployments on a shared cloud account (AWS or GCP)."""


@cloud_cmd.command("ls")
@click.option("--mine/--all", "mine", default=True, show_default=True,
              help="Only your deployments, or everyone's.")
@click.option("--region", default=None, help="AWS region (default: plan, then env).")
@click.option("--config-dir", "config_dir", default=None, metavar="DIR",
              help="Lab directory to read provider.region from.")
@click.option("--no-cost", "no_cost", is_flag=True, help="Skip the price estimate (AWS).")
@_ALL_REGIONS_OPT
@_PROVIDER_OPT
@_PROJECT_OPT
def cloud_ls(mine: bool, region: str | None, config_dir: str | None, no_cost: bool,
             all_regions: bool, provider: str, project: str | None) -> None:
    """List live rodeo deployments (one AWS region, or a whole GCP project)."""
    prov, cfg, where = _target(provider, region, project, config_dir)
    owner = prov.owner(cfg)
    local = _local_keys()
    if provider == "aws":
        regions = _aws_regions(prov, cfg, all_regions)
        rows = []
        for r in regions:
            for row in prov.list_deployments({**cfg, "region": r}):
                rows.append({**row, "region": r})
        rows = _merge_regions(rows)
        if all_regions:
            where = f"{len(regions)} regions"
    else:
        rows = prov.list_deployments(cfg)
    if mine:
        rows = [r for r in rows if _is_mine(r, owner, local)]
    if not rows:
        console.print(f"No {'deployments of yours' if mine else 'rodeo deployments'} "
                      f"in {where}.")
        return
    table = Table(title=f"rodeo deployments in {where}")
    show_region = provider == "aws" and all_regions
    cols = ("deployment", "lab", "owner", "hosts", "state", "age", "expires")
    show_cost = not no_cost
    extra = ("$/h", "so far") if show_cost else ()
    head = (*cols[:2], "regions", *cols[2:]) if show_region else cols
    for col in (*head, *extra):
        table.add_column(col, overflow="fold", no_wrap=col == "deployment")  # the id must stay whole
    now = datetime.now(timezone.utc)
    # one price lookup per region/type/platform per listing, even when it fails
    hourly = functools.cache(lambda *a: pricing.aws_hourly(*a))
    for r in rows:
        states = ",".join(sorted(set(r["states"])))
        lead = [r["deployment"] or "legacy", r["workshop"]]
        if show_region:
            lead.append(",".join(r.get("regions") or []))
        table.add_row(
            *lead,
            _short_owner(r["owner"]) if not r["legacy"] else "unknown (legacy)",
            str(len(r["hosts"])),
            states,
            _age(r["launched"]),
            r["expires"] or "-",
            *(_cost_cells(r, provider, cfg, now, hourly) if show_cost else ()),
        )
    console.print(table)
    if show_cost and provider == "aws":
        console.print(f"[dim]{_COST_NOTE} SUSE Linux is charged for every started hour.[/dim]")


@cloud_cmd.command("cost")
@click.option("--mine", "mine", is_flag=True, default=True,
              help="Count what this laptop launched (from the local ledger). The default, and for now the only mode.")
@click.option("--since", default="30d", show_default=True, metavar="Nd",
              help="Window, in days back from now.")
@click.option("--by", "by", type=click.Choice(["lab", "event", "kind", "deployment"]),
              default="lab", show_default=True, help="Group by.")
@click.option("--csv", "as_csv", is_flag=True, help="Print CSV instead of a table.")
def cloud_cost(mine: bool, since: str, by: str, as_csv: bool) -> None:
    """Estimated cost of this laptop's AWS labs (compute, EBS, public IPv4), from the local ledger."""
    from datetime import timedelta

    from .. import ledger
    days = since[:-1] if since.endswith("d") else since
    if not days.isdigit() or int(days) < 1:
        raise click.BadParameter("use a number of days, like 30d", param_hint="--since")
    now = ledger._now()
    rows = [u for u in ledger.usage(ledger.read(), now=now, since=now - timedelta(days=int(days)))
            if u.get("provider", "aws") == "aws"]
    if not rows:
        click.echo(f"Nothing in the ledger for the last {days} days.")
        return
    key = {"lab": lambda u: u.get("workshop") or "-", "event": lambda u: u.get("event_name") or "-",
           "kind": lambda u: u.get("kind") or "-", "deployment": lambda u: u.get("deployment") or "-"}[by]
    hourly = functools.cache(lambda *a: pricing.aws_hourly(*a))
    ebs = functools.cache(lambda *a: pricing.aws_ebs_hourly(*a))
    groups: dict[str, dict[str, Any]] = {}
    no_disks = 0
    for u in rows:
        g = groups.setdefault(key(u), {"n": 0, "hours": 0.0, "usd": None, "unpriced": 0,
                                       "ebs": 0.0, "ipv4": 0.0})
        g["n"] += 1
        g["hours"] += u["hours"]
        price = hourly(u.get("region"), u.get("type"), u.get("platform"))
        if price is None:
            g["unpriced"] += 1
        else:
            g["usd"] = (g["usd"] or 0.0) + price * u["billed_hours"]
        # Disks and the address bill per second for the time the host existed (#423).
        disks = pricing.extras_hourly(u.get("volumes"), False, u.get("region") or "", ebs)
        if disks is None:
            no_disks += 1
        else:
            g["ebs"] += disks * u["hours"]
        if u.get("public_ipv4"):
            g["ipv4"] += pricing.PUBLIC_IPV4_HOURLY * u["hours"]
    unpriced = sum(g["unpriced"] for g in groups.values())

    def total(g: dict[str, Any]) -> float | None:
        return None if g["usd"] is None else g["usd"] + g["ebs"] + g["ipv4"]

    def money(v: float | None) -> str:
        return "-" if v is None else f"{v:.2f}"

    cells = [(name, str(g["n"]), f"{g['hours']:.1f}", money(total(g)), money(g["usd"]),
              money(g["ebs"]), money(g["ipv4"]))
             for name, g in sorted(groups.items())]
    sums = {k: sum(g[k] for g in groups.values()) for k in ("ebs", "ipv4")}
    compute = sum(g["usd"] or 0.0 for g in groups.values())
    last = ("total", str(len(rows)), f"{sum(g['hours'] for g in groups.values()):.1f}",
            money(compute + sums["ebs"] + sums["ipv4"]), money(compute), money(sums["ebs"]),
            money(sums["ipv4"]))
    if as_csv:
        import csv
        import sys
        w = csv.writer(sys.stdout, lineterminator="\n")
        w.writerow([by, "instances", "hours", "usd", "compute_usd", "ebs_usd", "ipv4_usd"])
        w.writerows([*cells, last])
        return
    table = Table(title=f"rodeo cost by {by}, last {days} days")
    for col in (by, "instances", "hours", "USD", "compute", "EBS", "IPv4"):
        table.add_column(col, overflow="fold")
    for c in cells:
        table.add_row(*c)
    table.add_row(*last)
    console.print(table)
    if unpriced:
        console.print(f"{unpriced} instance(s) have no price (no price, shown as -, not counted).")
    if no_disks:
        console.print(f"{no_disks} instance(s) have no disk size or no disk price in the ledger "
                      "(launched before rodeo recorded it): their EBS is not counted.")
    console.print(f"[dim]{_COST_NOTE}[/dim]")
    console.print("[dim]SUSE Linux instances are charged for every started hour; hours shows the time they ran.[/dim]")


@cloud_cmd.command("destroy")
@click.argument("deployment")
@click.option("--not-mine", "not_mine", is_flag=True,
              help="Remove a deployment owned by someone else (asks you to type the owner).")
@click.option("--yes", "-y", "assume_yes", is_flag=True,
              help="Skip the confirmation for your own deployment.")
@click.option("--region", default=None, help="AWS region (default: plan, then env).")
@click.option("--config-dir", "config_dir", default=None, metavar="DIR",
              help="Lab directory to read provider.region from.")
@_ALL_REGIONS_OPT
@_PROVIDER_OPT
@_PROJECT_OPT
def cloud_destroy(deployment: str, not_mine: bool, assume_yes: bool,
                  region: str | None, config_dir: str | None, all_regions: bool,
                  provider: str, project: str | None) -> None:
    """Terminate one deployment: instances, security groups or firewall, key pair."""
    deployment = deployment.strip().lower()
    prov, cfg, where = _target(provider, region, project, config_dir)
    owner = prov.owner(cfg)
    cfgs = [cfg]
    if provider == "aws":
        # A deployment spread over regions: every enabled region with
        # --all-regions, else the region asked for plus the ones this
        # machine's key of that deployment was imported into.
        regions = _aws_regions(prov, cfg, all_regions)
        regions += [r for k in list_lab_ssh_keys() if k.deployment == deployment
                    for r in k.regions if r not in regions]
        cfgs = [{**cfg, "region": r} for r in regions]
    # Every region's owners first: nothing is terminated before all are checked.
    hit: list[dict[str, Any]] = []
    owners: set[str] = set()
    for c in cfgs:
        found = (prov.deployment_owners(c, deployment) if provider == "aws"
                 else {r["owner"] for r in prov.list_deployments(c) if r["deployment"] == deployment})
        if found:
            hit.append(c)
            owners |= found
    if provider == "aws" and len(cfgs) > 1:
        where = ", ".join(c["region"] for c in hit) or f"{len(cfgs)} regions"
    foreign = sorted(o for o in owners if o != owner)
    if not hit:
        console.print(f"[green]✓[/green]  {deployment}  -  nothing found in {where}")
    elif foreign:
        if not not_mine:
            raise ConfigError(
                f"deployment {deployment} belongs to {', '.join(foreign)}. "
                "Pass --not-mine to remove it anyway."
            )
        typed = click.prompt(
            f"Deployment {deployment} belongs to {foreign[0]}. Type that owner to confirm",
            default="", show_default=False,
        ).strip()
        if not typed or typed != foreign[0]:
            console.print("Aborted: the owner did not match.")
            raise SystemExit(1)
    elif not assume_yes and not Confirm.ask(
        f"Terminate deployment {deployment} in {where}?", default=False,
    ):
        console.print("Aborted.")
        raise SystemExit(0)
    results: list[Any] = []
    for c in hit:
        results += prov.destroy_deployment(c, deployment, allow_foreign=bool(foreign))
    for r in results:
        console.print(f"[green]✓[/green]  {r.id}  {r.provider_id or '-'}  {r.detail or 'done'}")
    if foreign:
        return
    # Our own deployment: drop the local key and host state that pointed at it.
    from ..providers.remote_up import clear_aws_host_state

    for key in list_lab_ssh_keys():
        if key.deployment == deployment:
            delete_lab_ssh_key(key.workshop)
            clear_aws_host_state(key.workshop)
            console.print(f"  [dim]local:[/dim] removed key and host state for {key.workshop}")


@cloud_cmd.command("prune")
@click.option("--dry-run", "dry_run", is_flag=True, help="Only list what would be done.")
@click.option("--grace-hours", type=click.FloatRange(min=0.5), default=None,
              help="Leave groups and keys younger than this alone (default: 2).")
@click.option("--keep-expired", "keep_expired", is_flag=True,
              help="Do not terminate your instances still running past their expiry.")
@click.option("--dns-zone", "dns_zone", default=None, metavar="ZONE",
              help="Also remove rodeo names in this Route 53 zone that point at no live lab.")
@click.option("--region", default=None, help="AWS region (default: plan, then env).")
@click.option("--config-dir", "config_dir", default=None, metavar="DIR",
              help="Lab directory to read provider.region from.")
@_ALL_REGIONS_OPT
def cloud_prune(dry_run: bool, grace_hours: float | None, keep_expired: bool, dns_zone: str | None,
                region: str | None, config_dir: str | None, all_regions: bool) -> None:
    """Clean up what labs that are gone left behind (AWS).

    A dead-man switch powers a host off at its expiry and AWS terminates it.
    This is the backstop and the cleanup:

    \b
    - your instances still running 30 min past their rodeo-expires-at are
      terminated (a host that hung or never armed its timer; --keep-expired
      skips this; hosts with no expiry are never touched)
    - your security groups and key pairs of deployments no instance carries
      any more, older than the grace period
    - with --dns-zone, rodeo-marked names that point at no live lab

    Only resources tagged ManagedBy=rodeo with your owner tag (DNS: rodeo's
    own marks). `fleet provision` and `fleet destroy` run the same steps.
    Safe to run from a timer: see docs/fleet.md."""
    from ..providers.aws import ORPHAN_GRACE_HOURS

    prov, cfg, where = _target("aws", region, None, config_dir)
    regions = _aws_regions(prov, cfg, all_regions)
    if all_regions:
        where = f"{len(regions)} regions"
    results = []
    for r in regions:
        rcfg = {**cfg, "region": r}
        found = [] if keep_expired else prov.terminate_expired(rcfg, dry_run=dry_run)
        found += prov.prune_orphans(rcfg, grace_hours=grace_hours or ORPHAN_GRACE_HOURS,
                                    dry_run=dry_run)
        if all_regions:
            found = [replace(f, detail=f"{f.detail} (in {r})") for f in found]
        results += found
    names: list[str] = []
    if dns_zone:
        from ..fleet import dns

        names = dns.prune(dns_zone, default_region=cfg["region"], dry_run=dry_run)
    if not results and not names:
        console.print(f"Nothing to prune in {where}.")
        return
    for r in results:
        console.print(f"[green]✓[/green]  {r.id}  {r.provider_id}  {r.detail}")
    for n in names:
        console.print(f"[green]✓[/green]  dns  {n}  {'would remove' if dry_run else 'removed'}")
