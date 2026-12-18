"""rodeo protect / unprotect: stop rodeo from destroying a lab by accident.

On the host (default): every VM and network of the lab's stack gets the protect flag
in its mark; `rodeo clean` and a deploy that would delete one of them then refuse.
With --cloud: the lab's cloud host gets the `rodeo-protect` tag; `rodeo destroy
--cloud` and `rodeo fleet deprovision` then refuse it. The dead-man switch is not
affected: a protected cloud host still ends when its TTL runs out.
"""
from __future__ import annotations

import click
from rich.console import Console
from rich.markup import escape

from ..config import ConfigError, load_config, validate_aws_provider, validate_gcp_provider

console = Console()


def _options(fn):
    fn = click.option(
        "--config-dir", "config_dir", default=None, metavar="DIR",
        type=click.Path(file_okay=False, dir_okay=True, exists=False),
        help="Lab directory (default: auto-detect).",
    )(fn)
    return click.option(
        "--cloud", "cloud", is_flag=True,
        help="Act on this login's cloud host for the plan (AWS or GCP), not on the lab's VMs.",
    )(fn)


def _host(cfg: dict, on: bool) -> None:
    from .. import lab_inventory
    from ..lever.apply import set_protect
    from ..lever.backend import LibvirtBackend
    from ..lever.writer import LibvirtWriter

    name = str(cfg.get("name") or "default")
    sid = lab_inventory.known_stack_id(name)
    if sid is None:
        raise ConfigError(f"lab {name} has no lever stack on this host (deploy it first)")
    uri = cfg.get("libvirt", {}).get("uri", "qemu:///system")
    changed = set_protect(sid, LibvirtBackend(uri), LibvirtWriter(uri), on)
    for obj in changed:
        console.print(f"[green]✓[/green]  {escape(obj)}  {'protected' if on else 'unprotected'}")
    state = "protected" if on else "not protected"
    console.print(f"[bold]Lab {escape(name)} is {state}[/bold]"
                  + ("" if changed else " (nothing changed)") + ".")


def _cloud(cfg: dict, on: bool) -> None:
    from ..providers.remote_up import protect_primary

    target = str(cfg.get("deployment_target") or "")
    if target not in ("aws", "gcp"):
        raise ConfigError("--cloud requires deployment_target: aws or gcp in the plan")
    if target == "gcp":
        validate_gcp_provider(cfg)
    else:
        validate_aws_provider(cfg)
    results = protect_primary(cfg, on)
    if not results:
        raise ConfigError(f"no cloud host found for {cfg.get('name')} under this login")
    for r in results:
        if not r.ok:
            raise ConfigError(f"{r.id} {r.provider_id or ''}: {r.error}")
        console.print(f"[green]✓[/green]  {r.id}  {r.provider_id or '-'}  {r.detail}")
    if on:
        console.print("[dim]The dead-man switch still ends the host when its TTL runs out.[/dim]")


def _run(cloud: bool, config_dir: str | None, on: bool) -> None:
    try:
        cfg = load_config("rodeo-plan.yaml", config_dir=config_dir)
        (_cloud if cloud else _host)(cfg, on)
    except Exception as exc:  # noqa: BLE001 - one clear line, exit 1
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)


@click.command("protect")
@_options
def protect_cmd(cloud: bool, config_dir: str | None) -> None:
    """Refuse `rodeo clean` / `rodeo destroy` on this lab until `rodeo unprotect`."""
    _run(cloud, config_dir, True)


@click.command("unprotect")
@_options
def unprotect_cmd(cloud: bool, config_dir: str | None) -> None:
    """Undo `rodeo protect`."""
    _run(cloud, config_dir, False)
