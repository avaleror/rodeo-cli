"""rodeo registration: the SLES host's suseconnect registration, on the host itself.

    rodeo registration status              # suseconnect --status, and whether rodeo registered it
    rodeo registration deregister          # suseconnect -d (registercloudguest --clean on cloud images), only when rodeo registered the host
    rodeo registration deregister --force  # deregister even without rodeo's mark

Both run suseconnect here, with sudo when not root.
"""
from __future__ import annotations

from pathlib import Path

import click
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from .. import registration
from ..config import find_lab_dir

console = Console()


def _lab(lab_dir: str | None) -> Path | None:
    if lab_dir:
        return Path(lab_dir).expanduser().resolve()
    return find_lab_dir()


@click.group("registration")
def registration_cmd() -> None:
    """SLES host registration (the plan's `registration:` block)."""


@registration_cmd.command("status")
@click.option("--dir", "lab_dir", default=None, metavar="DIR", help="Lab directory (default: detected).")
def status_cmd(lab_dir: str | None) -> None:
    """Show `suseconnect --status` and whether rodeo registered this host."""
    rc, out = registration.sudo_run(["suseconnect", "--status"])
    rows = registration.status_rows(out) if rc == 0 else []
    if rc != 0:
        console.print(f"[red]✗  suseconnect --status failed (exit {rc}).[/red]")
    elif not rows:
        console.print("No products reported: this host is not registered.")
    else:
        t = Table("Product", "Version", "Status")
        for product, version, state in rows:
            colour = "green" if state == "Registered" else "yellow"
            t.add_row(escape(product), escape(version), f"[{colour}]{escape(state)}[/{colour}]")
        console.print(t)

    lab = _lab(lab_dir)
    mark = registration.read_mark(lab) if lab is not None else None
    if mark:
        console.print(f"Registered by rodeo for the lab at [cyan]{lab}[/cyan] "
                      f"(server {escape(str(mark.get('server', '?')))}, "
                      f"{escape(str(mark.get('registered_at', '?')))}).")
    else:
        console.print("[dim]rodeo has no registration mark for this lab: it did not register this host.[/dim]")
    if rc != 0:
        raise SystemExit(1)


@registration_cmd.command("deregister")
@click.option("--dir", "lab_dir", default=None, metavar="DIR", help="Lab directory (default: detected).")
@click.option("--force", is_flag=True, help="Deregister even when rodeo did not register this host.")
def deregister_cmd(lab_dir: str | None, force: bool) -> None:
    """Deregister this host (`suseconnect -d`, or `registercloudguest --clean` on cloud images) when rodeo registered it."""
    lab = _lab(lab_dir)
    if lab is None and not force:
        console.print("[red]✗  No lab here: run it in the lab, pass --dir, or use --force.[/red]")
        raise SystemExit(2)
    if not force and registration.read_mark(lab) is None:
        console.print("Nothing to do: rodeo did not register this host for this lab "
                      "(--force deregisters anyway).")
        return
    reason: list[str] = []
    if registration.deregister_step(lab or Path.cwd(), registration.sudo_run, force=force, reason=reason):
        console.print("[green]✓[/green]  Host deregistered.")
        return
    console.print("[red]✗  Deregistration failed; the mark is kept so you can retry.[/red]")
    for why in reason:
        console.print(f"   {escape(why)}")
    raise SystemExit(1)
