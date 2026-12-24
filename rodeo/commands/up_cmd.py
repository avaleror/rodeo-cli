"""rodeo up — the one-command on-ramp for new users.

Front door that ties together the pieces a beginner would otherwise wire by hand:

  check the host  →  install missing deps (with consent)  →  pick a lab that fits
  →  generate secrets silently  →  deploy  →  show how to log in.

Design choices that remove the classic friction:
  - File-based secrets (~/.rodeo/secrets.yaml): no `source rodeo-secrets.env`, no
    `??env:`, no `sudo -E`.
  - Self-escalation: `up` re-execs under sudo for the privileged deploy, so the user
    never types sudo or exports anything.
  - Lab auto-detection: run it inside a lab dir and it just continues; no --config-dir.
"""
from __future__ import annotations

import contextlib
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.markup import escape
from rich.prompt import Confirm, Prompt
from rich.table import Table

from .. import host_lock
from ..labfs import write_lab_file
from ..config import (
    ConfigError,
    find_ansible_root,
    find_lab_dir,
    keep_trust,
    load_config,
    validate_config,
)
from ..host_context import _TARGETS
from ..labseed import (
    PROFILE_EXAMPLE,
    custom_profile_dir,
    canonical_profile,
    fill_missing_from_profile,
    profile_kind,
    seed_lab,
)
from ..preflight import (
    PROFILE_SIZING,
    detect_host,
    missing_core_tools,
    profile_label,
    recommend_profile,
    run_preflight,
)
from ..privilege import (
    ensure_root,
    ensure_tmux_session,
    find_rodeo_bin,
    in_tmux,
    install_root_sigterm_handler,
    is_root,
    sudo_prefix,
    tmux_available,
)
from ..deployment.placement import placement_for, remote_placement
from ..paths import fix_invoking_ownership, invoking_home
from ..providers.remote_up import (
    AlreadyRunning,
    execute_aws_up,
    execute_aws_up_detached,
    on_cloud_host,
    on_ec2,
)
from ..secretgen import append_secret, ensure_plan_secrets, ensure_secrets_file, plan_secret_keys, secrets_path
from .deploy import execute_deploy

console = Console()

# Targets live in the host-context registry (built-ins + plugins); validated
# at load/deploy time by validate_config, and listed live for the prompt.


def _default_labs_root() -> Path:
    return invoking_home() / "rodeo-labs"


# Help text is built from the registries so new labs and targets show up.
_BUNDLED_PROFILES = ", ".join(f"'{n}'" for n in PROFILE_EXAMPLE)
# Built-in targets only: plugins load lazily, not at import time.
_BUILTIN_TARGETS = ", ".join(f"'{t}'" for t in sorted(_TARGETS))


@click.command("up")
@click.option("--profile", "profile", default=None,
              help=f"Lab to deploy: {_BUNDLED_PROFILES}. Or a custom profile name. "
                   "Default: recommended for your RAM.")
@click.option("--name", default=None, help="Lab name (the plan's name; also the lab directory without --dir).")
@click.option("--dir", "lab_dir", default=None, metavar="DIR",
              help="Where to create/use the lab (default: ~/rodeo-labs/<name>).")
@click.option("--yes", "-y", "assume_yes", is_flag=True, help="Accept defaults, no prompts.")
@click.option("--no-deploy", is_flag=True, help="Set up the lab and stop before deploying.")
@click.option("--no-tmux", is_flag=True,
              help="Skip tmux session wrapping (useful inside scripts or existing sessions).")
@click.option(
    "--target",
    "deployment_target",
    default=None,
    metavar="TARGET",
    help=f"Where this lab runs: {_BUILTIN_TARGETS}; plugins may add targets "
         "(aws/gcp = provision a cloud host then remote deploy; remote = the plan's "
         "remote_host: block over SSH). Default: auto-detect.",
)
@click.option("--resume", is_flag=True, hidden=True,
              help="Internal: continue after sudo re-exec.")
@click.option(
    "--reconcile/--no-reconcile",
    default=True,
    help="Pass through to deploy: re-run vms when VM memory/vCPU drifts "
         "(default on). Use --no-reconcile to skip drift checks.",
)
@click.option(
    "--instance-tier",
    "instance_tier",
    default=None,
    type=click.Choice(["budget", "recommended", "performance"], case_sensitive=False),
    help="AWS host size tier when --target aws (ignored if provider.instance_type is set). "
         "With --yes and no type/tier, defaults to recommended.",
)
@click.option(
    "--ref",
    "ref",
    default=None,
    metavar="GIT_REF",
    help="Branch, tag or SHA of rodeo-cli to run on the host "
         "(--target aws, gcp, or remote). "
         "Forces the host's checkout to it, even if rodeo is already installed — "
         "the only way a just-pushed commit reaches an existing host. "
         "Default: leave whatever the host has (first bootstrap installs main).",
)
@click.option(
    "--provisioner",
    "provisioner",
    default=None,
    type=click.Choice(["ansible", "lever"]),
    help="Who creates the lab's VMs, disks and libvirt networks: 'ansible' or 'lever' "
         "(profiles that support it). Unset, the plan decides. Saved in the lab plan.",
)
@click.option(
    "--detach",
    is_flag=True,
    help="--target aws, gcp, or remote: return once the host has started rodeo up, printing "
         "one JSON object (pid, log, host) on stdout; everything else goes to stderr. The "
         "deploy keeps running on the host: follow it with rodeo status --cloud. Exit 75 "
         "(and JSON) when a deploy is already running there.",
)
@host_lock.owner_option
def up_cmd(profile: str | None, name: str | None, lab_dir: str | None,
           assume_yes: bool, no_deploy: bool, no_tmux: bool,
           deployment_target: str | None, resume: bool, reconcile: bool,
           instance_tier: str | None, ref: str | None, detach: bool,
           provisioner: str | None = None) -> None:
    """Bring up a SUSE/Rancher learning lab in one command.

    Runs inside a tmux session automatically so the deploy survives SSH or
    Instruqt disconnects. Re-attach any time with: tmux attach -t rodeo-<profile>
    """
    args = dict(profile=profile, name=name, lab_dir=lab_dir, assume_yes=assume_yes,
                no_deploy=no_deploy, no_tmux=no_tmux, deployment_target=deployment_target,
                resume=resume, reconcile=reconcile, instance_tier=instance_tier, ref=ref,
                provisioner=provisioner)
    if not detach:
        _up(**args)
        return
    # stdout carries only the JSON result: everything rodeo prints on the way
    # (rich consoles included, they write to sys.stdout) goes to stderr.
    real_stdout = sys.stdout
    with contextlib.redirect_stdout(sys.stderr):
        _up(**{**args, "no_tmux": True}, detach_out=real_stdout)


def _up(profile: str | None, name: str | None, lab_dir: str | None,
        assume_yes: bool, no_deploy: bool, no_tmux: bool,
        deployment_target: str | None, resume: bool, reconcile: bool,
        instance_tier: str | None, ref: str | None, detach_out=None,
        provisioner: str | None = None) -> None:
    # --- tmux self-wrap (first thing, before any side effects) ---
    # Skip on Instruqt — the challenge terminal is managed by Instruqt itself.
    # Skip when: already in tmux, --no-tmux, --no-deploy (short-lived), --resume (root re-exec).
    on_instruqt = _detect_target() == "instruqt"
    if not (no_tmux or no_deploy or resume or in_tmux() or on_instruqt):
        session = f"rodeo-{profile or 'up'}"
        if tmux_available():
            # A running tmux server gives the session its own environment, not ours.
            ensure_tmux_session(session, sys.argv + host_lock.owner_args())  # does not return unless already in tmux
        else:
            console.print(
                "[yellow]⚠  tmux not found — deploy will not survive a disconnect.[/yellow]\n"
                f"  Install it:  {_tmux_install_hint()}\n"
                "  Then re-run: rodeo up\n"
            )

    host = detect_host()

    # Resolve the lab directory (explicit > detected > to-be-created).
    lab: Path | None = None
    if lab_dir:
        lab = Path(lab_dir).expanduser().resolve()
    elif not resume:
        # An explicit --profile names the lab to deploy: the last lab used
        # (~/.rodeo/last_lab) must not replace it. Without this, `rodeo up
        # --profile rancher` from any directory redeployed whatever lab ran
        # last, of any profile.
        detected = find_lab_dir(use_last_lab=profile is None)
        if detected is not None:
            lab = detected

    if resume:
        # Re-entered as root after escalation: lab + secrets already prepared.
        if lab is None:
            console.print("[red]✗  --resume needs --dir.[/red]")
            raise SystemExit(2)
        _deploy(lab, assume_yes=True, reconcile=reconcile)
        return

    # Resolve deployment target: explicit flag > existing plan > auto-detect > prompt.
    # Only prompt when the value came from auto-detection — if the plan or the
    # --target flag already provided it, asking again is noise (and crashes on
    # non-interactive stdin with EOFError).
    _needs_prompt = False
    if deployment_target is None:
        if lab is not None and (lab / "rodeo-plan.yaml").exists():
            import yaml as _yaml
            _plan = _yaml.safe_load((lab / "rodeo-plan.yaml").read_text()) or {}
            _stored = _plan.get("deployment_target")
            if _stored:
                deployment_target = _stored
            else:
                deployment_target = _detect_target()
                _needs_prompt = True
        else:
            deployment_target = _detect_target()
            _needs_prompt = True
        if not assume_yes and _needs_prompt:
            from ..host_context import known_targets

            deployment_target = Prompt.ask(
                "Where is this running?",
                choices=known_targets(),
                default=deployment_target,
            )

    deployment_target = (deployment_target or "").strip().lower() or None
    from ..host_context import is_known_target, known_targets

    if deployment_target and not is_known_target(deployment_target):
        console.print(
            f"[red]✗  Unknown target '{deployment_target}' — "
            f"use one of: {', '.join(known_targets())}.[/red]"
        )
        raise SystemExit(2)

    console.print("\n[bold]rodeo up[/bold] — let's get a lab running.\n")

    profile = canonical_profile(profile)
    if profile and profile_kind(profile) is None:
        _install_from_catalog(profile)

    # AWS from a laptop = control plane: provision EC2, then remote-run up.
    # On the EC2 guest itself (IMDS), fall through to a normal local deploy
    # with baremetal phase behaviour.
    # Same for gcp: provision a GCE VM, then remote-run up there.
    own = placement_for(str(deployment_target))
    is_cloud = own is not None and own.acquire == "provider"
    placed = remote_placement(str(deployment_target), resume=resume, on_cloud_host=on_cloud_host)
    aws_control_plane = placed is not None and placed.acquire == "provider"
    # remote = a KVM host the operator already owns: this machine only ships the lab and
    # runs `rodeo up` on the host over SSH, exactly like the AWS path minus the provisioning.
    remote_control_plane = placed is not None and placed.acquire == "static"
    # Both control planes skip every local host check: nothing is deployed here.
    control_plane = aws_control_plane or remote_control_plane

    if detach_out is not None and not control_plane:
        console.print(
            "[red]✗  --detach only applies to a control plane: rodeo up --target aws or gcp from "
            "outside that cloud, or --target remote (local deploys have no detach yet).[/red]"
        )
        raise SystemExit(2)

    if ref and not control_plane:
        # --ref only steers the *remote* bootstrap. Ignoring it silently would
        # let someone believe a local deploy is running the pinned code.
        console.print(
            f"[yellow]⚠  --ref {ref} ignored — it only applies on a control plane "
            "(rodeo up --target aws or gcp from outside that cloud, or "
            "--target remote).[/yellow]\n"
        )

    # A machine that cannot host labs (macOS, SLES 15, ...) is a control plane:
    # it may seed a lab (--no-deploy) but never deploys one locally, and never
    # installs KVM host packages.
    cannot_host = ""
    if not control_plane and _runs_on_this_machine(lab, profile):
        from ..hostos import control_plane_hint, kvm_host_problem

        cannot_host = kvm_host_problem()
        if cannot_host and not no_deploy:
            console.print(f"[red]✗  {cannot_host}.[/red]\n{control_plane_hint()}")
            raise SystemExit(2)
        if cannot_host:
            console.print(f"[dim]{cannot_host}: setting up the lab only.[/dim]\n")

    # A lab with a `registration:` block registers the host (registration.host_step)
    # before install-deps, so a BYOS SLES host has its repos when the KVM stack goes in.
    # That needs the lab's secrets, so host dependencies wait until after step 3.
    # The lab may not exist yet: look at the plan step 2 will deploy (the profile's).
    local_host = not control_plane and not cannot_host
    registering = local_host and _plan_has_registration(_planned_lab(lab, profile))
    deps_done = False
    if local_host:
        _print_host(host)
        # 1. Host dependencies.
        if registering:
            console.print("[dim]This lab registers the host (registration:): host dependencies "
                          "are installed after registration, at deploy time.[/dim]")
        elif not _ensure_host_ready(host, assume_yes):
            raise SystemExit(1)
        else:
            deps_done = True
            host = detect_host()  # re-read after any install
    else:
        console.print(
            f"[dim]{_CLOUD_LABEL.get(str(deployment_target), 'Cloud')} control plane — will "
            "provision a VM and remote-run rodeo up on it (phases run as baremetal there).[/dim]\n"
            if aws_control_plane else
            "[dim]Control plane — will ship this lab to the KVM host in remote_host: and "
            "run rodeo up there (phases run as baremetal on the host).[/dim]\n"
        )

    # 2. A lab to deploy.
    lab_ready = lab is not None and (
        (lab / "rodeo-plan.yaml").exists() or (lab / "definition.yaml").exists()
    )
    if not lab_ready:
        if control_plane:
            # The control plane has no nested-KVM sizing; require an explicit profile.
            chosen = profile or "harvester"
        else:
            chosen = profile or _choose_profile(host, assume_yes)
        kind = profile_kind(chosen)
        if kind is None:
            console.print(
                f"[red]✗  No profile named '{chosen}'.[/red]  "
                f"Use rancher / test / harvester, or create your own: [bold]rodeo new {chosen}[/bold]"
            )
            raise SystemExit(1)
        if kind == "custom" and lab is None:
            # Custom profiles are editable and writable — deploy them in place.
            lab = custom_profile_dir(chosen)
            console.print(f"\n[bold]Deploying custom profile '{chosen}'[/bold] from [cyan]{lab}[/cyan]")
        else:
            lab_name = name or (lab.name if lab else chosen)
            if lab is None:
                lab = _default_labs_root() / lab_name
            console.print(f"\n[bold]Setting up the '{chosen}' lab[/bold] at [cyan]{lab}[/cyan] "
                          f"([dim]{profile_label(chosen)}[/dim])")
            seed_lab(chosen, lab, force=False, deployment_target=deployment_target,
                     name=lab_name)
    else:
        console.print(f"\nUsing existing lab at [cyan]{lab}[/cyan].")
        if profile and is_cloud and not aws_control_plane:
            # On the AWS host: the laptop shipped only the plan files, so add
            # the bundled profile's custom/scripts, checks/, manifests/...
            with keep_trust(lab):
                added = fill_missing_from_profile(profile, lab)
            if added:
                console.print(
                    f"[dim]Added from the '{canonical_profile(profile)}' profile: "
                    f"{', '.join(added)}[/dim]"
                )
        # Persist deployment_target back to the plan so the root re-exec sees
        # the resolved value (e.g. --target flag on a re-run of an existing lab).
        _plan_path = lab / "rodeo-plan.yaml"
        if _plan_path.exists():
            import yaml as _yaml
            _plan_data = _yaml.safe_load(_plan_path.read_text()) or {}
            if _plan_data.get("deployment_target") != deployment_target:
                _plan_data["deployment_target"] = deployment_target
                with keep_trust(lab):
                    write_lab_file(lab, "rodeo-plan.yaml", _yaml.dump(_plan_data, default_flow_style=False), 0o644)

    if provisioner and lab is not None:
        _save_provisioner(lab, provisioner)

    if local_host:
        # Step 2 settled the lab: its own plan decides (the guess at step 1 may be off).
        registering = _plan_has_registration(lab)
        if registering and deps_done:
            console.print("[yellow]⚠  This lab registers the host (registration:), but host "
                          "dependencies were already installed: registering now.[/yellow]")
        elif not registering and not deps_done:
            if not _ensure_host_ready(host, assume_yes):
                raise SystemExit(1)
            host = detect_host()

    if local_host and not no_deploy and lab is not None and (lab / "rodeo-plan.yaml").exists():
        # Refuse a busy host before the questions, the registration and sudo.
        host_lock.check_deploy(load_config("rodeo-plan.yaml", config_dir=str(lab)))

    # 3. Secrets — silent, file-based.
    _, _, created = ensure_secrets_file()
    where = "~/.rodeo/secrets.yaml"
    console.print(f"[green]✓[/green]  Secrets {'generated' if created else 'found'} ({where}).")
    if lab is not None and (lab / "rodeo-plan.yaml").exists():
        _ensure_plan_secrets(lab / "rodeo-plan.yaml", assume_yes)

    if no_deploy:
        console.print("\n[bold]Ready.[/bold] To deploy when you are:")
        console.print(f"  cd {lab}")
        console.print("  rodeo up")
        return

    # 4. Confirm + deploy.
    if not assume_yes and not Confirm.ask("\nDeploy now? (takes ~1-2 h on nested KVM)", default=True):
        console.print("Nothing deployed. Re-run [bold]rodeo up[/bold] when ready.")
        return

    from ..hooks import begin_operation

    # Once per `rodeo up`: the root re-exec (--resume) continues this operation.
    begin_operation(lab, "up")

    if remote_control_plane:
        assert lab is not None
        _remote_control_plane_deploy(lab, profile=profile, ref=ref, detach_out=detach_out)
        return

    if aws_control_plane:
        assert lab is not None
        _aws_control_plane_deploy(
            lab,
            target=str(deployment_target),
            profile=profile,
            instance_tier=instance_tier,
            assume_yes=assume_yes,
            ref=ref,
            detach_out=detach_out,
        )
        return

    # On EC2 with deployment_target aws: run local phases as baremetal.
    cloud = is_cloud
    local_target = "baremetal" if cloud else deployment_target
    if cloud and lab is not None:
        _plan_path = lab / "rodeo-plan.yaml"
        if _plan_path.exists():
            import yaml as _yaml
            _plan_data = _yaml.safe_load(_plan_path.read_text()) or {}
            # Keep aws/gcp in the plan for destroy --cloud; phases use baremetal below.
            if _plan_data.get("deployment_target") != deployment_target:
                _plan_data["deployment_target"] = deployment_target
                with keep_trust(lab):
                    write_lab_file(lab, "rodeo-plan.yaml", _yaml.dump(_plan_data, default_flow_style=False), 0o644)

    if registering:
        assert lab is not None
        _register_host(lab, host, assume_yes)

    if not is_root():
        console.print("\n[bold]Switching to root for the install[/bold] (sudo)…")
        resume_args = ["up", "--resume", "--dir", str(lab), "--yes",
                       "--target", local_target]
        resume_args.append("--reconcile" if reconcile else "--no-reconcile")
        resume_args += host_lock.owner_args()
        ensure_root(resume_args)  # does not return
    elif os.environ.get("SUDO_USER"):
        # Already root here without going through ensure_root()'s own relaunch
        # above — e.g. the AWS remote deploy script invokes us via an outer
        # `sudo -n bash -lc "rodeo up ..."`, so rodeo itself is never the
        # process sudo launched. ensure_root() is where the "hand ~/.rodeo
        # back to the invoking user on exit" hook normally gets registered;
        # since that path is skipped here, register it directly so
        # ~/.rodeo doesn't stay root-owned forever (every later `rodeo
        # status`/`rodeo ssh` would otherwise need sudo too).
        import atexit

        atexit.register(fix_invoking_ownership)
        # The self re-exec lands here too (`up --resume` as root), so this is
        # where it learns to stop its ansible/ssh group on a relayed SIGTERM.
        install_root_sigterm_handler()

    _deploy(lab, assume_yes=assume_yes, reconcile=reconcile)


def _remote_control_plane_deploy(
    lab: Path,
    *,
    profile: str | None,
    ref: str | None = None,
    detach_out=None,
) -> None:
    """Ship *lab* to the plan's KVM host and run ``rodeo up --target baremetal`` there.

    With *detach_out* (``--detach``) it returns once the host has started the deploy and
    writes that record there as one JSON line; follow it with ``rodeo status --cloud``.
    """
    from ..providers.remote_host import execute_remote_up, host_block, ssh_user

    try:
        # secrets="all", like the aws path: validate_config needs ??key placeholders resolved.
        cfg = load_config("rodeo-plan.yaml", config_dir=str(lab), secrets="all")
        validate_config(cfg)
    except (ConfigError, ValueError) as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)

    from ..host_context import apply_host_context

    cfg, hc_notes = apply_host_context(cfg, host_facts={})
    for line in hc_notes:
        console.print(f"[dim]host-context: {line}[/dim]")
    # The host inherits the overlays (disk_gb, caches) through the shipped plan.
    _persist_plan_overlays(lab, cfg)

    host_name = str(host_block(cfg).get("host"))
    console.print(
        f"\n[bold]Deploying to KVM host[/bold]  [cyan]{ssh_user(cfg)}@{host_name}[/cyan]…"
    )
    try:
        host, record = execute_remote_up(
            cfg, profile=profile or _infer_lab_profile(lab), ref=ref, plan_dir=lab,
            detach=detach_out is not None,
        )
    except AlreadyRunning as exc:
        if detach_out is None:
            console.print(f"[red]✗  {escape(str(exc))}[/red]")
            raise SystemExit(75)
        detach_out.write(json.dumps(exc.info, sort_keys=True) + "\n")
        detach_out.flush()
        raise SystemExit(75)
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)
    if detach_out is not None:
        assert record is not None
        detach_out.write(json.dumps(record, sort_keys=True) + "\n")
        detach_out.flush()
        return
    console.print(_remote_done_message(cfg, host.public_ip))


def _remote_done_message(cfg: dict, ip: str) -> str:
    """Closing lines of a remote deploy: the UIs this topology has, on the operator's host."""
    from ..inventory import harvester_vm_names

    lines = [f"\n[green]✓[/green]  Remote deploy finished on [cyan]{ip}[/cyan]."]
    if harvester_vm_names(cfg):
        lines.append(f"  Harvester UI:  https://{ip}:8443")
    if "rancher" in cfg.get("vms", {}):
        lines.append(f"  Rancher UI:    https://{ip}:30002")
    lines.append(f"  Host log:      ssh {ip} 'cat ~/.rodeo/logs/remote-up.log'\n")
    return "\n".join(lines)


_CLOUD_LABEL = {"aws": "AWS", "gcp": "GCP"}


def _aws_control_plane_deploy(
    lab: Path,
    *,
    target: str = "aws",
    profile: str | None,
    instance_tier: str | None,
    assume_yes: bool,
    ref: str | None = None,
    detach_out=None,
) -> None:
    """Provision a cloud VM (EC2 or GCE, per *target*) and remote-run ``rodeo up`` on it.

    With *detach_out* (``--detach``) it returns once the host has started the
    deploy and writes the record as one JSON line to that stream.
    """
    try:
        cfg = load_config("rodeo-plan.yaml", config_dir=str(lab), secrets="all")
    except ValueError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)

    # Resolve lab profile name for the instance catalog (not engine type).
    lab_profile = profile or _infer_lab_profile(lab) or "harvester"
    try:
        resolve = _resolve_gcp_instance_choice if target == "gcp" else _resolve_aws_instance_choice
        cfg = resolve(
            cfg,
            lab=lab,
            lab_profile=lab_profile,
            instance_tier=instance_tier,
            assume_yes=assume_yes,
        )
        validate_config(cfg)
    except (ConfigError, ValueError) as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)

    from ..host_context import apply_host_context

    cfg, hc_notes = apply_host_context(cfg, host_facts={})
    for line in hc_notes:
        console.print(f"[dim]host-context: {line}[/dim]")
    # Persist overlays into the lab plan so the remote host inherits disk_gb / nvme.
    _persist_plan_overlays(lab, cfg)

    provider = cfg.get("provider") or {}
    label = _CLOUD_LABEL.get(target, target)
    if target == "gcp":
        from ..providers.gcp import credentials_identity

        cred_ok, cred_detail = credentials_identity()
    else:
        from ..awscli import boto3_identity

        cred_ok, cred_detail = boto3_identity(str(provider.get("region") or ""))
    if not cred_ok:
        console.print(f"[red]✗  {label} credentials: {escape(cred_detail)}[/red]")
        raise SystemExit(1)
    console.print(f"[green]✓[/green]  {label} credentials: {cred_detail}")
    console.print(
        f"\n[bold]Provisioning {label} KVM host[/bold]  "
        f"[cyan]{provider.get('instance_type')}[/cyan] "
        f"in [cyan]{provider.get('zone') or provider.get('region')}[/cyan]…"
    )
    try:
        # Hint catalog profile for AwsHostProvider.apply_instance_selection
        if isinstance(cfg.get("provider"), dict):
            cfg["provider"] = {**cfg["provider"], "lab_profile": lab_profile}
            if target == "aws":
                from ..tracking import for_plan

                cfg["provider"]["tracking"] = for_plan(cfg)
        if detach_out is not None:
            _, record = execute_aws_up_detached(
                cfg, profile=profile or lab_profile, ref=ref, plan_dir=lab,
            )
            console.print(f"[green]✓[/green]  rodeo up started on the host (pid {record.get('pid')}). "
                          f"Follow it with: rodeo status --cloud --config-dir {lab}")
            detach_out.write(json.dumps(record, sort_keys=True) + "\n")
            detach_out.flush()
            return
        provisioned = execute_aws_up(
            cfg, profile=profile or lab_profile, ref=ref, plan_dir=lab,
        )
    except AlreadyRunning as exc:
        console.print(f"[yellow]⚠  {escape(str(exc))}. Follow it with: rodeo status --cloud --config-dir {lab}[/yellow]")
        detach_out.write(json.dumps(exc.info, sort_keys=True) + "\n")
        detach_out.flush()
        raise SystemExit(75)
    except ConfigError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)

    console.print(_aws_done_message(
        cfg, lab, provisioned.public_ip, provisioned.provider_id,
        expires_at=provisioned.labels.get("expires_at", ""),
    ))


def _tmux_install_hint() -> str:
    """How to install tmux on this machine (issue #224: a Mac got the zypper line)."""
    if sys.platform == "darwin":
        return "brew install tmux"
    return "sudo zypper install -y tmux   (or apt/dnf)"


def _aws_done_message(
    cfg: dict, lab: Path, ip: str, instance_id: str | None, *, expires_at: str = ""
) -> str:
    """Closing lines of an AWS deploy: only the UIs this topology has.

    The Harvester line used to print for every profile, so a rancher lab
    pointed people at an :8443 nothing listens on. The teardown command names
    the lab dir: with --profile the operator is usually not inside it.
    """
    from ..inventory import harvester_vm_names

    lines = [
        f"\n[green]✓[/green]  Remote deploy finished on [cyan]{ip}[/cyan] "
        f"(instance {instance_id or '-'})."
    ]
    if harvester_vm_names(cfg):
        lines.append(f"  Harvester UI:  https://{ip}:8443")
    if "rancher" in cfg.get("vms", {}):
        lines.append(f"  Rancher UI:    https://{ip}:30002")
    if expires_at:
        lines.append(
            f"  Self-destructs:  {expires_at} (dead-man switch, provider.ttl_hours)"
        )
    lines.append(f"  Tear down host:  rodeo destroy --cloud --yes --config-dir {lab}\n")
    return "\n".join(lines)


def _install_from_catalog(profile: str) -> None:
    """Install the catalog rodeo *profile* as a custom profile; no-op when it is not listed."""
    from .. import catalog

    entry = catalog.find(profile)
    if entry is None:
        return
    console.print(f"[bold]'{profile}'[/bold] is a published rodeo: fetching [cyan]{entry['repo']}[/cyan]"
                  + (f" at {entry['ref']}" if entry["ref"] else "") + "...")
    try:
        dest = catalog.install(profile, entry["repo"], entry["ref"])
    except (FileExistsError, FileNotFoundError, ValueError, RuntimeError) as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)
    console.print("[dim]A catalog rodeo is a third-party repository: review it, then run "
                  "rodeo trust in it before deploying.[/dim]")
    warning = catalog.language_warning(dest, entry["repo"], entry["ref"])
    if warning:
        console.print(f"[yellow]⚠  {warning}[/yellow]", highlight=False)
    console.print(f"[dim]Installed as {dest}[/dim]\n")


def _runs_on_this_machine(lab: Path | None, profile: str | None) -> bool:
    """Whether a local `rodeo up` would run lab phases (kvm_host) on this machine.

    lab-in-a-box builds the VMs itself, so its profiles are not treated as
    local KVM deploys here.
    """
    import yaml as _yaml

    from ..labseed import resolve_profile_source

    plan = None
    if lab is not None and (lab / "rodeo-plan.yaml").is_file():
        plan = lab / "rodeo-plan.yaml"
    elif profile:
        try:
            plan = resolve_profile_source(profile) / "rodeo-plan.yaml"
        except FileNotFoundError:
            return True  # unknown profile: the normal error comes later
    if plan is None or not plan.is_file():
        return True
    ptype = (_yaml.safe_load(plan.read_text()) or {}).get("type", "suse-virt")
    if ptype == "lab-in-a-box":
        return False
    try:
        from ..profiles import get_profile

        return "kvm_host" in get_profile(str(ptype)).phases
    except ValueError:
        return True


def _infer_lab_profile(lab: Path) -> str | None:
    """Best-effort profile name for an existing lab, in this order:

    1. the lab directory name, when it is a profile key;
    2. the profile rodeo recorded in the plan (provider.lab_profile);
    3. a key that is the whole plan name or its leading "<key>-" part, picking
       the LONGEST such key (live-caught 2026-09-14: "virt-workshop-aws-2n-rodeo"
       must not resolve to the shorter "virt-workshop-aws");
    4. the plan's type, when it is a profile key.

    A key that only appears inside the plan name is not a match (#455: a
    kvm-hosts plan named "protect-cloud-test" was taken for the "test" profile).
    """
    name = lab.name.strip()
    from ..labseed import PROFILE_ALIASES

    # Labs seeded before a rename keep the old name in their dir/plan name.
    known = [*PROFILE_EXAMPLE, *PROFILE_ALIASES]

    def _canon(key: str) -> str:
        return PROFILE_ALIASES.get(key, key)

    if name in known:
        return _canon(name)
    plan = lab / "rodeo-plan.yaml"
    if not plan.is_file():
        return None
    import yaml as _yaml

    data = _yaml.safe_load(plan.read_text()) or {}
    if not isinstance(data, dict):
        return None
    provider = data.get("provider")
    recorded = str((provider or {}).get("lab_profile") or "") if isinstance(provider, dict) else ""
    if recorded in known:
        return _canon(recorded)
    pname = str(data.get("name") or "")
    matches = [key for key in known if pname == key or pname.startswith(f"{key}-")]
    if matches:
        return _canon(max(matches, key=len))
    ptype = str(data.get("type") or "")
    if ptype in known:
        return _canon(ptype)
    return None


def _resolve_gcp_instance_choice(
    cfg: dict,
    *,
    lab: Path,
    lab_profile: str,
    instance_tier: str | None,
    assume_yes: bool,
) -> dict:
    """GCP twin of _resolve_aws_instance_choice: fill provider type, project, region,
    machine type and, for shapes without local SSD, a boot disk that holds the pool."""
    from ..host_context import _planned_disk_gb
    from ..providers.gcp import (
        MIN_BOOT_DISK_GB,
        default_project,
        default_region,
        has_local_ssd,
    )
    from ..providers.instance_catalog import TIERS, catalog_for_profile, normalize_tier, resolve_instance_type

    provider = dict(cfg.get("provider") or {})
    provider.setdefault("type", "gcp")
    if not str(provider.get("project") or "").strip():
        provider["project"] = default_project()
        console.print(f"[dim]provider.project not set, using {provider['project']}[/dim]")
    if not str(provider.get("region") or "").strip():
        zone = str(provider.get("zone") or "").strip()
        provider["region"] = zone.rsplit("-", 1)[0] if zone else default_region()
        console.print(f"[dim]provider.region not set, using {provider['region']}[/dim]")
    explicit = str(provider.get("instance_type") or "").strip()
    tier_cli = instance_tier or str(provider.get("instance_tier") or "").strip() or None
    if not explicit and not tier_cli and not assume_yes:
        catalog = catalog_for_profile(lab_profile, "gcp")
        tiers = [t for t in TIERS if t in catalog]
        console.print(f"\n[bold]GCP machine type[/bold] for profile [cyan]{lab_profile}[/cyan]:\n")
        for i, tier in enumerate(tiers, start=1):
            offer = catalog[tier]
            mark = " (default)" if tier == "recommended" else ""
            console.print(f"  {i}) [bold]{tier}[/bold]{mark}  [cyan]{offer.instance_type}[/cyan]  {offer.notes}")
        numbers = [str(i) for i in range(1, len(tiers) + 1)]
        choice = Prompt.ask("\nPick a size", choices=numbers + tiers,
                            default=str(tiers.index("recommended") + 1))
        tier_cli = tiers[int(choice) - 1] if choice in numbers else normalize_tier(choice)
    itype, tier_used = resolve_instance_type(
        profile=lab_profile, instance_type=explicit or None, instance_tier=tier_cli, provider="gcp",
    )
    provider["instance_type"] = itype
    if tier_used:
        provider["instance_tier"] = tier_used
    if not has_local_ssd(itype) and not provider.get("boot_disk_gb"):
        # No local SSD: the image pool lives on the boot disk, so size it for the guests.
        need = _planned_disk_gb(cfg)
        provider["boot_disk_gb"] = max(MIN_BOOT_DISK_GB, need + 60)
        console.print(f"[dim]{itype} has no local SSD: boot disk {provider['boot_disk_gb']} GB "
                      f"(guests need ~{need} GB)[/dim]")
    provider["lab_profile"] = lab_profile
    cfg = {**cfg, "provider": provider}
    _persist_plan_overlays(lab, cfg)  # re-runs and destroy keep the same choice
    return cfg


def _unset_or_placeholder(value) -> bool:
    """True for an empty plan value or an example placeholder like subnet-CHANGE-ME."""
    text = str(value or "").strip()
    return not text or "change-me" in text.lower()


def _resolve_aws_instance_choice(
    cfg: dict,
    *,
    lab: Path,
    lab_profile: str,
    instance_tier: str | None,
    assume_yes: bool,
) -> dict:
    """Pick instance_type from explicit type, CLI tier, prompt, or recommended."""
    from ..providers.aws import AwsHostProvider
    from ..providers.instance_catalog import (
        TIERS,
        catalog_for_profile,
        normalize_tier,
        resolve_instance_type,
    )

    from ..providers.aws import default_region

    provider = dict(cfg.get("provider") or {})
    # No provider block (or a partial one): any profile still deploys with
    # `rodeo up --profile <name> --target aws`. The defaults are written back
    # to the plan so re-runs and `rodeo destroy --cloud` use the same values.
    provider.setdefault("type", "aws")
    if not str(provider.get("region") or "").strip():
        provider["region"] = default_region()
        console.print(f"[dim]provider.region not set, using {provider['region']}[/dim]")
    explicit = str(provider.get("instance_type") or "").strip()
    tier_cli = instance_tier or str(provider.get("instance_tier") or "").strip() or None

    if not explicit and not tier_cli and not assume_yes:
        catalog = catalog_for_profile(lab_profile)
        # Not every profile offers every tier (virt-workshop has no budget).
        tiers = [t for t in TIERS if t in catalog]
        console.print(f"\n[bold]AWS instance size[/bold] for profile [cyan]{lab_profile}[/cyan]:\n")
        for i, tier in enumerate(tiers, start=1):
            offer = catalog[tier]
            mark = " (default)" if tier == "recommended" else ""
            console.print(
                f"  {i}) [bold]{tier}[/bold]{mark}  "
                f"[cyan]{offer.instance_type}[/cyan]  — {offer.notes}"
            )
        numbers = [str(i) for i in range(1, len(tiers) + 1)]
        choice = Prompt.ask(
            "\nPick a size",
            choices=numbers + tiers,
            default=str(tiers.index("recommended") + 1),
        )
        if choice in numbers:
            tier_cli = tiers[int(choice) - 1]
        else:
            tier_cli = normalize_tier(choice)

    itype, tier_used = resolve_instance_type(
        profile=lab_profile,
        instance_type=explicit or None,
        instance_tier=tier_cli,
    )
    provider["instance_type"] = itype
    if tier_used:
        provider["instance_tier"] = tier_used
    # The example plans ship `subnet-CHANGE-ME`: a placeholder means "not set".
    if _unset_or_placeholder(provider.get("subnet_id")):
        provider["subnet_id"] = AwsHostProvider().default_subnet(provider, instance_type=itype)
        console.print(
            f"[dim]provider.subnet_id not set, using {provider['subnet_id']} "
            f"(default VPC, {provider['region']})[/dim]"
        )
    provider["lab_profile"] = lab_profile
    cfg = {**cfg, "provider": provider}

    # Persist so re-runs and destroy keep the same type.
    _persist_plan_overlays(lab, cfg)

    # Pre-flight availability (also runs again inside provision if creating).
    AwsHostProvider().assert_available(provider, count=1)
    console.print(
        f"[green]✓[/green]  {itype} available in {provider.get('region')} "
        f"(profile={lab_profile}"
        + (f", tier={tier_used}" if tier_used else "")
        + ")."
    )
    return cfg


def _save_provisioner(lab: Path, provisioner: str) -> None:
    """Save --provisioner in the lab plan, so the root re-exec and a remote host see it."""
    import yaml as _yaml

    plan_path = lab / "rodeo-plan.yaml"
    if not plan_path.is_file():
        return
    data = _yaml.safe_load(plan_path.read_text()) or {}
    if not isinstance(data, dict) or data.get("provisioner", "ansible") == provisioner:
        return
    data["provisioner"] = provisioner
    with keep_trust(lab):
        write_lab_file(lab, "rodeo-plan.yaml", _yaml.dump(data, default_flow_style=False), 0o644)


def _persist_plan_overlays(lab: Path, cfg: dict) -> None:
    """Write host-context overlays and the resolved provider back into rodeo-plan.yaml."""
    import yaml as _yaml

    plan_path = lab / "rodeo-plan.yaml"
    if not plan_path.is_file():
        return
    data = _yaml.safe_load(plan_path.read_text()) or {}
    if not isinstance(data, dict):
        return
    if isinstance(cfg.get("resources"), dict):
        data["resources"] = cfg["resources"]
    if isinstance(cfg.get("storage"), dict):
        storage = data.setdefault("storage", {})
        if isinstance(storage, dict):
            storage.update({k: v for k, v in cfg["storage"].items() if k in ("backend",)})
    if isinstance(cfg.get("provider"), dict):
        # lab_profile is a runtime hint for the instance catalog, not plan data.
        provider = data.setdefault("provider", {})
        if isinstance(provider, dict):
            provider.update({k: v for k, v in cfg["provider"].items() if k != "lab_profile"})
    if isinstance(cfg.get("libvirt"), dict):
        libvirt = data.setdefault("libvirt", {})
        if isinstance(libvirt, dict):
            for key in ("disk_cache", "disk_io"):
                if key in cfg["libvirt"]:
                    libvirt[key] = cfg["libvirt"][key]
    with keep_trust(lab):
        write_lab_file(lab, "rodeo-plan.yaml", _yaml.safe_dump(data, sort_keys=False, default_flow_style=False), 0o644)


# --------------------------------------------------------------------------- #
# Steps
# --------------------------------------------------------------------------- #

def _ensure_plan_secrets(plan_path: Path, assume_yes: bool) -> None:
    """Generate the plan's own ??key secrets; ask for the operator-supplied ones."""
    import yaml

    plan = yaml.safe_load(plan_path.read_text()) or {}
    from ..config import LAB_SECRETS_FILE

    generated, missing = ensure_plan_secrets(plan, lab_path=plan_path.parent / LAB_SECRETS_FILE)
    if generated:
        console.print(f"[green]✓[/green]  Generated lab secrets: {', '.join(generated)}")
    if missing and plan.get("type") == "lab-in-a-box":
        missing = _ask_lab_in_a_box_secrets(plan, missing, plan_path.parent, assume_yes)
    if not missing:
        return
    if assume_yes:
        console.print(
            f"[red]✗[/red]  This lab needs secrets only you can provide: {', '.join(missing)}\n"
            f"   Add them to {secrets_path()} (key: \"value\") and re-run."
        )
        raise SystemExit(1)
    for key in missing:
        value = Prompt.ask(f"Value for secret [bold]{key}[/bold]", password=True)
        if not value:
            raise SystemExit(f"{key} is required.")
        append_secret(secrets_path(), key, value)
    console.print(f"[green]✓[/green]  Saved {', '.join(missing)} to {secrets_path()}")


def _ask_lab_in_a_box_secrets(plan: dict, missing: list[str], lab: Path, assume_yes: bool) -> list[str]:
    """Ask for the missing secrets only lab_in_a_box uses, letting each be left to lab-in-a-box.

    Answers are kept where the user says (the deploy reads them back from there);
    with ``assume_yes`` nothing is asked and all of them go to lab-in-a-box as
    written. Returns the missing secrets rodeo itself needs, for the usual prompt.
    """
    from ..secret_prompt import SECTION, ask, note_passed_through

    outside = plan_secret_keys({k: v for k, v in plan.items() if k != SECTION})
    passed = [k for k in missing if k not in outside]
    if passed and assume_yes:
        note_passed_through(passed)
    elif passed:
        ask(passed, lab, can_skip=False)
    return [k for k in missing if k in outside]


def _print_host(host: dict) -> None:
    t = Table(show_header=False, box=None, pad_edge=False)
    t.add_column(style="dim")
    t.add_column()
    ram = host["ram_total_gib"]
    t.add_row("RAM", f"{ram} GiB total, {host['ram_avail_gib']} GiB available" if ram else "unknown")
    t.add_row("CPUs", str(host["cpus"]) if host["cpus"] else "unknown")
    disk = host["disk_free_gib"]
    t.add_row("Disk", f"{disk} GiB free in {host['image_dir']}" if disk >= 0 else "unknown")
    t.add_row("KVM", "[green]ready[/green]" if host["has_kvm"] else "[red]/dev/kvm missing[/red]")
    t.add_row("Nested virt", "[green]on[/green]" if host["nested"] else "[yellow]off/unknown[/yellow]")
    t.add_row("Package mgr", host["pkg_mgr"])
    console.print(t)


def _planned_lab(lab: Path | None, profile: str | None) -> Path | None:
    """The config-dir whose plan step 2 will deploy: the lab's, else the profile's source."""
    if lab is not None and (lab / "rodeo-plan.yaml").is_file():
        return lab
    if not profile:
        return lab
    from ..labseed import resolve_profile_source

    try:
        return resolve_profile_source(profile)
    except FileNotFoundError:
        return lab


def _plan_has_registration(lab: Path | None) -> bool:
    """Whether the lab's plan carries a `registration:` block (read raw: no secrets needed)."""
    import yaml as _yaml

    if lab is None or not (lab / "rodeo-plan.yaml").exists():
        return False
    try:
        plan = _yaml.safe_load((lab / "rodeo-plan.yaml").read_text()) or {}
    except (OSError, _yaml.YAMLError):
        return False
    return isinstance(plan, dict) and plan.get("registration") is not None


def _register_host(lab: Path, host: dict, assume_yes: bool) -> None:
    """Register (suseconnect or transactional-update), install the KVM stack, then the extras."""
    from .. import registration

    try:
        cfg = load_config("rodeo-plan.yaml", config_dir=str(lab), secrets="all")
        console.print("\n[bold]Registering this host[/bold]…")
        result = registration.host_step(cfg, lab, registration.sudo_run)
    except ValueError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)
    if result == "registered":
        console.print("[green]✓[/green]  Host registered (rodeo registration deregister undoes it).")
    else:
        console.print("[green]✓[/green]  Host already registered: left as it is.")

    if not _ensure_host_ready(host, assume_yes):
        raise SystemExit(1)

    try:
        extras = registration.extras_step(cfg, registration.sudo_run)
        if extras:
            console.print("[green]✓[/green]  Installed the registration block's patterns and packages.")
        block = registration.parse(cfg)
        if (extras or (block is not None and block.products)) and registration.transactional():
            console.print("[yellow]⚠  Transactional host: the new products and packages are in a "
                          "new snapshot and active after a reboot.[/yellow]")
    except ValueError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)


def _ensure_host_ready(host: dict, assume_yes: bool) -> bool:
    """Install missing core deps (with consent). Return True if the host can proceed."""
    missing = missing_core_tools(host)
    needs_install = bool(missing) or not host["has_kvm"]
    if not needs_install:
        return True

    what = ", ".join(missing) if missing else "KVM packages"
    console.print(f"\n[yellow]Missing host dependencies:[/yellow] {what}")
    if not assume_yes and not Confirm.ask("Install them now? (needs sudo)", default=True):
        console.print("Skipped. Install with: [bold]sudo rodeo install-deps[/bold], then re-run.")
        return False

    cmd = sudo_prefix() + [find_rodeo_bin(), "install-deps"]
    console.print(f"[dim]$ {' '.join(cmd)}[/dim]")
    try:
        subprocess.run(cmd, check=True)
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        console.print(f"[red]✗  install-deps failed: {escape(str(exc))}[/red]")
        console.print("Fix the host, then run [bold]sudo rodeo install-deps[/bold] manually.")
        return False
    return True


def _ensure_aws_cli(cfg: dict, assume_yes: bool) -> None:
    """A lab whose VMs lab-in-a-box creates in AWS needs the aws CLI: offer to install it."""
    from ..awscli import ensure_on_path, labinabox_aws

    if labinabox_aws(cfg) is None or ensure_on_path() is not None:
        return
    console.print("\n[yellow]This lab creates its VMs in AWS and needs the aws CLI.[/yellow]")
    if not assume_yes and not Confirm.ask("Install the AWS CLI v2 now (from AWS, signature-checked)?",
                                          default=True):
        console.print("Skipped. Install with: [bold]sudo rodeo install-deps --aws[/bold], then re-run.")
        raise SystemExit(1)
    from .install_deps import _detect_distro, install_aws_cli

    install_aws_cli(_detect_distro())


def _detect_target() -> str:
    """Best-effort: are we running on Instruqt?"""
    import os
    if os.environ.get("INSTRUQT_PARTICIPANT_ID") or Path("/etc/instruqt").exists():
        return "instruqt"
    return "baremetal"


def _choose_profile(host: dict, assume_yes: bool) -> str:
    """Pick a profile sized to the host. Recommend, but let the user decide."""
    rec, fits = recommend_profile(host)
    avail = host.get("ram_avail_gib") or host.get("ram_total_gib") or 0

    if assume_yes:
        if not fits:
            console.print(f"[yellow]⚠  No profile fits {avail} GiB RAM; using '{rec}' anyway "
                          f"(it wants more). The deploy may fail.[/yellow]")
        return rec

    console.print("\n[bold]Pick a lab[/bold] (sized for your machine):")
    for tier in PROFILE_SIZING:
        marker = "→" if tier["name"] == rec else " "
        ok = "[green]fits[/green]" if avail >= tier["ram_gib"] else f"[yellow]needs {tier['ram_gib']} GiB[/yellow]"
        console.print(f"  {marker} [bold]{tier['name']}[/bold]  {tier['label']}  ({ok})")

    choice = Prompt.ask("Which lab?", choices=[t["name"] for t in PROFILE_SIZING], default=rec)
    tier = next(t for t in PROFILE_SIZING if t["name"] == choice)
    if avail and avail < tier["ram_gib"]:
        if not Confirm.ask(
            f"[yellow]'{choice}' wants ~{tier['ram_gib']} GiB, you have {avail}. Continue?[/yellow]",
            default=False,
        ):
            raise SystemExit(0)
    return choice


def _deploy_host_facts(host_info: dict) -> dict:
    """Host facts for apply_host_context on the machine that runs the phases.

    ``on_ec2`` matters for fleet hosts: they deploy with ``lab.target:
    baremetal``, so without it the instance-store NVMe never becomes the
    libvirt pool and preflight fails ("need ~220 GB, have 7 GB free") on the
    10 GB root EBS of an m8id host.
    """
    return {
        "cpus": host_info.get("cpus") or 0,
        "disk_free_gib": host_info.get("disk_free_gib"),
        "image_dir": host_info.get("image_dir"),
        "on_ec2": on_ec2(),
    }


def _deploy(lab: Path, assume_yes: bool, reconcile: bool = True) -> None:
    """Load the lab, preflight, and run the pipeline (called as root)."""
    try:
        cfg = load_config("rodeo-plan.yaml", config_dir=str(lab), secrets="all")
        validate_config(cfg)
    except ValueError as exc:
        console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(1)

    host_lock.check_deploy(cfg)  # before anything below touches the host

    from ..host_context import apply_host_context, persist_host_context_notes
    from ..preflight import detect_host as _detect_host

    host_info = _detect_host()
    cfg, hc_notes = apply_host_context(cfg, host_facts=_deploy_host_facts(host_info))
    persist_host_context_notes(cfg, hc_notes)

    root = find_ansible_root(cfg)
    if root is None or not (root / "ansible" / "playbook.yml").exists():
        console.print("[red]✗  Cannot find the bundled Ansible content. Reinstall rodeo-cli.[/red]")
        raise SystemExit(1)

    _ensure_aws_cli(cfg, assume_yes)
    if not run_preflight(cfg, root):
        if assume_yes:
            console.print("[red]✗  Preflight failed. Fix the host and re-run.[/red]")
            raise SystemExit(1)
        if not Confirm.ask("Preflight reported problems. Deploy anyway?", default=False):
            raise SystemExit(1)

    with host_lock.hold_for_deploy(cfg):
        code = execute_deploy(cfg, root, reconcile=reconcile)
        if code == 0:
            _apply_content(cfg, lab)
            _install_player(cfg, lab)
    raise SystemExit(code)


def _install_player(cfg: dict, lab: Path) -> None:
    """Install the lab player for a lab that carries its own chapters (``story/``).

    The deploy's last step, as it already is in the Rodeo Builder and on a host deployed
    over SSH: the chapters are on this host, so the player that serves them belongs here
    too. A lab with no chapters of its own, and a plan with ``player: false``, get none
    (:func:`rodeo.player.deploy.command`). Only warns: the lab is up either way and the
    install is one idempotent command to re-run.
    """
    from ..player import deploy as player_deploy

    try:
        command = player_deploy.command(cfg, str(lab), lab, rodeo=find_rodeo_bin())
    except ConfigError as exc:
        console.print(f"[yellow]⚠  Lab player not installed: {escape(str(exc))}[/yellow]")
        return
    if not command:
        return
    console.print("\n[bold]Lab player[/bold] [dim](this lab's own chapters, for the student)[/dim]")
    code = subprocess.call(shlex.split(command))
    if code != 0:
        console.print(f"[yellow]⚠  Lab player not installed (exit {code}). "
                      f"Retry with:  {escape(command)}[/yellow]")
        return
    if cfg.get("deployment_target") == "instruqt":
        console.print(_instruqt_player_note(cfg))


def _instruqt_player_note(cfg: dict) -> str:
    """What an Instruqt host still needs before the player's names answer.

    A student there reaches nothing but the ports the track config declares as services, so
    each of the player's names is one service on host port 443, with Instruqt's own proxy
    terminating TLS for it. Without ``player.domain`` the names are this host's own address,
    which no attendee can open.
    """
    from ..player import deploy as player_deploy

    if player_deploy.block(cfg):
        return ("[dim]Instruqt: declare one service per name above on host port 443 in the "
                "track config; its proxy serves them under your sandbox.[/dim]")
    return ("[yellow]⚠  Instruqt: those names are this host's own address, reachable from "
            "inside the sandbox only. For an attendee, set player.domain in the plan to the "
            "sandbox zone and declare one track service per name on host port 443.[/yellow]")


def _apply_content(cfg: dict, lab: Path) -> None:
    """Fetch and render the plan's content: (instructions) on the deployed lab, install its checks
    and run its setup scripts (not on Instruqt for profiles that guard their custom scripts, not
    those named like one of the lab's own custom scripts); only warns."""
    from .. import content
    from .content_cmd import report_apply

    try:
        if content.content_spec(cfg) is None:
            return
        result = content.apply(cfg, lab)
    except (ConfigError, RuntimeError, OSError) as exc:
        console.print(f"[yellow]⚠  Instructions (content:) not applied: {exc}. Retry with: rodeo content apply[/yellow]")
        return
    console.print(f"[green]✓  Instructions rendered in {lab / content.GUIDE}[/green] ({len(result['files'])} files)")
    failed = report_apply(cfg, lab, {**result, "files": []}, setup=not content.setup_guarded(cfg),
                          skip=content.profile_script_names(cfg))
    if failed:
        console.print(f"[yellow]⚠  {failed} content setup script(s) failed. Retry with: rodeo content apply[/yellow]")
