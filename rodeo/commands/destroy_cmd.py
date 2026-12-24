"""rodeo destroy — opt-in terminate of the cloud KVM host."""
from __future__ import annotations

import click
from rich.console import Console
from rich.markup import escape
from rich.prompt import Confirm

from .. import host_lock
from ..config import ConfigError, load_config, validate_aws_provider, validate_gcp_provider
from ..providers.remote_up import destroy_primary

console = Console()


@click.command("destroy")
@click.option(
    "--cloud",
    "cloud",
    is_flag=True,
    help="Terminate this login's cloud KVM host for this plan (aws or gcp target).",
)
@click.option("--yes", "-y", "assume_yes", is_flag=True, help="Skip confirmation.")
@click.option(
    "--config-dir",
    "config_dir",
    default=None,
    metavar="DIR",
    type=click.Path(file_okay=False, dir_okay=True, exists=False),
    help="Lab directory (default: auto-detect).",
)
def destroy_cmd(cloud: bool, assume_yes: bool, config_dir: str | None) -> None:
    """Destroy cloud infrastructure for a lab (does not clean nested VMs).

    Nested lab cleanup stays on the guest: SSH in and run ``rodeo clean``.
    This command only terminates the EC2 or GCE host of this login's deployment
    of the plan, never a teammate's lab with the same name (see ``rodeo cloud``).
    """
    if not cloud:
        console.print(
            "[red]✗  Refusing to run without --cloud "
            "(use 'rodeo clean' for nested VMs on the host).[/red]"
        )
        # The host record is freed by clean, never by a cloud destroy: say whose lab it is.
        record = host_lock.read_record()
        if record is not None:
            console.print(f"This host runs {escape(host_lock.describe(record))}.")
        raise SystemExit(2)
    if not assume_yes and not Confirm.ask(
        "Terminate the cloud KVM host (AWS or GCP) for this plan?",
        default=False,
    ):
        console.print("Aborted.")
        raise SystemExit(0)

    try:
        cfg = load_config(
            "rodeo-plan.yaml",
            config_dir=config_dir,
        )
        target = str(cfg.get("deployment_target") or "")
        if target not in ("aws", "gcp"):
            raise ConfigError(
                "rodeo destroy --cloud requires deployment_target: aws or gcp in the plan"
            )
        if target == "gcp":
            validate_gcp_provider(cfg)
        else:
            validate_aws_provider(cfg)
        results = destroy_primary(cfg)
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)

    for r in results:
        if r.ok:
            console.print(
                f"[green]✓[/green]  {r.id}  {r.provider_id or '—'}  "
                f"{r.detail or 'done'}"
            )
        else:
            console.print(f"[red]✗[/red]  {r.id}  {r.error or 'failed'}")
            raise SystemExit(1)
    from ..fleet.local_cleanup import forget_single_host

    for line in forget_single_host(str(cfg.get("name") or "rodeo")):
        console.print(f"  [dim]local:[/dim] {line}")
    console.print("[bold]Cloud host terminate requested.[/bold]")
