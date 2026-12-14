"""rodeo fleet up — a whole workshop in one command.

    rodeo fleet up --profile virt-workshop --count 3      # writes workshop.yaml
    rodeo fleet up -f workshop.yaml                            # an existing inventory

Runs the instructor flow in order: provision, deploy, portal up, wait until every
lab is complete, open the player port (only with the player), publish the labs on the portal and print what
the students need. Every fleet is a workshop and runs the student UI (the rodeo
player), except ``player: false``, kvm-hosts fleets and clouds without it (see
``rodeo.fleet.inventory.runs_player``). Once the labs are ready it also gets:
lab images (``--images-bucket``), lab names in DNS and the event certificate
(``player.domain``, rodeocli.com by default; sslip.io only with ``--test-mode``), then the player itself (``--track-ref`` for a profile
with a track). Every step is the existing ``rodeo fleet`` command, so a
failed run is resumed with the same ``rodeo fleet up -f workshop.yaml``.
"""
from __future__ import annotations

import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import click
import yaml
from rich.markup import escape

from ..config import ConfigError
from ..gitsha import SHA_RE
from ..fleet.inventory import FleetInventory, load_inventory
from ..fleet.yamlfile import save_yaml

LAB_DIR = "/root/rodeo-lab"
# Student UI zone when --player-domain is not given (Route 53, in the AWS account).
DEFAULT_PLAYER_DOMAIN = "rodeocli.com"
POLL_SECONDS = 120
# Labs talked to at a time after the deploy (status, images, player, access, portal).
FANOUT_MAX = 32


def fanout_width(n: int) -> int:
    return max(1, min(n, FANOUT_MAX))


# Flags that describe the workshop; with -f pointing at an existing file they are refused.
_BUILD_FLAGS = ("profile", "count", "spares", "name", "region", "instance_type", "instance_tier",
                "subnet_id", "ttl_hours", "no_deadman", "title", "guide_url", "player_domain",
                "no_player", "placement", "geo", "allow_other_geo")


def build_inventory(*, profile: str, count: int, name: str | None = None,
                    region: str | None = None, instance_type: str | None = None,
                    instance_tier: str | None = None, subnet_id: str | None = None,
                    ttl_hours: float | str = 6, portal: bool = True, title: str | None = None,
                    guide_url: str | None = None, default_subnet: Any = None,
                    player_domain: str | None = None, player: bool = True,
                    test_mode: bool = False, placement: str | None = None, geo: str | None = None,
                    allow_other_geo: bool = False, nearest_region: Any = None,
                    lab_source: str | None = None, lab_branch: str | None = None) -> dict[str, Any]:
    """The workshop.yaml mapping for *count* AWS hosts running *profile*.

    A ``kvm-hosts`` profile gets what a KVM cluster needs instead of a workshop:
    host-to-host traffic, operator-only access and no student portal.

    With *lab_source* (a git URL, optionally on *lab_branch*) every host clones
    the lab from there instead of seeding it from *profile*, which then only
    sizes the instances and names the plan type. The source is approved by URL
    and branch before the hosts run it (``rodeo trust``).

    The subnet defaults to the region's default VPC public subnet
    (``default_subnet(provider, instance_type=...)``, an AWS call), so the file
    names a concrete subnet and every later ``fleet`` command uses the same one.
    """
    from ..player.profile import has_profile
    from ..providers.aws import AwsHostProvider, default_region
    from ..providers.instance_catalog import resolve_instance_type

    from ..fleet.inventory import profile_plan_type

    kvm_cluster = profile_plan_type(profile) == "kvm-hosts"
    if portal and not player and not kvm_cluster:
        # Same rule as fleet.portal.require_player_for_portal, before the file is written.
        raise ConfigError(
            "the student portal needs the lab player: it publishes player links only, never "
            "admin URLs or passwords. Use --no-portal (the instructor then hands out access) "
            "or drop --no-player")
    if placement not in (None, "auto", "single"):
        raise ConfigError("--placement takes 'auto' or 'single'")
    if placement == "auto" and kvm_cluster:
        raise ConfigError("--placement auto is for workshops: a kvm-hosts cluster needs one network")
    if placement == "auto" and subnet_id:
        raise ConfigError("--subnet-id pins one region: it excludes --placement auto")
    if placement is None:
        # Default for cloud workshops: spread over the geo's regions. One
        # region when the hosts must share a network or a subnet is given.
        placement = "single" if (kvm_cluster or subnet_id) else "auto"
    if (geo or allow_other_geo) and placement != "auto":
        raise ConfigError("--geo and --allow-other-geo spread over regions: not with one region "
                          "(--placement single, --subnet-id or a kvm-hosts profile)")
    if placement == "auto":
        from ..fleet.placement import geo_of, nearest_home_region
        from ..providers.aws import REGION_ENV

        # Home region (portal, operator, first labs): the one asked for, else
        # the nearest in the geo. An explicit home also names the geo.
        region = region or os.environ.get(REGION_ENV) or (nearest_region or nearest_home_region)(geo)
        if not geo and geo_of(region):
            geo = geo_of(region)
    provider: dict[str, Any] = {
        "type": "aws",
        "count": count,
        "region": region or default_region(),
        # Students reach a lab only through the player: without it, operator-only.
        "student_access": "operator" if kvm_cluster or not player else "open",
        "ttl_hours": ttl_hours,
    }
    if placement == "auto":
        provider["placement"] = "auto"
        if geo:
            provider["geo"] = geo
        if allow_other_geo:
            provider["allow_other_geo"] = True
    if kvm_cluster:
        provider["host_to_host"] = True
        portal = False
    if instance_type:
        provider["instance_type"] = instance_type
    else:
        provider["instance_tier"] = instance_tier or "recommended"
    if subnet_id:
        provider["subnet_id"] = subnet_id
    else:
        itype, _ = resolve_instance_type(profile=profile, instance_type=instance_type,
                                         instance_tier=provider.get("instance_tier"))
        finder = default_subnet or AwsHostProvider().default_subnet
        # With placement the home region may hold only the portal and operator:
        # its subnet need not offer the lab type.
        provider["subnet_id"] = finder(provider, instance_type="" if placement == "auto" else itype)
    lab: dict[str, Any] = {"dir": LAB_DIR, "profile": profile, "target": "baremetal",
                           "concurrency": min(count, 8)}
    if lab_source:
        lab["source"] = lab_source
        if lab_branch:
            lab["branch"] = lab_branch
    out: dict[str, Any] = {
        "name": name or "{}-{}".format(profile, datetime.now().strftime("%Y%m%d-%H%M")),
        "lab": lab,
        "defaults": {"ssh_user": "ec2-user"},
        "provider": provider,
    }
    if portal:
        out["portal"] = {"enabled": True, "mode": "open",
                         "title": title or "{} workshop".format(profile)}
        if guide_url:
            out["portal"]["guide_url"] = guide_url
    if not kvm_cluster:
        # Students get a terminal on the host (and, on some labs, libvirt): one
        # root key per host, so root on one lab opens no other.
        provider["per_host_ssh_key"] = True
        if not player:
            out["player"] = False
        elif player_domain or (not test_mode and has_profile(profile)):
            # A player: block asks for the student UI (runs_player), so the
            # default domain only goes to profiles that have one to show.
            out["player"] = {"domain": player_domain or DEFAULT_PLAYER_DOMAIN}
    out["hosts"] = []
    return out


def remember_flags(path: Path, **flags: str | None) -> None:
    """Keep the flags given (ref, track_ref, images_bucket, provisioner) under ``lab:`` in
    *path*, so a resume with only ``-f`` runs with the same values."""
    given = {k: v for k, v in flags.items() if v}
    if not given:
        return
    data = yaml.safe_load(path.read_text())
    lab = data.setdefault("lab", {})
    if all(lab.get(k) == v for k, v in given.items()):
        return
    lab.update(given)
    save_yaml(path, data)


def uses_player(inventory: FleetInventory) -> bool:
    """The workshop runs the student UI (see ``runs_player``)."""
    from ..fleet.inventory import runs_player

    return runs_player(inventory)


def wait_for_labs(inventory: FleetInventory, inventory_path: Path, *, minutes: float,
                  echo: Any = click.echo, sleep: Any = time.sleep,
                  clock: Any = time.monotonic, spares: int = 0,
                  failed_out: list[str] | None = None) -> tuple[str, list[str]]:
    """Poll every lab until all are complete: ``("ok", [])``, ``("failed", ids)``
    as soon as one fails, or ``("timeout", ids still building)``.

    With *spares* a failure is not final while at most *spares* labs failed:
    the wait goes on until every lab is ok or failed, then returns the failed.
    *failed_out*, when given, receives the failed ids of the last poll (on a
    timeout they are among the ids returned, mixed with the slow ones)."""
    from ..fleet.deploy import apply_status_to_job
    from ..fleet.job import job_path_for, load_job, save_job
    from ..fleet import portal
    from ..fleet.portal import host_progress
    from ..fleet.status import fleet_status

    job_file = job_path_for(inventory_path)
    deadline = clock() + minutes * 60
    # The instructor page lists the labs still building (never ready: publishing
    # stays at the end of fleet up) and shows their progress on every poll.
    with_portal = bool(inventory.portal and inventory.portal.enabled)
    listed = False
    while True:
        statuses = fleet_status(inventory, inventory.hosts, concurrency=fanout_width(len(inventory.hosts)))
        job = None
        if job_file.is_file():
            # Unreachable hosts are still installing rodeo, not failed deploys.
            job = apply_status_to_job(load_job(job_file), [st for st in statuses if st.ok])
            save_job(job, job_file)
        by_id = {st.id: st for st in statuses}
        progress = {h.id: host_progress(by_id[h.id], job.hosts.get(h.id) if job else None)
                    for h in inventory.hosts}
        failed = [hid for hid, p in progress.items() if p["state"] == "failed"]
        building = [hid for hid, p in progress.items() if p["state"] != "ok"]
        if failed_out is not None:
            failed_out[:] = failed
        if with_portal:
            # Labs already ok may be published: re-importing them would unpublish them.
            records = [] if listed else portal.building_records(inventory, building)
            try:
                portal.push_progress(inventory, progress, records)
                listed = True
            except ConfigError as exc:
                echo(f"  warning: portal progress update failed: {exc}")
        echo("  {}  ready {}/{}  {}".format(
            time.strftime("%H:%M"), len(progress) - len(building), len(progress),
            ", ".join("{} {} {}/{}".format(hid, progress[hid]["current"] or "?",
                                           progress[hid]["done"], progress[hid]["total"])
                      for hid in building)))
        if failed and (len(failed) > spares or len(failed) == len(building)):
            return "failed", failed
        if not building:
            return "ok", []
        if clock() >= deadline:
            return "timeout", building
        sleep(POLL_SECONDS)


@click.command("up")
@click.option("-f", "--file", "inventory_path", type=click.Path(dir_okay=False, path_type=Path),
              default=Path("workshop.yaml"), show_default=True,
              help="Inventory to deploy. With --profile it is written first and must not exist yet.")
@click.option("--profile", default=None, help="Lab profile on every host (e.g. virt-workshop).")
@click.option("--count", default=None, type=click.IntRange(1, 200), help="Number of labs (hosts).")
@click.option("--spares", default=None, type=click.IntRange(0, 200),
              help="Extra labs on top of --count (default: 0). Up to this many labs may fail: "
                   "fleet up terminates them and goes on with the rest (docs/fleet.md).")
@click.option("--name", default=None, help="Workshop name, tags its AWS resources (default: <profile>-<date>).")
@click.option("--region", default=None,
              help="AWS home region: the portal and operator, and the first labs (default: the "
                   "nearest; with --placement single, RODEO_AWS_REGION, else eu-north-1).")
@click.option("--instance-type", default=None, help="EC2 instance type (default: the profile's --instance-tier).")
@click.option("--instance-tier", default=None, type=click.Choice(["budget", "recommended", "performance"]),
              help="Size from the profile's catalog when --instance-type is not given (default: recommended).")
@click.option("--subnet-id", default=None, help="Subnet (default: the region's default VPC public subnet).")
@click.option("--placement", type=click.Choice(["auto", "single"]), default=None,
              help="auto (default): spread the labs over the regions of a geo with room for them, "
                   "m8id regions first, reserving capacity first (docs/fleet.md). single: all in "
                   "--region (the default with --subnet-id and for kvm-hosts).")
@click.option("--geo", type=click.Choice(["emea", "apac", "americas"]), default=None,
              help="With --placement auto: the regions to use (default: the geo nearest you).")
@click.option("--allow-other-geo", is_flag=True, default=False,
              help="With --placement auto: use other geos when this one is full.")
@click.option("--ttl-hours", default=None, type=float,
              help="Dead-man switch: every host is terminated after this many hours (default: 6).")
@click.option("--no-deadman", is_flag=True, default=False,
              help="No dead-man switch: hosts live until `rodeo fleet destroy`. kvm-hosts profiles only.")
@click.option("--portal/--no-portal", default=True, show_default=True,
              help="Student claim portal (students claim a lab with a workshop code).")
@click.option("--title", default=None, help="Portal title (default: '<profile> workshop').")
@click.option("--guide-url", default=None, help="Workshop guide the portal links to.")
@click.option("--player-domain", default=None, metavar="ZONE",
              help="DNS zone in Route 53 for the student UI names and certificate "
                   f"(default: {DEFAULT_PLAYER_DOMAIN}; the zone must be in the AWS account).")
@click.option("--test-mode", is_flag=True, default=False,
              help="Student UI without a domain: sslip.io names and a certificate browsers do not "
                   "trust. For testing only, never for students.")
@click.option("--no-player", "no_player", is_flag=True, default=False,
              help="No student UI on this fleet (students get the UI URLs and passwords instead).")
@click.option("-j", "--concurrency", default=None, type=click.IntRange(1, 64),
              help="Parallel deploys (default: lab.concurrency).")
@click.option("--wait-minutes", default=90, show_default=True, type=click.IntRange(1, 1440),
              help="Give up waiting for the labs after this long.")
@click.option("--ref", default=None, metavar="GIT_REF", help="rodeo-cli ref the hosts run (as fleet deploy --ref).")
@click.option("--track-ref", default=None, metavar="SHA",
              help="Track commit the lab player pins (40 hex). Needed when the workshop runs the player.")
@click.option("--images-bucket", default=None, metavar="BUCKET",
              help="Private S3 bucket with lab images: fetched on every lab once it is ready "
                   "(as fleet lab-images --run); for suse-telco, before the deploy, which needs "
                   "the SL Micro base image.")
@click.option("--provisioner", type=click.Choice(["ansible", "lever"]), default=None,
              help="Who builds each lab's VMs, disks and networks: ansible (default) or lever "
                   "(opt-in, profiles that support it). Kept in workshop.yaml as lab.provisioner.")
@click.option("--trust-source", "trust_source_flag", is_flag=True, default=False,
              help="Approve the workshop's git lab.source (as fleet deploy --trust-source).")
@click.pass_context
def fleet_up_cmd(ctx: click.Context, inventory_path: Path, profile: str | None, count: int | None,
                 name: str | None, region: str | None, instance_type: str | None,
                 instance_tier: str | None, subnet_id: str | None, ttl_hours: float | None,
                 no_deadman: bool, portal: bool, title: str | None, guide_url: str | None,
                 concurrency: int | None, wait_minutes: int, ref: str | None,
                 track_ref: str | None = None, images_bucket: str | None = None,
                 trust_source_flag: bool = False, player_domain: str | None = None,
                 no_player: bool = False, placement: str | None = None, geo: str | None = None,
                 allow_other_geo: bool = False, test_mode: bool = False,
                 spares: int | None = None, provisioner: str | None = None) -> None:
    """Provision, deploy and open a whole workshop: one command, start to finish."""
    from .fleet_cmd import (_approve_source, console, fleet_access_cmd, fleet_cert_cmd,
                            fleet_deploy_cmd, fleet_deprovision_cmd, fleet_diagnose_cmd,
                            fleet_dns_cmd, fleet_lab_images_cmd, fleet_open_access_cmd,
                            fleet_player_setup_cmd, fleet_provision_cmd)
    from .fleet_portal_cmd import portal_info_cmd, portal_publish_cmd, portal_up_cmd

    if test_mode and player_domain:
        raise click.UsageError("--player-domain and --test-mode exclude each other")
    # Checked before they are kept in the file: a bad value there would break every later load.
    if track_ref and not SHA_RE.match(track_ref):
        console.print("[red]✗  --track-ref takes a commit SHA (40 hex)[/red]")
        raise SystemExit(1)
    if ref:
        from ..install_source import validate_ref

        try:
            ref = validate_ref(ref)
        except ConfigError as exc:
            console.print(f"[red]✗  {escape(str(exc))}[/red]")
            raise SystemExit(1)
    given = {k: v for k, v in ctx.params.items() if k in _BUILD_FLAGS and v not in (None, False)}
    if inventory_path.exists():
        if given:
            raise click.UsageError(
                f"{inventory_path} already exists: resume it with `rodeo fleet up -f {inventory_path}`, "
                "or write a new one with -f <new path> (--{} only describe a new workshop)".format(
                    ", --".join(k.replace("_", "-") for k in given)))
    else:
        if not profile or not count:
            raise click.UsageError(f"{inventory_path} does not exist: give --profile and --count "
                                   "to write it, or -f <existing workshop.yaml>")
        if count + (spares or 0) > 200:
            raise click.UsageError(f"--count {count} plus --spares {spares} is {count + spares} labs; "
                                   "a workshop holds at most 200")
        from ..labseed import canonical_profile

        profile = canonical_profile(profile)
        if no_deadman:
            from ..fleet.inventory import profile_plan_type
            from ..providers.deadman import NO_DEADMAN_TYPES

            if ttl_hours is not None:
                raise click.UsageError("--no-deadman and --ttl-hours exclude each other")
            if profile_plan_type(profile) not in NO_DEADMAN_TYPES:
                raise click.UsageError(
                    f"--no-deadman is only for {', '.join(sorted(NO_DEADMAN_TYPES))} profiles; "
                    f"'{profile}' keeps the dead-man switch (longer run: --ttl-hours, at most 168)")
        try:
            ttl: float | str = "off" if no_deadman else (6 if ttl_hours is None else ttl_hours)
            data = build_inventory(profile=profile, count=count + (spares or 0), name=name, region=region,
                                   instance_type=instance_type, instance_tier=instance_tier,
                                   subnet_id=subnet_id, ttl_hours=ttl,
                                   portal=portal, title=title, guide_url=guide_url,
                                   player_domain=player_domain, player=not no_player,
                                   test_mode=test_mode,
                                   placement=placement, geo=geo, allow_other_geo=allow_other_geo)
        except ConfigError as exc:
            console.print(f"[red]✗  {escape(str(exc))}[/red]")
            raise SystemExit(1)
        if spares:
            data["provider"]["spares"] = spares
        inventory_path.parent.mkdir(parents=True, exist_ok=True)
        save_yaml(inventory_path, data)
        console.print(f"\n  Wrote [cyan]{inventory_path}[/cyan] ({data['name']}, {count} lab(s)"
                      f"{' + %d spare(s)' % spares if spares else ''}, "
                      f"{data['provider']['region']})")

    remember_flags(inventory_path, ref=ref, track_ref=track_ref, images_bucket=images_bucket,
                   provisioner=provisioner)

    def step(text: str) -> None:
        console.print(f"\n[bold cyan]==> {text}[/bold cyan]")

    try:
        inventory = load_inventory(inventory_path)
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)
    # A flag not given on a resume comes from the file (remember_flags kept the given ones).
    track_ref, images_bucket = inventory.track_ref, inventory.images_bucket
    # Before provisioning: an unapproved git lab.source would only be refused at deploy.
    from ..fleet.deploy import require_trusted_source

    _approve_source(inventory, trust_source_flag)
    try:
        require_trusted_source(inventory)
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)
    with_portal = bool(inventory.portal and inventory.portal.enabled)
    with_player = uses_player(inventory)
    # Before provisioning, not after an hour of deploy: the profile must say
    # what the student UI shows, and a track must be pinned.
    if with_portal:
        from ..fleet.portal import require_player_for_portal

        try:
            require_player_for_portal(inventory)
        except ConfigError as exc:
            console.print(f"[red]✗  {escape(str(exc))}[/red]")
            raise SystemExit(1)
    if with_player:
        from ..fleet.player import require_safe_student_access, require_track_ref

        try:
            track_ref = require_track_ref(inventory, track_ref)
            require_safe_student_access(inventory)
        except ConfigError as exc:
            console.print(f"[red]✗  {escape(str(exc))}[/red]")
            raise SystemExit(1)
        if inventory.player is None:
            if not test_mode:
                console.print("[red]✗  this workshop has no player.domain: set it (or --player-domain "
                              "<zone> for a new workshop), or run in sslip.io test mode with "
                              "--test-mode[/red]")
                raise SystemExit(1)
            console.print("[yellow]⚠  --test-mode: the student UI runs in test mode (sslip.io names, a "
                          "certificate browsers do not trust), so the lab tabs stay blank until each "
                          "name is accepted. Not for students.[/yellow]")
        else:
            from ..fleet import dns

            domain = inventory.player.domain
            if test_mode:
                console.print(f"[red]✗  --test-mode, but {inventory_path} sets player.domain {domain}: "
                              "remove it from the file to run in test mode[/red]")
                raise SystemExit(1)
            try:
                dns.find_zone(dns.route53_client(), domain)
            except ConfigError as exc:
                console.print(f"[red]✗  {escape(str(exc))}[/red]")
                console.print(f"  Set player.domain in {inventory_path} to a zone in this account, or "
                              f"delete {inventory_path} and rerun with --player-domain <zone> or --test-mode.")
                raise SystemExit(1)
    elif inventory.provider and not inventory.player_disabled:
        console.print("[dim]  No student UI on this fleet (kvm-hosts, or a cloud without it yet).[/dim]")
    from ..fleet.lab_images import stages_before_deploy
    from ..hooks import operation

    images_early = bool(images_bucket) and stages_before_deploy(inventory.lab_profile)
    # One operation: the provision and deploy invoked below reuse it.
    with operation(inventory_path, "fleet.up"):
        if inventory.provider is not None:
            step("Provision")
            ctx.invoke(fleet_provision_cmd, inventory_path=inventory_path, host_ids=(), output_fmt="text",
                       no_wait_ssh=False, no_write=False, no_portal=False)
            inventory = load_inventory(inventory_path)  # the hosts provision just wrote
        if images_early:
            step("Lab images (the deploy needs them)")
            ctx.invoke(fleet_lab_images_cmd, inventory_path=inventory_path, bucket=images_bucket,
                       prefix="images/", seconds=3600, run=False, concurrency=fanout_width(len(inventory.hosts)))
        step("Deploy")
        ctx.invoke(fleet_deploy_cmd, inventory_path=inventory_path, labels=(), host_ids=(),
                   concurrency=concurrency, output_fmt="text", force=False, ref=ref)
    if with_portal:
        step("Portal")
        ctx.invoke(portal_up_cmd, inventory_path=inventory_path, no_wait=False)

    step(f"Wait for the labs (up to {wait_minutes} min)")
    inventory = load_inventory(inventory_path)
    spare_count = int((inventory.provider or {}).get("spares") or 0)
    failed_ids: list[str] = []
    outcome, hosts = wait_for_labs(inventory, inventory_path, minutes=wait_minutes, spares=spare_count,
                                   failed_out=failed_ids)
    slow: list[str] = []
    if outcome == "timeout" and failed_ids and len(failed_ids) <= spare_count:
        # A failed lab within the spares is dropped even when another one is only slow.
        slow = [h for h in hosts if h not in failed_ids]
        outcome, hosts = "failed", list(failed_ids)
    if outcome == "failed" and len(hosts) <= spare_count:
        # Within the spares: the failed labs go (out of the portal and the
        # file) and the workshop goes on with the rest.
        step(f"Drop {len(hosts)} failed lab(s), {spare_count} spare(s)")
        console.print(f"  [yellow]⚠  {', '.join(hosts)}: failed, terminated; the spares cover them[/yellow]")
        # The evidence (e.g. harvester-stall-*.log) reaches the laptop before the host goes.
        try:
            ctx.invoke(fleet_diagnose_cmd, inventory_path=inventory_path, labels=(), host_ids=tuple(hosts),
                       concurrency=fanout_width(len(inventory.hosts)), output_fmt="text", failed_only=False, outdir_opt=None, lines=500)
        except (Exception, SystemExit) as exc:  # noqa: BLE001 - collection must not stop the drop
            console.print(f"  [yellow]⚠  could not collect diagnostics ({exc}); dropping anyway[/yellow]")
        ctx.invoke(fleet_deprovision_cmd, inventory_path=inventory_path, host_ids=tuple(hosts), yes=True)
        inventory = load_inventory(inventory_path)
        left = {h.id for h in inventory.hosts}
        dropped = len([h for h in hosts if h not in left])
        hosts = [h for h in hosts if h in left]
        if dropped:
            # The spares are spent: a later resume must not provision replacements.
            data = yaml.safe_load(inventory_path.read_text())
            prov = data["provider"]
            prov["count"] = max(1, int(prov["count"]) - dropped)
            prov["spares"] = max(0, int(prov.get("spares") or 0) - dropped)
            save_yaml(inventory_path, data)
            inventory = load_inventory(inventory_path)
        # A lab the terminate missed must never reach the player or the portal.
        if hosts:
            console.print(f"  [red]✗  {', '.join(hosts)}: still in {inventory_path} after the "
                          "terminate[/red]")
        outcome = "failed" if hosts else "ok"
        if slow:
            # A failed lab the terminate missed was reported just above.
            outcome, hosts = "timeout", slow
    if outcome != "ok":
        what = "failed" if outcome == "failed" else f"not ready after {wait_minutes} min"
        console.print(f"\n  [red]✗  {', '.join(hosts)}: {what}[/red]")
        console.print(f"  Look:  [bold]rodeo fleet diagnose -f {inventory_path}[/bold]")
        console.print(f"  Fix:   [bold]rodeo fleet retry -f {inventory_path} --failed-only[/bold]")
        console.print(f"  Then:  [bold]rodeo fleet up -f {inventory_path}[/bold] (finished steps are skipped)\n")
        raise SystemExit(1)

    if images_bucket and not images_early:
        step("Lab images")
        ctx.invoke(fleet_lab_images_cmd, inventory_path=inventory_path, bucket=images_bucket,
                   prefix="images/", seconds=6 * 3600, run=True, concurrency=fanout_width(len(inventory.hosts)))
    if with_player:
        if inventory.player is not None:
            step(f"Lab names in {inventory.player.domain}")
            ctx.invoke(fleet_dns_cmd, inventory_path=inventory_path, do_delete=False, host_ids=(),
                       output_fmt="text")
            step(f"Certificate for *.{inventory.player.domain}")
            ctx.invoke(fleet_cert_cmd, inventory_path=inventory_path)  # reuses a valid one
        step("Lab player")
        ctx.invoke(fleet_player_setup_cmd, inventory_path=inventory_path, track_ref=track_ref,
                   concurrency=fanout_width(len(inventory.hosts)), output_fmt="text")
        inventory = load_inventory(inventory_path)

    if with_player and inventory.student_access == "open":
        step("Open the lab UIs to students")
        ctx.invoke(fleet_open_access_cmd, inventory_path=inventory_path, close=False,
                   concurrency=fanout_width(len(inventory.hosts)), output_fmt="text")
    if with_portal:
        step("Publish the labs")
        ctx.invoke(portal_publish_cmd, inventory_path=inventory_path, concurrency=fanout_width(len(inventory.hosts)),
                   output_fmt="text", watch=False, interval=60)
        ctx.invoke(portal_info_cmd, inventory_path=inventory_path, output_fmt="text")
    else:
        ctx.invoke(fleet_access_cmd, inventory_path=inventory_path, labels=(), host_ids=(),
                   output_fmt="text")
    console.print(f"  [green]✓[/green]  {inventory.name} is ready.")
    console.print(f"  Teardown: [bold]rodeo fleet destroy -f {inventory_path} --yes[/bold]\n")
