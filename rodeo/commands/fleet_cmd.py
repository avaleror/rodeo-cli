"""rodeo fleet — fan-out doctor/status/deploy across workshop KVM hosts."""
from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import click
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from ..config import ConfigError
from ..hooks import begin_operation
from ..fleet.access import access_payload, fleet_access
from ..fleet.deploy import fleet_deploy, refresh_job_from_status, results_payload
from ..fleet.diagnose import (
    diagnose_outdir,
    diagnose_payload,
    fleet_diagnose,
    select_diagnose_hosts,
)
from ..fleet.doctor import fleet_doctor
from ..fleet.inventory import (
    FleetInventory,
    load_inventory,
    parse_label_opts,
    require_deploy_config,
    select_hosts,
)
from ..fleet.job import job_path_for, load_job
from ..fleet.provision import (
    deprovision_payload,
    fleet_deprovision,
    fleet_provision,
    provision_payload,
)
from ..fleet.portal import (
    claimed_labs,
    deprovision_portal,
    pick_unclaimed,
    portal_live,
    portal_status,
    provision_portal,
    remove_labs,
    set_claiming,
)
from ..fleet.status import failed_up_exit, fleet_status
from ..fleet.student_access import fleet_open_access, open_access_payload
from ..install_source import resolve_install_source

console = Console()


@click.group("fleet")
def fleet_cmd() -> None:
    """Fan-out checks and deploys across workshop KVM hosts (OpenSSH)."""


def _file_label_host(fn):
    fn = click.option(
        "-f",
        "--file",
        "inventory_path",
        required=True,
        type=click.Path(exists=True, dir_okay=False, path_type=Path),
        help="Path to workshop.yaml inventory.",
    )(fn)
    fn = click.option(
        "--label",
        "labels",
        multiple=True,
        metavar="KEY=VALUE",
        help="Filter hosts by label (repeatable, AND).",
    )(fn)
    fn = click.option(
        "--host",
        "host_ids",
        multiple=True,
        metavar="ID",
        help="Limit to host id (repeatable).",
    )(fn)
    return fn


def _output_opt(fn):
    return click.option(
        "--output",
        "output_fmt",
        type=click.Choice(["text", "json"], case_sensitive=False),
        default="text",
        show_default=True,
        help="Output format.",
    )(fn)


def _concurrency_opt(default: int | None = 8):
    def deco(fn):
        return click.option(
            "-j",
            "--concurrency",
            default=default,
            show_default=default is not None,
            type=click.IntRange(1, 64),
            help="Max parallel SSH sessions "
            + ("(default: lab.concurrency or 4 for deploy)." if default is None else ""),
        )(fn)

    return deco


def _with_ref(inventory: FleetInventory, ref: str | None) -> FleetInventory:
    """Apply ``--ref``, repointing the installer at the same ref it checks out.

    Only a *configured* ``lab.install_url`` is carried over: leaving the
    resolved default in place would fetch install.sh from main while checking
    out the ref — the same class of bug in a subtler form. Exits 1 on an
    invalid ref, before any host is contacted.
    """
    if not ref:
        return inventory
    override: dict[str, str] = {"ref": ref}
    if inventory.install_url_explicit:
        override["install_url"] = inventory.install_url
    try:
        install_url, resolved_ref = resolve_install_source(override)
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)
    return replace(inventory, install_url=install_url, ref=resolved_ref)


def _load_selection(
    inventory_path: Path,
    labels: tuple[str, ...],
    host_ids: tuple[str, ...],
):
    inventory = load_inventory(inventory_path)
    hosts = select_hosts(
        inventory,
        ids=list(host_ids) or None,
        labels=parse_label_opts(labels) or None,
    )
    return inventory, hosts


@fleet_cmd.command("doctor")
@_output_opt
@_concurrency_opt(8)
@_file_label_host
def fleet_doctor_cmd(
    inventory_path: Path,
    labels: tuple[str, ...],
    host_ids: tuple[str, ...],
    concurrency: int,
    output_fmt: str,
) -> None:
    """Run ``rodeo doctor --output json`` on each selected host."""
    try:
        inventory, hosts = _load_selection(inventory_path, labels, host_ids)
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)

    results = fleet_doctor(inventory, hosts, concurrency=concurrency)
    payload = {
        "workshop": inventory.name,
        "hosts": [
            {"id": r.id, "ok": r.ok, "error": r.error, "report": r.report}
            for r in results
        ],
    }

    if output_fmt == "json":
        click.echo(json.dumps(payload, indent=2, sort_keys=True))
    else:
        table = Table(title=f"Fleet doctor — {inventory.name}", show_header=True)
        table.add_column("id", style="bold")
        table.add_column("ok")
        table.add_column("profile")
        table.add_column("cpus")
        table.add_column("detail", overflow="fold")
        for r in results:
            if r.ok and r.report:
                host = r.report.get("host") or {}
                table.add_row(
                    r.id,
                    "[green]yes[/green]",
                    str(r.report.get("recommended_profile", "")),
                    str(host.get("cpus", "")),
                    "fits" if r.report.get("profile_fits") else "undersized",
                )
            else:
                table.add_row(r.id, "[red]no[/red]", "—", "—", (r.error or "")[:120])
        console.print()
        console.print(table)
        console.print()

    if any(not r.ok for r in results):
        raise SystemExit(1)


@fleet_cmd.command("status")
@_output_opt
@_concurrency_opt(8)
@_file_label_host
def fleet_status_cmd(
    inventory_path: Path,
    labels: tuple[str, ...],
    host_ids: tuple[str, ...],
    concurrency: int,
    output_fmt: str,
) -> None:
    """Run ``rodeo status --output json`` on each selected host (in lab.dir)."""
    try:
        inventory, hosts = _load_selection(inventory_path, labels, host_ids)
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)

    results = fleet_status(inventory, hosts, concurrency=concurrency)
    # Refresh job file if present so retry sees current states
    job_file = job_path_for(inventory_path)
    if job_file.is_file():
        try:
            job = load_job(job_file)
            refresh_job_from_status(
                inventory,
                hosts,
                job,
                inventory_path=inventory_path,
                concurrency=concurrency,
            )
        except ConfigError:
            pass

    payload = {
        "workshop": inventory.name,
        "lab_dir": inventory.lab_dir,
        "hosts": [
            {"id": r.id, "ok": r.ok, "error": r.error, "report": r.report}
            for r in results
        ],
    }

    if output_fmt == "json":
        click.echo(json.dumps(payload, indent=2, sort_keys=True))
    else:
        table = Table(title=f"Fleet status — {inventory.name}", show_header=True)
        table.add_column("id", style="bold")
        table.add_column("ok")
        table.add_column("lab")
        table.add_column("vip")
        table.add_column("phases", overflow="fold")
        table.add_column("detail", overflow="fold")
        for r in results:
            if r.ok and r.report:
                from ..service.status import cacheable_phase_progress

                done, total = cacheable_phase_progress(r.report.get("phases"))
                vip_ok = r.report.get("vip_reachable")
                vip = r.report.get("vip", "")
                vip_s = f"{vip} ({'up' if vip_ok else 'down'})" if vip else "—"
                up_exit = r.report.get("fleet_up_exit")
                failed = failed_up_exit(r.report)
                if failed is not None:
                    detail = f"[red]rodeo up exited {failed}[/red] (rodeo fleet diagnose)"
                elif up_exit is None and r.report.get("fleet_up_running"):
                    detail = "deploy running"
                else:
                    detail = ""
                table.add_row(
                    r.id,
                    "[red]failed[/red]" if failed is not None else "[green]yes[/green]",
                    str(r.report.get("name", "")),
                    vip_s,
                    f"{done}/{total}",
                    detail,
                )
            else:
                table.add_row(
                    r.id, "[red]no[/red]", "—", "—", "—", (r.error or "")[:120]
                )
        console.print()
        console.print(table)
        console.print()

    if any(not r.ok or failed_up_exit(r.report) is not None for r in results):
        raise SystemExit(1)


def _approve_source(inventory: FleetInventory, flag: bool) -> None:
    """Record approval of a git lab.source: --trust-source, or a yes on a terminal."""
    from ..config import is_source_trusted, trust_source

    url, branch = inventory.lab_source, inventory.lab_branch
    if not url or is_source_trusted(url, branch):
        return
    if not flag:
        if not sys.stdin.isatty():
            return  # fleet_deploy refuses with the actionable message
        console.print(f"[yellow]Every host will clone {url}"
                      + (f" (branch {branch})" if branch else "")
                      + " and run its scripts as root. Trusted by URL and branch, not commit.[/yellow]")
        if not click.confirm("Trust this lab source?", default=False):
            return
    trust_source(url, branch)


@fleet_cmd.command("deploy")
@_output_opt
@_concurrency_opt(None)
@click.option(
    "--force",
    is_flag=True,
    default=False,
    help="Re-start even when remote phases are already complete.",
)
@click.option(
    "--ref",
    "ref",
    default=None,
    metavar="GIT_REF",
    help="Branch, tag or SHA of rodeo-cli to run on the hosts (overrides lab.ref). "
         "Forces the bootstrap even where rodeo is already installed — the only way "
         "a just-pushed commit reaches hosts that were bootstrapped earlier. "
         "Default: leave each host on the code it already has.",
)
@click.option(
    "--trust-source",
    "trust_source_flag",
    is_flag=True,
    default=False,
    help="Approve the workshop's git lab.source (URL and branch) on this machine: "
         "hosts clone it and run its scripts as root. Asked on a terminal otherwise.",
)
@_file_label_host
def fleet_deploy_cmd(
    inventory_path: Path,
    labels: tuple[str, ...],
    host_ids: tuple[str, ...],
    concurrency: int | None,
    output_fmt: str,
    force: bool,
    ref: str | None,
    trust_source_flag: bool = False,
) -> None:
    """Bootstrap, sync lab, and start ``rodeo up`` in tmux on each host.

    Returns after starts succeed; use ``rodeo fleet status`` to poll convergence.
    Writes ``<inventory>.job.yaml`` beside the inventory file.
    """
    try:
        inventory, hosts = _load_selection(inventory_path, labels, host_ids)
        require_deploy_config(inventory)
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)

    inventory = _with_ref(inventory, ref)
    _approve_source(inventory, trust_source_flag)
    begin_operation(inventory_path, "fleet.deploy")

    results, _job, job_path = fleet_deploy(
        inventory,
        hosts,
        inventory_path=inventory_path,
        concurrency=concurrency,
        force=force,
    )
    payload = results_payload(inventory.name, results, job_path)

    if output_fmt == "json":
        click.echo(json.dumps(payload, indent=2, sort_keys=True))
    else:
        table = Table(title=f"Fleet deploy — {inventory.name}", show_header=True)
        table.add_column("id", style="bold")
        table.add_column("state")
        table.add_column("tmux")
        table.add_column("detail", overflow="fold")
        for r in results:
            style = {
                "running": "cyan",
                "skipped": "green",
                "failed": "red",
            }.get(r.state, "white")
            table.add_row(
                r.id,
                f"[{style}]{r.state}[/{style}]",
                r.tmux or "—",
                (r.error or r.detail or "")[:120],
            )
        console.print()
        console.print(table)
        console.print(f"\n  Job file: [cyan]{job_path}[/cyan]")
        console.print(
            "  Poll: [bold]rodeo fleet status -f "
            f"{inventory_path}[/bold]\n"
        )

    if any(not r.ok for r in results):
        raise SystemExit(1)


@fleet_cmd.command("retry")
@_output_opt
@_concurrency_opt(None)
@click.option(
    "--failed-only/--all-selected",
    default=True,
    help="Retry only hosts marked failed in the job file (default), "
    "or all hosts matching --label/--host.",
)
@click.option(
    "--ref",
    "ref",
    default=None,
    metavar="GIT_REF",
    help="Branch, tag or SHA of rodeo-cli to run on the hosts (overrides lab.ref). "
         "Forces the bootstrap even where rodeo is already installed — the only way "
         "a just-pushed commit reaches hosts that were bootstrapped earlier. "
         "Default: leave each host on the code it already has.",
)
@_file_label_host
def fleet_retry_cmd(
    inventory_path: Path,
    labels: tuple[str, ...],
    host_ids: tuple[str, ...],
    concurrency: int | None,
    output_fmt: str,
    failed_only: bool,
    ref: str | None,
) -> None:
    """Re-run deploy for failed (or selected) hosts; updates the job file."""
    try:
        inventory, selected = _load_selection(inventory_path, labels, host_ids)
        require_deploy_config(inventory)
        job_file = job_path_for(inventory_path)
        job = load_job(job_file)
        # Refresh states from live status before choosing failures
        refresh_job_from_status(
            inventory,
            selected,
            job,
            inventory_path=inventory_path,
            concurrency=concurrency or inventory.deploy_concurrency,
        )
        job = load_job(job_file)
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)

    inventory = _with_ref(inventory, ref)

    if failed_only:
        failed = set(job.failed_ids())
        hosts = [h for h in selected if h.id in failed]
        if not hosts:
            console.print("[green]No failed hosts to retry.[/green]")
            if output_fmt == "json":
                click.echo(
                    json.dumps(
                        {"workshop": inventory.name, "hosts": [], "job_file": str(job_file)},
                        indent=2,
                    )
                )
            raise SystemExit(0)
    else:
        hosts = selected
    begin_operation(inventory_path, "fleet.retry")

    results, _job, job_path = fleet_deploy(
        inventory,
        hosts,
        inventory_path=inventory_path,
        concurrency=concurrency,
        force=True,
        merge_job=job,
    )
    payload = results_payload(inventory.name, results, job_path)

    if output_fmt == "json":
        click.echo(json.dumps(payload, indent=2, sort_keys=True))
    else:
        table = Table(title=f"Fleet retry — {inventory.name}", show_header=True)
        table.add_column("id", style="bold")
        table.add_column("state")
        table.add_column("detail", overflow="fold")
        for r in results:
            table.add_row(r.id, r.state, (r.error or r.detail or "")[:120])
        console.print()
        console.print(table)
        console.print(f"\n  Job file: [cyan]{job_path}[/cyan]\n")

    if any(not r.ok for r in results):
        raise SystemExit(1)


@fleet_cmd.command("access")
@_output_opt
@_file_label_host
def fleet_access_cmd(
    inventory_path: Path,
    labels: tuple[str, ...],
    host_ids: tuple[str, ...],
    output_fmt: str,
) -> None:
    """Print student UI URLs (Harvester / Rancher DNAT). Never prints passwords."""
    try:
        inventory, hosts = _load_selection(inventory_path, labels, host_ids)
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)

    rows = fleet_access(inventory, hosts)
    payload = access_payload(inventory.name, rows)

    if output_fmt == "json":
        click.echo(json.dumps(payload, indent=2, sort_keys=True))
    else:
        table = Table(title=f"Fleet access — {inventory.name}", show_header=True)
        table.add_column("id", style="bold")
        extra = list(inventory.ui_ports)
        show_hv = any(r.harvester_url for r in rows) or not extra
        show_rn = any(r.rancher_url for r in rows) or not extra
        if show_hv:
            table.add_column("Harvester")
        if show_rn:
            table.add_column("Rancher")
        for name in extra:
            table.add_column(name)
        table.add_column("note", overflow="fold")
        for r in rows:
            cells = [r.id]
            if show_hv:
                cells.append(r.harvester_url or "—")
            if show_rn:
                cells.append(r.rancher_url or "—")
            cells += [r.other_urls.get(name, "—") for name in extra]
            table.add_row(*cells, (r.note or "")[:80])
        console.print()
        console.print(table)
        console.print(
            "\n  [dim]Passwords stay on each host in ~/.rodeo/secrets.yaml[/dim]\n"
        )


@fleet_cmd.command("diagnose")
@_output_opt
@_concurrency_opt(8)
@click.option(
    "--failed-only/--all-selected",
    default=True,
    help="Collect only failed/problematic hosts (default), or every selected host.",
)
@click.option(
    "-o",
    "--outdir",
    "outdir_opt",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="Local directory for artifacts (default: <inventory>.diagnose-<utc>).",
)
@click.option(
    "--lines",
    default=500,
    show_default=True,
    type=click.IntRange(50, 20000),
    help="Tail lines per remote log file.",
)
@_file_label_host
def fleet_diagnose_cmd(
    inventory_path: Path,
    labels: tuple[str, ...],
    host_ids: tuple[str, ...],
    concurrency: int,
    output_fmt: str,
    failed_only: bool,
    outdir_opt: Path | None,
    lines: int,
) -> None:
    """Collect remote status JSON + log tails onto the laptop for forensics.

    Pulls ``rodeo status --output json``, ``~/.rodeo/logs/*.log`` tails,
    phase state YAML, and optional tmux pane capture. Writes one directory
    per host under ``-o`` / the default diagnose folder.
    """
    try:
        inventory, hosts = _load_selection(inventory_path, labels, host_ids)
        hosts, job, _ = select_diagnose_hosts(
            hosts,
            inventory=inventory,
            inventory_path=inventory_path,
            failed_only=failed_only,
            concurrency=concurrency,
            timeout=120.0,
        )
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)

    if not hosts:
        console.print("[green]No hosts need diagnose (nothing failed).[/green]")
        if output_fmt == "json":
            click.echo(
                json.dumps(
                    {
                        "workshop": inventory.name,
                        "outdir": None,
                        "hosts": [],
                    },
                    indent=2,
                )
            )
        raise SystemExit(0)

    outdir = diagnose_outdir(inventory_path, outdir_opt)
    results, outdir = fleet_diagnose(
        inventory,
        hosts,
        inventory_path=inventory_path,
        outdir=outdir,
        concurrency=concurrency,
        lines=lines,
        job=job,
    )
    payload = diagnose_payload(inventory.name, outdir, results)

    if output_fmt == "json":
        click.echo(json.dumps(payload, indent=2, sort_keys=True))
    else:
        table = Table(title=f"Fleet diagnose — {inventory.name}", show_header=True)
        table.add_column("id", style="bold")
        table.add_column("collect")
        table.add_column("attention")
        table.add_column("phases", overflow="fold")
        table.add_column("detail", overflow="fold")
        for r in results:
            phases = ",".join(r.failed_phases) if r.failed_phases else "—"
            detail = r.error or r.job_error or r.status_error or ""
            table.add_row(
                r.id,
                "[green]ok[/green]" if r.ok else "[red]fail[/red]",
                "[yellow]yes[/yellow]" if r.needs_attention else "no",
                phases,
                detail[:100],
            )
        console.print()
        console.print(table)
        console.print(f"\n  Artifacts: [cyan]{outdir}[/cyan]")
        console.print(
            "  Per host: status.json, logs/, meta/ "
            "(state YAML, tmux pane), summary.json\n"
        )

    # Exit 1 only when collection itself failed; phase errors are the
    # forensic payload (needs_attention) and still count as a successful pull.
    if any(not r.ok for r in results):
        raise SystemExit(1)


@fleet_cmd.command("provision")
@_output_opt
@click.option(
    "--no-wait-ssh",
    is_flag=True,
    default=False,
    help="Do not wait for SSH after instances are running.",
)
@click.option(
    "--no-write",
    is_flag=True,
    default=False,
    help="Do not merge hosts into workshop.yaml.",
)
@click.option(
    "--no-portal",
    is_flag=True,
    default=False,
    help="Skip the claim portal VM even when portal.enabled.",
)
@click.option(
    "--host",
    "host_ids",
    multiple=True,
    metavar="ID",
    help="Limit to host id (repeatable). Default: hosts: or provider.count.",
)
@click.option(
    "-f",
    "--file",
    "inventory_path",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Path to workshop.yaml inventory.",
)
def fleet_provision_cmd(
    inventory_path: Path,
    host_ids: tuple[str, ...],
    output_fmt: str,
    no_wait_ssh: bool,
    no_write: bool,
    no_portal: bool,
) -> None:
    """Create or reuse cloud KVM hosts (F4); merge into workshop.yaml.

    Requires ``provider:`` in the inventory (AWS F4a). Install optional deps:
    the ``[aws]`` extra (``pip install -e '.[aws]'`` in the checkout; docs/install.md).
    """
    try:
        inventory = load_inventory(inventory_path)
        begin_operation(inventory_path, "fleet.provision")
        if inventory.provider:
            pruned = _prune_cloud(inventory)
            if pruned and output_fmt != "json":
                ended = [r for r in pruned if r.id == "instance"]
                for r in ended:
                    console.print(f"  [yellow]![/yellow] {r.provider_id} {r.detail}")
                if len(pruned) > len(ended):
                    console.print(f"  [dim]pruned {len(pruned) - len(ended)} leftover security group(s) / "
                                  "key pair(s) of labs that are gone[/dim]")
        hosts = fleet_provision(
            inventory,
            inventory_path,
            host_ids=list(host_ids) or None,
            wait_ssh=not no_wait_ssh,
            write_inventory=not no_write,
            echo=(lambda _m: None) if output_fmt == "json" else console.print,
        )
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)

    # Claim portal VM (F5.2) after the labs: a portal failure never undoes them,
    # it reports and exits non-zero so a re-run converges.
    portal_error: str | None = None
    portal = inventory.portal
    if (portal and portal.enabled and not portal.host and not no_portal
            and not host_ids and not no_write):
        try:
            ph = provision_portal(inventory, inventory_path)
            if ph is not None:
                hosts = [*hosts, ph]
        except ConfigError as exc:
            portal_error = str(exc)

    payload = provision_payload(inventory.name, hosts, inventory_path=inventory_path)
    if output_fmt == "json":
        click.echo(json.dumps(payload, indent=2, sort_keys=True))
        return

    table = Table(title=f"Fleet provision — {inventory.name}", show_header=True)
    table.add_column("id", style="bold")
    table.add_column("action")
    table.add_column("ip")
    table.add_column("instance")
    table.add_column("expires (UTC)")
    for h in hosts:
        table.add_row(
            h.id,
            h.labels.get("provision_action", "—"),
            h.public_ip,
            h.provider_id or "—",
            h.labels.get("expires_at", "—"),
        )
    console.print()
    console.print(table)
    if not no_write:
        console.print(f"\n  Updated: [cyan]{inventory_path}[/cyan]")
    if any(h.labels.get("expires_at") == "never" for h in hosts):
        console.print(
            "  [bold yellow]⚠  No dead-man switch: these hosts bill until you run "
            f"rodeo fleet destroy -f {inventory_path} --yes[/bold yellow]"
        )
    else:
        console.print(
            "  Every host powers off and is terminated at its expiry (dead-man switch). "
            "Longer workshop: set provider.ttl_hours before provisioning."
        )
    console.print("  Next: [bold]rodeo fleet deploy -f …[/bold] then [bold]doctor[/bold]\n")
    if inventory.student_access == "open":
        console.print(
            "  [yellow]student_access: open[/yellow]: lab UI ports stay operator-only "
            "until every lab is up; then run [bold]rodeo fleet open-access -f …[/bold]\n"
        )
    if portal_error:
        console.print(f"  [red]✗  Portal VM: {portal_error}[/red]\n")
        raise SystemExit(1)
    if portal and portal.enabled and not no_portal:
        console.print("  Portal: [bold]rodeo fleet portal up -f …[/bold] then, once labs are "
                      "ready, [bold]rodeo fleet portal publish -f …[/bold]\n")


@fleet_cmd.command("deprovision")
@_output_opt
@click.option(
    "--yes",
    is_flag=True,
    default=False,
    help="Required — refuse to terminate without explicit confirmation.",
)
@click.option(
    "--keep-portal",
    is_flag=True,
    default=False,
    help="Leave the claim portal VM running (e.g. to keep the claim list).",
)
@click.option(
    "--host",
    "host_ids",
    multiple=True,
    metavar="ID",
    help="Limit to host id (repeatable).",
)
@click.option(
    "--unclaimed",
    metavar="N|all",
    default=None,
    help="Scale down: terminate N labs nobody claimed on the portal (or all of them). "
    "Unready labs go first, then free ones from the highest number down.",
)
@click.option(
    "--force",
    is_flag=True,
    default=False,
    help="With --host: also terminate labs a student has claimed on the portal.",
)
@click.option(
    "-f",
    "--file",
    "inventory_path",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Path to workshop.yaml inventory.",
)
def fleet_deprovision_cmd(
    inventory_path: Path,
    host_ids: tuple[str, ...],
    output_fmt: str,
    yes: bool,
    keep_portal: bool,
    unclaimed: str | None,
    force: bool,
) -> None:
    """Terminate ownership-tagged cloud instances for this workshop (F4).

    Also terminates the claim portal VM unless ``--keep-portal`` or ``--host``.
    With ``--host`` and a live portal, claimed labs are refused (``--force``
    overrides) and terminated labs are removed from the portal, so nobody can
    claim a dead lab. ``--unclaimed N|all`` picks the labs itself. Claiming is
    paused while labs are removed and reopened afterwards if it was open."""
    count: int | None = None
    if unclaimed is not None:
        if host_ids:
            console.print("[red]✗  Use --unclaimed or --host, not both.[/red]")
            raise SystemExit(1)
        if unclaimed != "all":
            if not unclaimed.isdigit() or int(unclaimed) < 1:
                console.print(f"[red]✗  --unclaimed takes a number of labs or 'all', got {unclaimed!r}.[/red]")
                raise SystemExit(1)
            count = int(unclaimed)
    if not yes:
        console.print(
            "[red]✗  Refusing to deprovision without --yes "
            "(destroys tagged cloud instances).[/red]"
        )
        raise SystemExit(1)
    portal_labs: list[str] = []
    portal_warning = ""
    reopen = False
    try:
        inventory = load_inventory(inventory_path)
        scale_down = bool(host_ids or unclaimed) and portal_live(inventory)
        if unclaimed and not scale_down:
            raise ConfigError("--unclaimed needs a running claim portal (portal: in workshop.yaml)")
        if scale_down:
            # Pause claiming first, then read the claims: nobody can claim a lab
            # between this check and its termination.
            status = portal_status(inventory)
            if status.get("open"):
                set_claiming(inventory, False)
                reopen = True
                status = portal_status(inventory)
            if unclaimed:
                host_ids = tuple(pick_unclaimed(status["labs"], count))
                if not host_ids:
                    console.print("[yellow]No unclaimed labs to remove.[/yellow]")
                    return
            elif not force:
                taken = claimed_labs(status["labs"], list(host_ids))
                if taken:
                    console.print(
                        f"[red]✗  Refusing: claimed by a student on the portal: {', '.join(taken)}.[/red]\n"
                        "    Check `rodeo fleet portal status`, or add --force to terminate them anyway."
                    )
                    raise SystemExit(1)
        begin_operation(inventory_path, "fleet.deprovision")
        results = fleet_deprovision(
            inventory,
            host_ids=list(host_ids) or None,
        )
        portal_removed = not host_ids and not keep_portal
        if portal_removed:
            results = [*results, *deprovision_portal(inventory, inventory_path)]
        # Terminated (or already gone) hosts leave the portal too: their records
        # would otherwise stay "free" and the next claim would get a dead lab.
        gone = [r.id for r in results if r.ok and r.id in host_ids]
        if scale_down and gone:
            try:
                portal_labs = remove_labs(inventory, gone)
            except ConfigError as exc:
                reopen = False  # dead labs still listed: claiming must stay closed
                portal_warning = (
                    f"terminated labs are still listed on the portal ({exc}). Claiming is "
                    "left closed: run `rodeo fleet portal up` to update the portal and re-run this."
                )
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)
    finally:
        if reopen:
            try:
                set_claiming(inventory, True)
            except ConfigError as exc:
                console.print(f"[yellow]⚠  could not reopen claiming ({exc}): "
                              "run `rodeo fleet portal open`.[/yellow]")

    dns_note = ""
    if inventory.player is not None:
        # Names of terminated labs leave the zone (only names rodeo marked for
        # this workshop). Best effort: the instances are already gone.
        gone_ids = [r.id for r in results if r.ok and r.id != "portal"]
        try:
            from ..fleet import dns as fleet_dns

            # With --keep-portal the portal keeps its name: only the labs' go.
            removed = fleet_dns.delete(inventory, host_ids=gone_ids if host_ids or not portal_removed else None)
            pruned = fleet_dns.prune(inventory.player.domain, default_region=fleet_dns._region(inventory))
            dns_note = f"removed {len(removed)} DNS name(s)"
            if pruned:
                dns_note += f", pruned {len(pruned)} of labs already gone"
        except Exception as exc:  # noqa: BLE001
            dns_note = f"DNS names not removed ({exc}): run `rodeo fleet dns --delete`"

    from ..fleet.local_cleanup import forget_cloud_hosts

    cleaned = forget_cloud_hosts(inventory.name, inventory_path, results, portal_removed=portal_removed)
    # Leftovers of earlier labs the dead-man switch ended. This workshop's own
    # instances are still shutting down, so its group is not touched here.
    results = [*results, *(_prune_cloud(inventory) if inventory.provider else [])]
    payload = deprovision_payload(inventory.name, results)
    payload["local_cleanup"] = cleaned
    if dns_note:
        payload["dns"] = dns_note
    if scale_down:
        payload["portal_removed_labs"] = portal_labs
        if portal_warning:
            payload["portal_warning"] = portal_warning
    if output_fmt == "json":
        click.echo(json.dumps(payload, indent=2, sort_keys=True))
    else:
        table = Table(title=f"Fleet deprovision — {inventory.name}", show_header=True)
        table.add_column("id", style="bold")
        table.add_column("ok")
        table.add_column("instance")
        table.add_column("detail", overflow="fold")
        for r in results:
            table.add_row(
                r.id,
                "[green]yes[/green]" if r.ok else "[red]no[/red]",
                r.provider_id or "—",
                (r.error or r.detail or "")[:100],
            )
        console.print()
        console.print(table)
        for line in cleaned:
            console.print(f"  [dim]local:[/dim] {line}")
        if dns_note:
            console.print(f"  [dim]dns:[/dim] {dns_note}")
        if portal_labs:
            console.print(f"  [dim]portal:[/dim] removed {len(portal_labs)} lab(s): {', '.join(portal_labs)}")
        if portal_warning:
            console.print(f"  [yellow]⚠  portal: {portal_warning}[/yellow]")
        console.print()

    if any(not r.ok for r in results):
        raise SystemExit(1)


@fleet_cmd.command("open-access")
@_output_opt
@_concurrency_opt(8)
@click.option(
    "--close",
    is_flag=True,
    default=False,
    help="Remove 0.0.0.0/0 again (back to operator-only).",
)
@click.option(
    "-f",
    "--file",
    "inventory_path",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Path to workshop.yaml inventory.",
)
def fleet_open_access_cmd(
    inventory_path: Path,
    close: bool,
    concurrency: int,
    output_fmt: str,
) -> None:
    """Open lab UI ports to the internet for students (needs student_access: open).

    Refuses unless every host has finished all phases and its Harvester /
    Rancher admin passwords are strong. The security group is shared by the
    whole workshop, so this always covers every host. Students come in through
    the player (443); SSH (22) stays operator-only and the old student SSH port
    (2222) is never opened. A later ``fleet provision`` closes the ports again.
    """
    try:
        inventory = load_inventory(inventory_path)
        result = fleet_open_access(inventory, close=close, concurrency=concurrency)
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)

    if output_fmt == "json":
        click.echo(json.dumps(open_access_payload(result), indent=2, sort_keys=True))
    elif result.action == "closed":
        console.print(
            f"\n  [green]✓[/green]  {inventory.name}: lab UI ports back to operator-only "
            f"({result.security_group})\n"
        )
    else:
        table = Table(title=f"Fleet open-access: {inventory.name}", show_header=True)
        table.add_column("id", style="bold")
        table.add_column("ready")
        table.add_column("reason", overflow="fold")
        for r in result.hosts:
            table.add_row(
                r.id,
                "[green]yes[/green]" if r.ready else "[red]no[/red]",
                r.reason or "",
            )
        console.print()
        console.print(table)
        ports = ", ".join(str(p) for p in result.ports)
        if result.action == "opened":
            console.print(
                f"\n  [yellow]⚠  Ports {ports} are now open to 0.0.0.0/0 on "
                f"{len(result.hosts)} host(s) ({result.security_group}).[/yellow]\n"
                "  Close with [bold]rodeo fleet open-access --close -f …[/bold]\n"
            )
        else:
            console.print(
                f"\n  [red]✗  Not opened: every host must be ready before ports {ports} "
                "are exposed.[/red]\n"
            )
    if result.action == "refused":
        raise SystemExit(1)


from .fleet_operator_cmd import operator_group  # noqa: E402
from .fleet_portal_cmd import portal_group  # noqa: E402
from .fleet_up_cmd import fleet_up_cmd  # noqa: E402

fleet_cmd.add_command(operator_group)
fleet_cmd.add_command(portal_group)
fleet_cmd.add_command(fleet_up_cmd)


# `rodeo fleet destroy`: the same command under the name people reach for first.
fleet_cmd.add_command(fleet_deprovision_cmd, name="destroy")


@fleet_cmd.command("player-setup")
@_output_opt
@_concurrency_opt(8)
@click.option("--track-ref", default=None,
              help="Track commit SHA to pin (40 hex). Only for a lab profile with a track.")
@click.option("--check-timeout", type=int, default=None,
              help="Seconds one chapter check may run on every lab (10-3600, default 120).")
@click.option("-f", "--file", "inventory_path", required=True,
              type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="Path to workshop.yaml inventory.")
def fleet_player_setup_cmd(inventory_path: Path, track_ref: str | None, check_timeout: int | None,
                           concurrency: int, output_fmt: str) -> None:
    """Install the rodeo player (the student UI) on every lab host (after `fleet deploy`).

    `fleet up` runs it for every workshop fleet. Then ``fleet open-access``
    opens 443 only and ``fleet portal publish`` gives each student's lab page
    an "Open your lab" link. A profile with a track needs ``--track-ref``.
    """
    from ..fleet.player import fleet_player_setup

    from ..ssh_key import per_host_ssh_key

    try:
        inventory = load_inventory(inventory_path)
        if not per_host_ssh_key(inventory.provider):
            console.print("[yellow]⚠  provider.per_host_ssh_key is off: every lab host shares one root "
                          "SSH key, so a student who gets root on one lab can reach the others. Turn it "
                          "on before provisioning a fleet that students use.[/yellow]")
        rows = fleet_player_setup(inventory, track_ref=track_ref, concurrency=concurrency,
                                  check_timeout=check_timeout)
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)
    if output_fmt == "json":
        click.echo(json.dumps([r.__dict__ for r in rows], indent=2))
    else:
        for r in rows:
            mark = "[green]✓[/green]" if r.ok else "[red]✗[/red]"
            detail = f"{r.player} ({r.chapters} chapters)" if r.ok else r.error
            console.print(f"{mark}  {r.id:<16} {detail}")
    if not all(r.ok for r in rows):
        raise SystemExit(1)


def _prune_cloud(inventory: FleetInventory) -> list[Any]:
    """Best effort (AWS only; see ``rodeo cloud prune``): your instances still
    running past their dead-man expiry are terminated, then your security groups
    and key pairs left by labs that are gone. Never fatal."""
    provider = inventory.provider or {}
    if str(provider.get("type") or "aws") != "aws" or not provider.get("region"):
        return []
    from ..providers.aws import AwsHostProvider

    from ..fleet.inventory import host_regions
    from ..ssh_key import load_lab_ssh_key

    prov = AwsHostProvider()
    key = load_lab_ssh_key(inventory.name)
    # Home, every region workshop.yaml places a host in, and the key's regions.
    regions = prov.lab_regions({"region": str(provider["region"]),
                                "known_regions": host_regions(inventory)}, key)
    out: list[Any] = []
    for region in regions:
        try:
            cfg = {"region": region}
            out += prov.terminate_expired(cfg) + prov.prune_orphans(cfg)
        except Exception:  # noqa: BLE001
            continue
    return out


def _prune_dns(inventory: FleetInventory, *, quiet: bool = False) -> list[str]:
    """Best effort: names of labs that are gone leave the zone. Never fatal."""
    from ..fleet import dns

    try:
        names = dns.prune(inventory.player.domain, default_region=dns._region(inventory))
    except Exception as exc:  # noqa: BLE001
        if not quiet:
            console.print(f"[yellow]⚠  could not prune old DNS names ({exc}): "
                          "run `rodeo fleet dns --prune` later.[/yellow]")
        return []
    if names and not quiet:
        console.print(f"[green]✓[/green]  pruned {len(names)} DNS name(s) of labs that are gone")
    return names


@fleet_cmd.command("dns")
@_output_opt
@click.option("--delete", "do_delete", is_flag=True, help="Remove this workshop's records instead.")
@click.option("--prune", "do_prune", is_flag=True,
              help="Only remove rodeo names (any workshop) that point at no live rodeo instance.")
@click.option("--host", "host_ids", multiple=True, help="Only these host ids (repeatable).")
@click.option("-f", "--file", "inventory_path", required=True,
              type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="Path to workshop.yaml inventory.")
def fleet_dns_cmd(inventory_path: Path, do_delete: bool, host_ids: tuple[str, ...], output_fmt: str,
                  do_prune: bool = False) -> None:
    """Player names for every lab in the player.domain Route 53 zone.

    Gives each host a random ``labels.player_id`` (kept in workshop.yaml), then
    writes ``<id>`` plus ``<ui>-<id>`` for each UI in the lab profile's player.yaml
    (``hv-<id>``, ``rancher-<id>`` for virt-rodeo) as A records to its public IP.
    Each name carries a rodeo TXT mark; names rodeo did not write are refused.
    Re-runs are safe. ``--delete`` removes only names marked for this workshop
    (``fleet destroy`` does that too). Every run first prunes rodeo names whose
    lab is gone (a dead-man switch never runs ``fleet destroy``); ``--prune``
    does only that."""
    from ..fleet import dns
    from ..fleet.inventory import ensure_player_ids

    try:
        inventory = load_inventory(inventory_path)
        if inventory.player is None:
            raise ConfigError("add a player: block to workshop.yaml (player.domain: <your zone>)")
        if do_prune:
            names = dns.prune(inventory.player.domain, default_region=dns._region(inventory))
            if output_fmt == "json":
                click.echo(json.dumps({"pruned": names}, indent=2))
            else:
                console.print(f"[green]✓[/green]  pruned {len(names)} name(s) of labs that are gone")
                for n in names:
                    console.print(f"   {n}")
            return
        if do_delete:
            names = dns.delete(inventory, host_ids=list(host_ids) or None)
            if output_fmt == "json":
                click.echo(json.dumps({"deleted": names}, indent=2))
            else:
                console.print(f"[green]✓[/green]  removed {len(names)} name(s)")
                for n in names:
                    console.print(f"   {n}")
            return
        _prune_dns(inventory, quiet=output_fmt == "json")
        ensure_player_ids(inventory_path)
        inventory = load_inventory(inventory_path)
        rows = dns.publish(inventory, host_ids=list(host_ids) or None)
        portal = inventory.portal
        if not host_ids and portal and portal.enabled and portal.portal_id and portal.public_ip:
            rows.append(dns.publish_portal(inventory))
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)
    if output_fmt == "json":
        click.echo(json.dumps([r.__dict__ for r in rows], indent=2))
    else:
        for r in rows:
            mark = "[green]✓[/green]" if r.ok else "[red]✗[/red]"
            detail = f"{r.names[0] if r.names else ''} -> {r.detail}" if r.ok else r.detail
            console.print(f"{mark}  {r.id:<16} {detail}")
    if not all(r.ok for r in rows):
        raise SystemExit(1)


@fleet_cmd.command("preflight")
@click.option("--count", default=None, type=click.IntRange(1, 500),
              help="Plan for this many labs instead of the inventory's (e.g. a 1-lab file for a 30-lab event).")
@click.option("-f", "--file", "inventory_path", required=True,
              type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="Path to workshop.yaml inventory.")
def fleet_preflight_cmd(inventory_path: Path, count: int | None) -> None:
    """Will this workshop fit? Read-only checks before anything is created.

    vCPU quota for the instance family, the instance type in the subnet's AZ,
    the AWS session against a deploy's length and, with a player: block, the
    DNS zone and the event certificate. Exit 1 when a check fails.
    """
    from ..fleet.preflight import preflight

    try:
        checks = preflight(load_inventory(inventory_path), count=count)
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)
    mark = {"ok": "[green]✓[/green]", "warn": "[yellow]![/yellow]", "fail": "[red]✗[/red]"}
    for c in checks:
        console.print(f"{mark[c.state]}  {c.name:<15} {c.detail}")
    if any(c.state == "fail" for c in checks):
        raise SystemExit(1)


@fleet_cmd.command("cert")
@click.option("-f", "--file", "inventory_path", required=True,
              type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="Path to workshop.yaml inventory.")
def fleet_cert_cmd(inventory_path: Path) -> None:
    """One *.<player.domain> certificate for the event (Let's Encrypt, DNS-01).

    Runs on this laptop with a pinned lego and your current AWS credentials
    (Route 53 on that zone only). Files stay in ~/.rodeo/certs/<domain>/;
    ``fleet player-setup`` pushes them to each lab over SSH. A re-run reuses
    the certificate until it is due for renewal."""
    from ..fleet import cert, dns

    try:
        inventory = load_inventory(inventory_path)
        if inventory.player is None:
            raise ConfigError("add a player: block to workshop.yaml (player.domain: <your zone>)")
        zone_id = dns.find_zone(dns.route53_client(), inventory.player.domain)
        files = cert.issue(inventory, zone_id=zone_id)
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)
    staging = " (STAGING: browsers will not trust it)" if inventory.player.staging else ""
    console.print(f"[green]✓[/green]  *.{inventory.player.domain}, {files.days_left:.0f} days left{staging}")
    console.print(f"   {files.cert}")


@fleet_cmd.command("lab-images-upload")
@click.option("--bucket", required=True, help="Your private S3 bucket for the lab images.")
@click.option("--create-in", default=None, metavar="REGION",
              help="Create the bucket first, private, in this region (near where you run workshops).")
@click.option("--prefix", default="images/", show_default=True, help="Key prefix in the bucket.")
@click.option("--profile", type=click.Choice(["virt-rodeo", "suse-telco"]), default=None,
              help="Upload exactly what this profile needs, and fail if one is missing "
                   "(default: every known lab image found in FOLDER).")
@click.argument("folder", type=click.Path(exists=True, file_okay=False, path_type=Path))
def fleet_lab_images_upload_cmd(bucket: str, create_in: str | None, prefix: str, profile: str | None,
                                folder: Path) -> None:
    """Put the lab images (downloaded from the SUSE Customer Center into FOLDER)
    in your own private bucket, once per account: the SLES cloud images for
    virt-rodeo, the SL Micro base image for suse-telco. `fleet up
    --images-bucket` then hands labs in any region short-lived links to them."""
    from ..fleet.lab_images import upload_images

    try:
        upload_images(bucket, folder, prefix=prefix, create_in=create_in, profile=profile,
                      echo=console.print)
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)
    console.print(f"  [green]✓[/green]  images in s3://{bucket}/{prefix}")


@fleet_cmd.command("lab-images")
@_concurrency_opt(8)
@click.option("--bucket", required=True, help="Private S3 bucket holding the lab images.")
@click.option("--prefix", default="images/", show_default=True, help="Key prefix in the bucket.")
@click.option("--expires", "seconds", default=6 * 3600, show_default=True, type=int,
              help="Link lifetime in seconds (also capped by your AWS session).")
@click.option("--run", is_flag=True, help="Fetch the images now (on a lab already deployed).")
@click.option("-f", "--file", "inventory_path", required=True,
              type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="Path to workshop.yaml inventory.")
def fleet_lab_images_cmd(inventory_path: Path, bucket: str, prefix: str, seconds: int, run: bool,
                         concurrency: int) -> None:
    """Give every lab short-lived links to private images (virt-rodeo SLES images).

    Signs the links on this machine and writes them root-only to each host;
    the hosts never get AWS credentials. Before `fleet deploy`, the deploy
    fetches them; after it, add --run.

    suse-telco (SL Micro base image): the hosts download it right away into
    /var/lib/rodeo/lab-images, so run it before `fleet deploy`; --run is not needed.
    """
    from ..fleet.lab_images import fleet_lab_images

    try:
        rows = fleet_lab_images(load_inventory(inventory_path), bucket=bucket, prefix=prefix,
                                seconds=seconds, run=run, concurrency=concurrency)
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)
    for r in rows:
        console.print(f"{'[green]✓[/green]' if r.ok else '[red]✗[/red]'}  {r.id:<16} {r.detail}")
    if not all(r.ok for r in rows):
        raise SystemExit(1)
