"""rodeo — SUSE Virtualization Rodeo CLI entry point."""
from __future__ import annotations

import importlib
from typing import Any

import click
from rich.console import Console
from rich.markup import escape

from . import __version__
from .config import ConfigError

# Command name → (module under rodeo.commands, attribute). Loaded on first use so
# ``rodeo --help`` / MCP child starts do not import AWS, Builder, runner, etc.
_COMMANDS: dict[str, tuple[str, str]] = {
    "up": ("up_cmd", "up_cmd"),
    "doctor": ("doctor_cmd", "doctor_cmd"),
    "new": ("new_cmd", "new_cmd"),
    "builder": ("builder_cmd", "builder_cmd"),
    "profiles": ("profiles_cmd", "profiles_cmd"),
    "install-deps": ("install_deps", "install_deps_cmd"),
    "bootstrap": ("bootstrap_cmd", "bootstrap_cmd"),
    "generate": ("generate_cmd", "generate_cmd"),
    "init": ("init_cmd", "init_cmd"),
    "trust": ("trust_cmd", "trust_cmd"),
    "lab": ("lab_cmd", "lab_cmd"),
    "plan": ("plan_cmd", "plan_cmd"),
    "export": ("export_cmd", "export_cmd"),
    "instances": ("instances_cmd", "instances_cmd"),
    "logins": ("logins_cmd", "logins_cmd"),
    "story": ("story_cmd", "story_cmd"),
    "content": ("content_cmd", "content_cmd"),
    "deploy": ("deploy", "deploy_cmd"),
    "clean": ("clean", "clean_cmd"),
    "stop": ("stop_cmd", "stop_cmd"),
    "start": ("start_cmd", "start_cmd"),
    "start-if-needed": ("start_if_needed_cmd", "start_if_needed_cmd"),
    "status": ("status", "status_cmd"),
    "watch": ("watch", "watch_cmd"),
    "restart": ("restart", "restart_cmd"),
    "ssh": ("ssh_cmd", "ssh_cmd"),
    "list": ("list_cmd", "list_cmd"),
    "logs": ("logs", "logs_cmd"),
    "attach": ("attach", "attach_cmd"),
    "self-update": ("self_update_cmd", "self_update_cmd"),
    "set-password": ("set_password_cmd", "set_password_cmd"),
    "install-extensions": ("install_extensions_cmd", "install_extensions_cmd"),
    "pull-edge-image": ("pull_edge_image_cmd", "pull_edge_image_cmd"),
    "eject-iso": ("eject_iso_cmd", "eject_iso_cmd"),
    "fleet": ("fleet_cmd", "fleet_cmd"),
    "destroy": ("destroy_cmd", "destroy_cmd"),
    "protect": ("protect_cmd", "protect_cmd"),
    "unprotect": ("protect_cmd", "unprotect_cmd"),
    "cloud": ("cloud_cmd", "cloud_cmd"),
    "mcp": ("mcp_cmd", "mcp_cmd"),
    "agent-setup": ("agent_setup_cmd", "agent_setup_cmd"),
    "player": ("player_cmd", "player_cmd"),
    "registration": ("registration_cmd", "registration_cmd"),
}


class _RodeoGroup(click.Group):
    """Lazy command loader; turn ConfigError into a clean message.

    Eagerly registered commands (``@group.command`` in tests, nested groups)
    win over the lazy table. The main ``cli`` group has an empty registry and
    loads from ``_COMMANDS`` on first use.
    """

    def list_commands(self, ctx: click.Context) -> list[str]:
        registered = super().list_commands(ctx)
        if registered:
            return registered
        return sorted(_COMMANDS)

    def get_command(self, ctx: click.Context, cmd_name: str) -> click.Command | None:
        cmd = super().get_command(ctx, cmd_name)
        if cmd is not None:
            return cmd
        spec = _COMMANDS.get(cmd_name)
        if spec is None:
            return None
        mod_name, attr = spec
        mod = importlib.import_module(f".commands.{mod_name}", __package__)
        cmd = getattr(mod, attr)
        # Cache so ``cli.commands`` sees it after first resolve (tests inspect it).
        self.commands[cmd_name] = cmd
        return cmd

    def invoke(self, ctx: click.Context) -> Any:
        try:
            return super().invoke(ctx)
        except ConfigError as exc:
            Console(stderr=True).print(f"[red]✗  {escape(str(exc))}[/red]")
            ctx.exit(1)


@click.group(cls=_RodeoGroup, context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, "-V", "--version")
@click.option(
    "--config-dir", "config_dir", default=None, metavar="DIR",
    type=click.Path(file_okay=False, dir_okay=True, exists=False),
    help="Config directory for EIB-style declarative setup (definition.yaml + artifacts). "
         "Option can appear before or after the subcommand.",
)
def cli(config_dir: str | None) -> None:
    """Deploy and manage SUSE/Rancher learning labs on KVM.

    \b
    New here? Two commands:
      rodeo doctor     # is my host ready, and which lab fits?
      rodeo up         # set up + deploy a lab, then show how to log in
    \b
    Make your own:  rodeo new <name> --from harvester  →  edit  →  rodeo up --profile <name>
    List profiles:  rodeo profiles
    \b
    Day-2:  rodeo status · stop · start · start-if-needed · clean · ssh · logs · self-update · set-password · install-extensions
    Agents: rodeo mcp     # serve rodeo to MCP clients over stdio
    """
    # Store for subcommands that don't get it from their own decorator
    ctx = click.get_current_context()
    ctx.obj = ctx.obj or {}
    ctx.obj["config_dir"] = config_dir
