"""rodeo lever — phase 1: plan only (docs/16 D7 defers apply/destroy)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.markup import escape

from rodeo.lever import LeverError, plan

console = Console(stderr=True)

_DEFER_HELP = (
    "Deferred until docs/16 D7 (reconciler phase 4). "
    "This PR ships plan only. See docs/design/lever-option-a-skeleton.md."
)


def _die(exc: BaseException) -> None:
    console.print(f"[red]✗  {escape(str(exc))}[/red]")
    code = 2 if getattr(exc, "error_class", "") in ("network_refused", "ownership") else 1
    sys.exit(code)


@click.group("lever")
def lever_cmd() -> None:
    """Manage production stacks (infra only).

    Phase 1: ``plan`` validates the stack and prints a preview.
    apply/destroy/start/stop wait for the reconciler (docs/16 D7).
    """


@lever_cmd.command("plan")
@click.option("--stack", "stack_path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--out", "out_path", default=None, type=click.Path(dir_okay=False))
def lever_plan(stack_path: str, out_path: str | None) -> None:
    """Validate stack and print plan JSON (preview; does not touch libvirt)."""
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
@click.option("--inventory", "inventory_path", default="inventory.json", type=click.Path(dir_okay=False))
def lever_apply(stack_path: str, inventory_path: str) -> None:
    """Not shipped yet (docs/16 D7)."""
    _ = stack_path, inventory_path
    _die(LeverError(_DEFER_HELP))


@lever_cmd.command("destroy")
@click.option("--stack", "stack_path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--yes", "-y", "assume_yes", is_flag=True)
def lever_destroy(stack_path: str, assume_yes: bool) -> None:
    """Not shipped yet (docs/16 D7)."""
    _ = stack_path, assume_yes
    _die(LeverError(_DEFER_HELP))


@lever_cmd.command("start")
@click.option("--stack", "stack_path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--vm", "vm_name", required=True)
def lever_start(stack_path: str, vm_name: str) -> None:
    """Not shipped yet (docs/16 D7)."""
    _ = stack_path, vm_name
    _die(LeverError(_DEFER_HELP))


@lever_cmd.command("stop")
@click.option("--stack", "stack_path", required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("--vm", "vm_name", required=True)
def lever_stop(stack_path: str, vm_name: str) -> None:
    """Not shipped yet (docs/16 D7)."""
    _ = stack_path, vm_name
    _die(LeverError(_DEFER_HELP))
