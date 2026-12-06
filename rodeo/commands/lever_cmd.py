"""rodeo lever — production infra entry (Option A).

plan | apply | destroy | start | stop --stack FILE
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.markup import escape

from rodeo.lever import LeverError, apply, destroy, plan, start, stop

console = Console(stderr=True)


def _die(exc: BaseException) -> None:
    console.print(f"[red]✗  {escape(str(exc))}[/red]")
    code = 1
    if getattr(exc, "error_class", "") == "network_refused":
        code = 2
    if getattr(exc, "error_class", "") == "ownership":
        code = 2
    sys.exit(code)


@click.group("lever")
def lever_cmd() -> None:
    """Manage production stacks (infra only; no workshop phases).

    Bridge-only apply (Q7). Unmarked domains are never destroyed (Q4).
    Opaque user-data crosses unchanged (Q9).
    """


@lever_cmd.command("plan")
@click.option("--stack", "stack_path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--out", "out_path", default=None, type=click.Path(dir_okay=False))
def lever_plan(stack_path: str, out_path: str | None) -> None:
    """Validate stack and print plan JSON."""
    try:
        doc = plan(stack_path)
    except LeverError as exc:
        _die(exc)
    text = json.dumps(doc, indent=2) + "\n"
    if out_path:
        Path(out_path).write_text(text, encoding="utf-8")
        console.print(f"[green]✓[/green]  wrote plan {out_path}")
    else:
        click.echo(text, nl=False)


@lever_cmd.command("apply")
@click.option("--stack", "stack_path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option(
    "--inventory",
    "inventory_path",
    default="inventory.json",
    show_default=True,
    type=click.Path(dir_okay=False),
)
def lever_apply(stack_path: str, inventory_path: str) -> None:
    """Apply stack (bridge-only) and write inventory JSON."""
    try:
        doc = apply(stack_path, inventory_path=inventory_path)
    except LeverError as exc:
        _die(exc)
    console.print(
        f"[green]✓[/green]  apply {doc['stack']} → {inventory_path} "
        f"({len(doc.get('vms') or [])} VMs)"
    )


@lever_cmd.command("destroy")
@click.option("--stack", "stack_path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--yes", "-y", "assume_yes", is_flag=True, help="Skip confirmation.")
def lever_destroy(stack_path: str, assume_yes: bool) -> None:
    """Destroy domains owned by this stack. Refuses unmarked (Q4)."""
    if not assume_yes and not click.confirm(
        "Destroy lever stack domains on this host?", default=False
    ):
        console.print("Aborted.")
        raise SystemExit(0)
    try:
        result = destroy(stack_path)
    except LeverError as exc:
        _die(exc)
    console.print(
        f"[green]✓[/green]  destroyed={result['destroyed']} "
        f"already_gone={result['already_gone']}"
    )


@lever_cmd.command("start")
@click.option("--stack", "stack_path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--vm", "vm_name", required=True)
def lever_start(stack_path: str, vm_name: str) -> None:
    """Start one VM from the stack (Q5)."""
    try:
        start(stack_path, vm_name)
    except LeverError as exc:
        _die(exc)
    except Exception as exc:
        _die(exc)
    console.print(f"[green]✓[/green]  started {vm_name}")


@lever_cmd.command("stop")
@click.option("--stack", "stack_path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--vm", "vm_name", required=True)
def lever_stop(stack_path: str, vm_name: str) -> None:
    """Stop one VM from the stack (Q5)."""
    try:
        stop(stack_path, vm_name)
    except LeverError as exc:
        _die(exc)
    except Exception as exc:
        _die(exc)
    console.print(f"[green]✓[/green]  stopped {vm_name}")
