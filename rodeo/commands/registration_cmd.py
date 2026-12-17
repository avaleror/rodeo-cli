"""rodeo registration: suseconnect registration of this host, or of a VM over SSH.

    rodeo registration status              # suseconnect --status, and whether rodeo registered it
    rodeo registration deregister          # suseconnect -d (registercloudguest --clean on cloud images), only when rodeo registered the host
    rodeo registration deregister --force  # deregister even without rodeo's mark
    rodeo registration register --vm NAME  # register a lab VM with the lab's registration: block
    rodeo registration register --ssh USER@HOST   # any machine the lab's key reaches

Without --vm/--ssh the commands run suseconnect here, with sudo when not root.
With them they run it in the guest over SSH, with `sudo -n` there.
"""
from __future__ import annotations

import re
from pathlib import Path

import click
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from .. import registration
from ..config import ConfigError, find_lab_dir, load_config

console = Console()

_DEST_RX = re.compile(r"^[A-Za-z_][A-Za-z0-9._-]{0,31}@[A-Za-z0-9][A-Za-z0-9.:_-]*$")


def _lab(lab_dir: str | None) -> Path | None:
    if lab_dir:
        return Path(lab_dir).expanduser().resolve()
    return find_lab_dir()


def _guest_options(f):
    f = click.option("--key", default=None, metavar="FILE",
                     help="SSH private key for --ssh/--vm (default: the lab's managed key).")(f)
    f = click.option("--ssh", "ssh_dest", default=None, metavar="USER@HOST",
                     help="A machine reachable over SSH (for example an SVMM guest).")(f)
    f = click.option("--vm", "vm", default=None, metavar="NAME",
                     help="A VM of the lab, resolved as `rodeo ssh NAME` does.")(f)
    return f


def _check_exclusive(vm: str | None, ssh_dest: str | None) -> None:
    if vm and ssh_dest:
        raise click.UsageError("--vm and --ssh are mutually exclusive")


def _load(lab: Path | None, secrets: str) -> dict:
    if lab is None or not (lab / "rodeo-plan.yaml").is_file():
        return {}
    return load_config("rodeo-plan.yaml", config_dir=str(lab), secrets=secrets)


def _guest(cfg: dict, vm: str | None, ssh_dest: str | None, key: str | None,
           ) -> tuple[str, registration.Runner]:
    """(label, runner) for the guest. Raises ConfigError on a bad target."""
    from ..ssh import ssh_opts
    from ..ssh_targets import build_ssh_target, default_identity, ssh_argv_for

    if vm:
        target = build_ssh_target(vm, cfg=cfg, key=key)
        # ssh_argv_for keeps BatchMode on with a remote command, and nests jumps right.
        return vm, registration._command_runner(lambda remote: ssh_argv_for(target, remote_cmd=remote))
    dest = (ssh_dest or "").strip()
    if not _DEST_RX.match(dest):
        raise ConfigError(f"--ssh wants USER@HOST, got {dest!r}")
    prefix = ["ssh", "-i", default_identity(cfg, key=key), *ssh_opts(), dest]
    return dest, registration.ssh_runner(prefix)


def _fail(msg: str, code: int = 1) -> None:
    console.print(f"[red]✗  {escape(msg)}[/red]")
    raise SystemExit(code)


@click.group("registration")
def registration_cmd() -> None:
    """SLES registration (the plan's `registration:` block): this host or a VM."""


@registration_cmd.command("register")
@click.option("--dir", "lab_dir", default=None, metavar="DIR", help="Lab directory (default: detected).")
@_guest_options
def register_cmd(lab_dir: str | None, vm: str | None, ssh_dest: str | None, key: str | None) -> None:
    """Register a VM (--vm NAME or --ssh USER@HOST) with the lab's registration: block.

    The guest's SSH user needs sudo without a password. The regcode for the
    guest's own architecture goes to it on stdin, never on a command line.
    """
    _check_exclusive(vm, ssh_dest)
    if not vm and not ssh_dest:
        _fail("Pass --vm NAME or --ssh USER@HOST. This host is registered by `rodeo up`.", 2)
    lab = _lab(lab_dir)
    if lab is None or not (lab / "rodeo-plan.yaml").is_file():
        _fail("No lab here: run it in the lab or pass --dir.", 2)
    try:
        cfg = load_config("rodeo-plan.yaml", config_dir=str(lab), secrets="all")
        if cfg.get("registration") is None:
            _fail("This lab's plan has no registration: block: nothing to register.", 2)
        label, run = _guest(cfg, vm, ssh_dest, key)
        console.print(f"Registering [cyan]{escape(label)}[/cyan]…")
        result = registration.guest_step(cfg, lab, label, run)
        block = cfg["registration"]
        changes = any(block.get(k) for k in ("products", "patterns", "packages"))
        reboot = changes and registration.remote_transactional(run)
    except ValueError as exc:
        _fail(str(exc))
    if result == "registered":
        console.print(f"[green]✓[/green]  {escape(label)} registered "
                      "(rodeo registration deregister undoes it).")
    else:
        console.print(f"[green]✓[/green]  {escape(label)} was already registered: base registration "
                      "left as it is; products and packages added.")
    if reboot:
        console.print(f"[yellow]⚠  {escape(label)} is transactional: reboot it to use the new "
                      "products and packages.[/yellow]")


def _print_status(rc: int, out: str, what: str) -> None:
    rows = registration.status_rows(out) if rc == 0 else []
    if rc != 0:
        console.print(f"[red]✗  suseconnect --status failed (exit {rc}).[/red]")
    elif not rows:
        console.print(f"No products reported: {what} is not registered.")
    else:
        t = Table("Product", "Version", "Status")
        for product, version, state in rows:
            colour = "green" if state == "Registered" else "yellow"
            t.add_row(escape(product), escape(version), f"[{colour}]{escape(state)}[/{colour}]")
        console.print(t)


@registration_cmd.command("status")
@click.option("--dir", "lab_dir", default=None, metavar="DIR", help="Lab directory (default: detected).")
@_guest_options
def status_cmd(lab_dir: str | None, vm: str | None, ssh_dest: str | None, key: str | None) -> None:
    """Show `suseconnect --status` and whether rodeo registered this host (or --vm/--ssh guest)."""
    _check_exclusive(vm, ssh_dest)
    lab = _lab(lab_dir)
    if vm or ssh_dest:
        try:
            label, run = _guest(_load(lab, "off"), vm, ssh_dest, key)
            rc, out = run(["suseconnect", "--status"])
        except (ValueError, OSError) as exc:
            _fail(str(exc))
        what, mark_name = escape(label), registration.guest_mark_name(label)
    else:
        rc, out = registration.sudo_run(["suseconnect", "--status"])
        what, mark_name = "this host", registration.MARK
    _print_status(rc, out, what)

    mark = registration.read_mark(lab, mark_name) if lab is not None else None
    if mark:
        console.print(f"Registered by rodeo for the lab at [cyan]{lab}[/cyan] "
                      f"(server {escape(str(mark.get('server', '?')))}, "
                      f"{escape(str(mark.get('registered_at', '?')))}).")
    else:
        console.print(f"[dim]rodeo has no registration mark for this lab: it did not register {what}.[/dim]")
    if rc != 0:
        raise SystemExit(1)


@registration_cmd.command("deregister")
@click.option("--dir", "lab_dir", default=None, metavar="DIR", help="Lab directory (default: detected).")
@click.option("--force", is_flag=True, help="Deregister even when rodeo did not register this host.")
@_guest_options
def deregister_cmd(lab_dir: str | None, force: bool, vm: str | None, ssh_dest: str | None,
                   key: str | None) -> None:
    """Deregister this host or a guest (`suseconnect -d`, or `registercloudguest --clean` on cloud images) when rodeo registered it."""
    _check_exclusive(vm, ssh_dest)
    lab = _lab(lab_dir)
    if lab is None and not force:
        _fail("No lab here: run it in the lab, pass --dir, or use --force.", 2)
    reason: list[str] = []
    if vm or ssh_dest:
        try:
            label, run = _guest(_load(lab, "off"), vm, ssh_dest, key)
        except ValueError as exc:
            _fail(str(exc))
        if not force and registration.read_mark(lab, registration.guest_mark_name(label)) is None:
            console.print(f"Nothing to do: rodeo did not register {escape(label)} for this lab "
                          "(--force deregisters anyway).")
            return
        if registration.guest_deregister(lab or Path.cwd(), label, run, force=force, reason=reason):
            console.print(f"[green]✓[/green]  {escape(label)} deregistered.")
            return
    else:
        if not force and registration.read_mark(lab) is None:
            console.print("Nothing to do: rodeo did not register this host for this lab "
                          "(--force deregisters anyway).")
            return
        if registration.deregister_step(lab or Path.cwd(), registration.sudo_run, force=force, reason=reason):
            console.print("[green]✓[/green]  Host deregistered.")
            return
    console.print("[red]✗  Deregistration failed; the mark is kept so you can retry.[/red]")
    for why in reason:
        console.print(f"   {escape(why)}")
    raise SystemExit(1)
