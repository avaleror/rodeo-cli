"""rodeo deploy — orchestrate the full lab deploy pipeline."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import click
from rich.console import Console
from rich.markup import escape

from .. import host_lock
from ..config import find_ansible_root, load_config, validate_config
from ..privilege import ensure_root, is_root
from ..engine.runner import (
    DeployComplete,
    DeployRunner,
    LogLine,
    PhaseDone,
    PhaseFailed,
    PhaseSkipped,
    PhaseStarted,
    ProgressUpdate,
)
from ..preflight import run_preflight
from ..profiles import get_profile
from ..success import render_success
from ._options import config_options

console = Console()


@click.command("deploy")
@config_options
@click.option(
    "--from", "from_phase",
    default=None,
    help="Resume from a specific phase (see profile phases).",
)
@click.option("--ansible-path", default=None, help="Path containing ansible/playbook.yml.")
@click.option("--tui/--no-tui", default=None,
              help="Force TUI on/off (default: auto-detect TTY).")
@click.option("--install-collections/--no-install-collections", default=True,
              help="Run ansible-galaxy install before Ansible phases.")
@click.option("--force", is_flag=True, default=False,
              help="Re-run all phases, ignoring phase state.")
@click.option(
    "--reconcile/--no-reconcile",
    default=True,
    help="When VM memory/vCPU (or NAT DHCP host markers) drift from the plan, "
         "reset from the vms phase instead of skipping it. On by default; "
         "use --no-reconcile to keep phase-cache-only behaviour. Running "
         "domains need stop/start (or clean+redeploy) to pick up new memory.",
)
@click.option("--finalise", "include_guarded", is_flag=True, default=False,
              help="Run finalise even when deployment_target is 'instruqt' "
                   "(only after the Instruqt image snapshot).")
@click.option("--check", "preflight_only", is_flag=True, default=False,
              help="Run preflight checks and exit without deploying.")
@click.option("--ansible-verbose", "ansible_verbose", default=0, type=int, metavar="LEVEL",
              help="Ansible verbosity level (0-4, like -vvv). Use 3 or 4 + --no-tui for perfect tracing of every ansible task during deployment phases.")
@host_lock.owner_option
def deploy_cmd(
    config_path: str,
    config_dir: str | None,
    params: tuple[str, ...],
    paramfile: str | None,
    from_phase: str | None,
    ansible_path: str | None,
    tui: bool | None,
    install_collections: bool,
    force: bool,
    reconcile: bool,
    include_guarded: bool,
    preflight_only: bool,
    ansible_verbose: int,
) -> None:
    """Deploy the lab in this plan: run every phase of its profile."""
    if not is_root():
        ensure_root(sys.argv[1:] + host_lock.owner_args())
    if config_dir is None:
        ctx = click.get_current_context()
        if ctx.obj:
            config_dir = ctx.obj.get("config_dir")
    try:
        # --check is a preflight (MCP rodeo_preflight is read-only): ??key only,
        # and placeholders that would resolve at deploy time count as deferred.
        cfg = load_config(
            config_path, params=params, paramfile=paramfile, config_dir=config_dir,
            secrets="keys" if preflight_only else "all",
        )
        validate_config(cfg, check=preflight_only)
        profile = get_profile(cfg.get("type", "suse-virt"))
        if not preflight_only:
            from ..secret_prompt import resolve_for_deploy

            cfg = resolve_for_deploy(cfg, interactive=sys.stdin.isatty())
    except ValueError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)

    # lab-in-a-box is an external plugin with its own hosts and targets.
    if "kvm_host" in profile.phases and cfg.get("type") != "lab-in-a-box":
        from ..hostos import control_plane_hint, kvm_host_problem

        problem = kvm_host_problem()
        if problem:
            console.print(f"[red]✗  {problem}.[/red]\n{control_plane_hint()}")
            raise SystemExit(2)

    if not preflight_only:
        host_lock.check_deploy(cfg)  # before anything below touches the host

    from ..host_context import apply_host_context, persist_host_context_notes
    from ..preflight import detect_host
    from ..providers.remote_up import on_ec2

    host = detect_host()
    cfg, hc_notes = apply_host_context(
        cfg,
        host_facts={
            "cpus": host.get("cpus") or 0,
            "disk_free_gib": host.get("disk_free_gib"),
            "image_dir": host.get("image_dir"),
            "on_ec2": on_ec2(),
        },
    )
    persist_host_context_notes(cfg, hc_notes)

    if from_phase is not None and from_phase not in profile.phases:
        console.print(
            f"[red]✗  Unknown phase '{from_phase}'. "
            f"Valid phases: {', '.join(profile.phases)}[/red]"
        )
        raise SystemExit(1)

    root = Path(ansible_path) if ansible_path else find_ansible_root(cfg)
    if root is None or not (root / "ansible" / "playbook.yml").exists():
        console.print(
            "[red]Cannot find ansible/playbook.yml.[/red]\n"
            "Set [bold]ansible.path[/bold] in rodeo-plan.yaml, "
            "use [bold]--ansible-path[/bold], "
            "or set [bold]RODEO_ANSIBLE_PATH[/bold]."
        )
        raise SystemExit(1)

    # Compute which phases will actually run so preflight can skip resource
    # checks that are irrelevant (e.g. RAM/disk when --from rancher skips vms).
    if from_phase is not None and from_phase in profile.phases:
        phases_to_run = profile.phases[profile.phases.index(from_phase):]
    else:
        phases_to_run = list(profile.phases)

    ok = run_preflight(cfg, root, phases_to_run=phases_to_run)
    if preflight_only:
        raise SystemExit(0 if ok else 1)
    if not ok:
        raise SystemExit(1)

    from ..config import lab_dir_of
    from ..hooks import begin_operation

    begin_operation(lab_dir_of(cfg), "deploy")  # None (no plugin) changes nothing

    with host_lock.hold_for_deploy(cfg):
        code = execute_deploy(
            cfg, root,
            from_phase=from_phase,
            install_collections=install_collections,
            force=force,
            reconcile=reconcile,
            include_guarded=include_guarded,
            ansible_verbose=ansible_verbose,
            tui=tui,
        )
    raise SystemExit(code)


def execute_deploy(
    cfg: dict,
    root: Path,
    *,
    from_phase: str | None = None,
    install_collections: bool = True,
    force: bool = False,
    reconcile: bool = True,
    include_guarded: bool = False,
    ansible_verbose: int = 0,
    tui: bool | None = None,
) -> int:
    """Run the deploy pipeline (TUI or plain) and return an exit code.

    Shared by ``rodeo deploy`` and ``rodeo up`` so both get identical behavior and
    the same success screen. Prints :func:`render_success` on a clean run (code 0).
    """
    from ..host_context import apply_host_context, persist_host_context_notes
    from ..preflight import detect_host
    from ..providers.remote_up import on_ec2

    if from_phase is not None:
        get_profile(cfg.get("type", "suse-virt")).check_phase(from_phase)

    host = detect_host()
    cfg, hc_notes = apply_host_context(
        cfg,
        host_facts={
            "cpus": host.get("cpus") or 0,
            "disk_free_gib": host.get("disk_free_gib"),
            "image_dir": host.get("image_dir"),
            "on_ec2": on_ec2(),
        },
    )
    persist_host_context_notes(cfg, hc_notes)
    for line in hc_notes:
        if line.startswith("warn:"):
            console.print(f"[yellow]⚠  host-context: {line[5:].strip()}[/yellow]")
        else:
            console.print(f"[dim]host-context: {line}[/dim]")

    use_tui = sys.stdout.isatty() if tui is None else tui
    code = 0
    if use_tui:
        try:
            from ..app import RodeoApp
            app = RodeoApp(
                cfg=cfg,
                ansible_root=root,
                from_phase=from_phase,
                install_collections=install_collections,
                force=force,
                reconcile=reconcile,
                include_guarded=include_guarded,
                ansible_verbose=ansible_verbose,
            )
            app.run()
            code = app.exit_code
        except ImportError:
            console.print("[yellow]⚠  textual not installed — falling back to plain output[/yellow]")
            code = _deploy_plain(cfg, root, from_phase, install_collections, force,
                                 reconcile, include_guarded, ansible_verbose)
    else:
        code = _deploy_plain(cfg, root, from_phase, install_collections, force,
                             reconcile, include_guarded, ansible_verbose)

    if code == 0:
        render_success(cfg)
    return code


def _deploy_plain(
    cfg: dict,
    root: Path,
    from_phase: str | None,
    install_collections: bool,
    force: bool = False,
    reconcile: bool = True,
    include_guarded: bool = False,
    ansible_verbose: int = 0,
) -> int:
    runner = DeployRunner(
        cfg=cfg,
        root=root,
        from_phase=from_phase,
        install_collections=install_collections,
        force=force,
        reconcile=reconcile,
        include_guarded=include_guarded,
        ansible_verbose=ansible_verbose,
    )

    console.print(f"\n[bold]rodeo deploy[/bold]  {root}\n")

    # A live status line absorbs ProgressUpdate events without corrupting
    # log output (the old \r trick smeared lines). Non-TTY (CI) gets the
    # periodic LogLines the poll loops already emit, so nothing is lost.
    status = console.status("") if console.is_terminal else None
    try:
        return _print_events(runner, status)
    except KeyboardInterrupt:
        runner.terminate()
        if status is not None:
            status.stop()
        console.print("[yellow]Interrupted: the running step was stopped.[/yellow]")
        return 130


def _print_events(runner: DeployRunner, status: Any) -> int:
    """Print the runner's events until it ends; returns the exit code."""
    status_started = False

    def _stop_status() -> None:
        nonlocal status_started
        if status is not None and status_started:
            status.stop()
            status_started = False

    for event in runner.run():
        if isinstance(event, PhaseStarted):
            _stop_status()
            console.rule(f"[bold cyan]{event.phase}[/bold cyan]")
        elif isinstance(event, PhaseSkipped):
            labels = {"done": "already complete", "instruqt": "guarded — instruqt target"}
            label = labels.get(event.reason, "skipped")
            console.print(f"  [dim]skip[/dim]  {event.phase}  ({label})")
        elif isinstance(event, ProgressUpdate):
            if status is not None:
                m_e, s_e = divmod(int(event.elapsed), 60)
                m_t = int(event.total) // 60
                detail = f"  {event.detail}" if event.detail else ""
                status.update(f"[cyan]{event.step}[/cyan]{detail}  {m_e}:{s_e:02d} / {m_t}:00")
                if not status_started:
                    status.start()
                    status_started = True
        elif isinstance(event, LogLine):
            # markup=False: this is raw ansible/hauler/kubectl stdout, not Rich-
            # formatted text — arbitrary "[...]" in tool output (e.g. hauler's own
            # "adding file [/tmp/foo]" logging) crashes Rich's markup parser
            # otherwise (confirmed live: MarkupError, "closing tag '[/tmp/...]'
            # doesn't match any open tag", killed the whole deploy mid-run).
            console.print(event.line, markup=False)
        elif isinstance(event, PhaseDone):
            _stop_status()
            m, s = divmod(int(event.elapsed), 60)
            console.print(f"  [green]✓[/green]  {event.phase}  [dim]{m}:{s:02d}[/dim]")
        elif isinstance(event, PhaseFailed):
            _stop_status()
            console.print(f"[red]✗  {event.phase} failed (exit {event.rc})[/red]")
            return event.rc or 1
        elif isinstance(event, DeployComplete):
            _stop_status()

    return 0
