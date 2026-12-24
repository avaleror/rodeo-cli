"""Single-host AWS acquire + remote ``rodeo up`` (deployment_target: aws)."""
from __future__ import annotations

import base64
import io
import re
import shlex
import tarfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

import yaml

from .. import host_lock
from ..config import ConfigError
from ..deployment import hostjob, lifecycle, stores
from ..fleet.inventory import FleetHost, FleetInventory
from ..fleet.ssh_exec import run_remote
from ..install_source import (
    DEFAULT_INSTALL_URL,
    bootstrap_fragment,
    default_install_url,
    resolve_install_source,
)
from ..paths import host_lab_record_path, rodeo_secrets_path, rodeo_state_dir
from ..player import deploy as player_deploy
from ..ssh_key import resolve_ssh_identity
from . import deadman
from .base import SINGLE_HOST_ID, ProvisionedHost, ProvisionSpec
from .registry import get_provider

# install_url / ref resolution is shared with fleet deploy — see install_source.
_DEFAULT_INSTALL = DEFAULT_INSTALL_URL
# Where a lab lands on a host, unless the plan's lab_dir says otherwise. The lab player
# reads the lab there too (rodeo.player.deploy.command).
DEFAULT_LAB_DIR = "/root/rodeo-lab"
# The lab's own files: the two the host needs to treat the lab as existing (up_cmd's
# lab_ready) rather than seed a fresh one from the bundled example, and the authored
# player.yaml a seeded lab keeps, when it has one, so the player installed on the host
# shows what the lab says (rodeo.player.profile.load_lab). Missing ones are skipped.
_PLAN_FILES = ("rodeo-plan.yaml", "definition.yaml", "player.yaml")
# The rest of the rodeo: its chapters and their scripts, the two directories a rodeo may
# carry (rodeo.profile_install). The host needs them to serve the lab player.
_PLAN_DIRS = ("story", "checks")
# Chapters are text. A story directory past this is a mistake (an image, a tarball) that
# would otherwise travel as base64 on the SSH channel.
_MAX_DIR_BYTES = 8 * 1024 * 1024
# The laptop's values (global ~/.rodeo/secrets.yaml + the lab's own
# .rodeo-secrets.yaml) for the secrets the plan references travel in the
# same tar under this name and become the
# host's ~/.rodeo/secrets.yaml, so the host deploys with the passwords the
# operator already has locally instead of generating its own.
_SHIPPED_SECRETS = ".rodeo-shipped-secrets.yaml"
# A plan with a `registration:` block on a host with no repositories yet (a BYOS image):
# the laptop ships what `suseconnect -r` needs (regcode, server, email, one per line) in
# the same tar under this name, and the script registers the host before install.sh
# runs zypper. Deleted on the host right after use, on success and on failure.
_PREREGISTER = ".rodeo-preregister"
# The AWS and GCP hosts rodeo creates are x86_64 today (the instance types and the BYOS
# image filter). preregister_payload runs on the laptop, often an Apple silicon Mac, so
# it must pick the regcode for this, not for platform.machine(). A `deployment_target:
# remote` host is the operator's own (a Raspberry Pi 5 is aarch64): run_remote_up asks
# it with `uname -m` instead (host_arch).
CLOUD_HOST_ARCH = "x86_64"
# A regcode written as ??cmd:/??env:/??file: resolves on the laptop (the keychain, the
# password manager, the variable are there, not on the host). The shipped plan gets a
# plain ??key in its place and the shipped secrets the value, so the host's own
# `rodeo up` neither runs the command nor reads the variable. One key per entry.
_REGCODE_KEY = "rodeo_shipped_regcode"


def on_ec2(*, timeout: float = 0.4) -> bool:
    """True when running on an EC2 instance (IMDSv2, IMDSv1, or DMI fallback)."""
    if _on_ec2_imds(timeout=timeout):
        return True
    return _on_ec2_dmi()


def _on_ec2_imds(*, timeout: float) -> bool:
    """Probe instance metadata; prefer IMDSv2 token, fall back to IMDSv1."""
    try:
        token_req = urllib.request.Request(
            "http://169.254.169.254/latest/api/token",
            method="PUT",
            headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"},
        )
        with urllib.request.urlopen(token_req, timeout=timeout) as token_resp:
            token = token_resp.read().decode("utf-8", errors="replace").strip()
        if token:
            meta_req = urllib.request.Request(
                "http://169.254.169.254/latest/meta-data/",
                headers={"X-aws-ec2-metadata-token": token},
            )
            with urllib.request.urlopen(meta_req, timeout=timeout) as resp:
                return int(getattr(resp, "status", 200) or 200) < 400
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        pass
    try:
        req = urllib.request.Request("http://169.254.169.254/latest/meta-data/")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(getattr(resp, "status", 200) or 200) < 400
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def _on_ec2_dmi() -> bool:
    """Best-effort EC2 detection via DMI / sysfs when IMDS is unreachable."""
    for path in (
        Path("/sys/devices/virtual/dmi/id/product_uuid"),
        Path("/sys/hypervisor/uuid"),
    ):
        try:
            val = path.read_text().strip().lower()
        except OSError:
            continue
        if val.startswith("ec2"):
            return True
    for path in (
        Path("/sys/devices/virtual/dmi/id/bios_vendor"),
        Path("/sys/devices/virtual/dmi/id/sys_vendor"),
    ):
        try:
            val = path.read_text().strip().lower()
        except OSError:
            continue
        if "amazon" in val:
            return True
    return False


def on_gce(*, timeout: float = 0.4) -> bool:
    """True when running on a Compute Engine VM (DMI first, metadata server fallback)."""
    try:
        if "Google Compute Engine" in Path("/sys/class/dmi/id/product_name").read_text():
            return True
    except OSError:
        pass
    try:
        req = urllib.request.Request(
            "http://metadata.google.internal/computeMetadata/v1/instance/id",
            headers={"Metadata-Flavor": "Google"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.headers.get("Metadata-Flavor") == "Google"
    except (urllib.error.URLError, OSError, ValueError):
        return False


# deployment_target values that acquire a cloud VM and run the lab on it.
CLOUD_TARGETS = ("aws", "gcp")


def on_cloud_host(target: str) -> bool:
    """True when this process runs on the VM that *target* provisions (no recursion)."""
    target = (target or "").strip().lower()
    if target == "aws":
        return on_ec2()
    if target == "gcp":
        return on_gce()
    return False


def _cloud_target(cfg: dict[str, Any]) -> str:
    """The plan's cloud target (aws or gcp): the --target the host runs and its log's name."""
    target = str(cfg.get("deployment_target") or "").strip().lower()
    return target if target in CLOUD_TARGETS else "aws"


def default_ssh_user(provider_type: str) -> str:
    """The login the provider's default image gives rodeo."""
    return "rodeo" if (provider_type or "").lower() == "gcp" else "ec2-user"


def aws_host_state_path(plan_name: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in plan_name)
    return rodeo_state_dir() / f"{safe}-aws-host.yaml"


def save_aws_host_state(plan_name: str, host: ProvisionedHost) -> Path:
    path = aws_host_state_path(plan_name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(
            {
                "plan": plan_name,
                "host_id": host.id,
                "ssh": host.ssh,
                "public_ip": host.public_ip,
                "provider_id": host.provider_id,
                "labels": dict(host.labels),
            },
            default_flow_style=False,
            sort_keys=False,
        )
    )
    return path


def load_aws_host_state(plan_name: str) -> dict[str, Any] | None:
    path = aws_host_state_path(plan_name)
    if not path.is_file():
        return None
    raw = yaml.safe_load(path.read_text()) or {}
    return raw if isinstance(raw, dict) else None


def clear_aws_host_state(plan_name: str) -> None:
    path = aws_host_state_path(plan_name)
    if path.is_file():
        path.unlink()


def _provider_cfg(cfg: dict[str, Any]) -> dict[str, Any]:
    provider = cfg.get("provider")
    if not isinstance(provider, dict):
        # deployment_target: remote has no provider: (nothing is provisioned);
        # the paths it shares with aws only read optional keys from it.
        if str(cfg.get("deployment_target") or "").strip().lower() == "remote":
            provider = {}
        else:
            raise ConfigError("deployment_target: aws requires provider:")
    out = dict(provider)
    target = str(cfg.get("deployment_target") or "").strip().lower()
    default_type = target if target in CLOUD_TARGETS else "aws"
    out["type"] = str(out.get("type") or default_type).strip().lower()
    # Only the fleet inventory loader may lift the dead-man switch.
    out.pop(deadman.ALLOW_OFF_KEY, None)
    # The provider learns only that the plan registers its host (BYOS image, #417).
    from ..registration import PROVIDER_FLAG

    out.pop(PROVIDER_FLAG, None)
    if cfg.get("registration") is not None:
        out[PROVIDER_FLAG] = True
    return out


def provision_primary(
    cfg: dict[str, Any],
    *,
    get_provider_fn: Callable[[str], Any] | None = None,
) -> ProvisionedHost:
    """Create or reuse the single EC2 host for this plan."""
    provider_cfg = _provider_cfg(cfg)
    plan_name = str(cfg.get("name") or "rodeo")
    identity = resolve_ssh_identity(workshop=plan_name)
    provider_cfg = dict(provider_cfg)
    provider_cfg["identity_file"] = identity
    ssh_user = str(provider_cfg.get("ssh_user") or default_ssh_user(provider_cfg["type"]))
    dep = lifecycle.Deployment(
        name=plan_name, host_ids=[SINGLE_HOST_ID], ssh_user=ssh_user, identity_file=identity,
        provider_cfg=provider_cfg, store=stores.SingleHostStore(plan_name),
        extra_labels={"scope": "single-host"},
    )
    return lifecycle.acquire(dep, get_provider_fn=get_provider_fn or get_provider)[0]


def _fleet_inventory_for(
    cfg: dict[str, Any],
    host: ProvisionedHost,
    *,
    ssh_user: str | None = None,
    identity_file: str | None = None,
    lab_dir: str | None = None,
) -> tuple[FleetInventory, FleetHost]:
    """The one-host fleet inventory a remote ``rodeo up`` runs over.

    *ssh_user*, *identity_file* and *lab_dir* override the ``provider:`` block for a host
    that is not provisioned by a provider (``deployment_target: remote``)."""
    provider_cfg = _provider_cfg(cfg)
    plan_name = str(cfg.get("name") or "rodeo")
    identity = identity_file or resolve_ssh_identity(workshop=plan_name)
    ssh_user = str(ssh_user or provider_cfg.get("ssh_user") or default_ssh_user(provider_cfg["type"]))
    inv = FleetInventory(
        name=plan_name,
        lab_dir=str(lab_dir or provider_cfg.get("lab_dir") or DEFAULT_LAB_DIR),
        defaults={
            "ssh_user": ssh_user,
            "identity_file": identity,
        },
        hosts=[],
        install_url=str(provider_cfg.get("install_url") or default_install_url()),
    )
    fh = FleetHost(
        id=host.id,
        ssh=host.ssh,
        public_ip=host.public_ip,
        labels=dict(host.labels),
    )
    return inv, fh


_log_base = hostjob.log_base


def remote_up_script(
    *,
    lab_dir: str,
    profile: str | None,
    install_url: str = _DEFAULT_INSTALL,
    ref: str | None = None,
    ship_plan: bool = False,
    detach: bool = False,
    target: str = "aws",
    log_name: str | None = None,
    player: str = "",
    preregister: bool = False,
    owner: str = "",
) -> str:
    """Bootstrap + remote ``rodeo up --target aws`` (phases still run as baremetal).

    ``--target aws``, not ``--target baremetal``. The remote detects it is on
    EC2 via IMDS, so up_cmd takes the local-deploy path (no recursion) while
    keeping ``deployment_target: aws`` in the plan — which is what makes
    apply_host_context raise disk_gb to the aws floor and set
    ``storage.backend: nvme`` so the kvm_host phase mounts the instance store.
    Phase behaviour is still baremetal, via up_cmd's local_target.

    Passing baremetal here discarded all of that: the remote seeded a plain
    baremetal lab with disk_gb 250 on the 10 GB root EBS, and preflight failed
    with "need ~520 GB, have 7 GB free" while a 3.4 TB NVMe sat unmounted.

    *ref* pins the rodeo-cli the host runs. It also forces the bootstrap to
    run even when ``rodeo`` is already installed, which is the only way local
    commits reach a host that was provisioned before them.

    *target* is the ``--target`` the remote runs (and names its log unless *log_name* says
    otherwise). ``deployment_target: remote`` sends ``baremetal``: the host is a plain KVM host,
    and sending ``remote`` would have it ship the lab on to itself.

    *ship_plan*: stdin carries the local lab's plan files (base64 tar, see
    pack_plan_files), unpacked into the lab dir first, before the bootstrap
    can read stdin. The host then finds an existing lab and deploys the
    operator's plan, not the bundled example (where edition, versions and
    resources edited locally were silently lost).

    If the tar carries the laptop's secrets they replace the host's
    ~/.rodeo/secrets.yaml (resolved like paths.invoking_home: SUDO_USER's home
    when set). Live-caught 2026-11-11: the host generated its own password, so
    the one in the operator's ~/.rodeo/secrets.yaml did not log in to Rancher.

    *detach*: start ``rodeo up`` and return instead of following its log. The
    detached job records itself (see _detached_job) and the script prints one
    ``started`` line with its pid. A deploy that is already running
    prints an ``running`` line before exit 75.

    *player*: a command to run on the host after ``rodeo up`` succeeds, the lab player's
    install (see rodeo.player.setup.setup_command). Both run as one job, so the host keeps
    one log and the deploy one exit code; without it the job is ``rodeo up`` alone, byte for
    byte as before.

    *preregister*: the shipped tar carries the plan's registration (see
    preregister_fragment): the host is registered before the bootstrap installs rodeo with
    zypper. Requires *ship_plan*. Without it the script is byte for byte as before.

    *owner*: who deploys, for the record a bare-metal host keeps (rodeo.host_lock). Cloud
    hosts keep none and get no owner.
    """
    if preregister and not ship_plan:
        raise ConfigError("registration: the host is registered from the shipped plan, "
                          "and this deploy ships none")
    lab = shlex.quote(lab_dir)
    remote_target = shlex.quote(target)
    base = _log_base(log_name or target)
    unpack = ""
    if ship_plan:
        shipped = shlex.quote(f"{lab_dir}/{_SHIPPED_SECRETS}")
        unpack = (
            f"mkdir -p {lab}; (umask 077; base64 -d | tar -C {lab} --no-same-owner -xf -); "
            f"if [ -f {shipped} ]; then "
            'rh="$HOME"; if [ -n "${SUDO_USER:-}" ]; then '
            'rh="$(getent passwd "$SUDO_USER" | cut -d: -f6)"; rh="${rh:-$HOME}"; fi; '
            'mkdir -p "$rh/.rodeo"; '
            f'install -m 600 {shipped} "$rh/.rodeo/secrets.yaml"; rm -f {shipped}; fi; '
        )
    profile_bits = ""
    if profile:
        profile_bits = f"--profile {shlex.quote(profile)} "
    up = f"rodeo up --yes --no-tmux {profile_bits}--dir {lab} --target {remote_target}"
    if owner:
        up += f" --owner={shlex.quote(owner)}"
    if player:
        # One command for the job's redirections to apply to: the log and the exit code
        # must cover both steps, not only the last.
        up = "sh -c " + shlex.quote(f"{up} && {player}")
    # Fragments built in hostjob from the flattened log stem and fixed text.
    prelude_q = hostjob.pidfile_prelude(base, detach=detach)
    job_q = hostjob.detached_job(up, base) if detach else hostjob.followed_job(up)
    # Built from shlex.quote'd paths and fixed text (see preregister_fragment).
    prereg_q = preregister_fragment(lab_dir) if preregister else ""
    return (
        "set -euo pipefail; "
        f"{unpack}"
        f"{prereg_q}"
        f"{bootstrap_fragment(install_url=install_url, ref=ref)}; "
        f"mkdir -p {lab}; "
        f"{prelude_q}"
        # The laptop only ships a lab it trusts (load_config secrets="all"), so
        # the host trusts that same copy; an older rodeo without --yes ignores it.
        f"rodeo trust --yes --config-dir {lab} </dev/null >/dev/null 2>&1 || true; "
        # A previous detached run's exit code must not describe this run.
        'rm -f "$exitf"; '
        f"{job_q}"
    )


def preregister_fragment(lab_dir: str) -> str:
    """Shell that registers the host from the shipped _PREREGISTER file, then deletes it.

    Runs only when the file is there. Already registered (``suseconnect --status``):
    nothing to do. Otherwise ``suseconnect -r -`` with the regcode piped from the file's
    first line (never argv, a variable or the script text), ``--url``/``-e`` as
    registration.register_commands builds them; on success the lab gets the same mark
    registration.host_step writes. The file is removed on every path; a failure stops
    the script. Products, patterns and packages stay in the host's ``rodeo up``.
    """
    from ..registration import MARK

    pre = shlex.quote(f"{lab_dir}/{_PREREGISTER}")
    mark = shlex.quote(f"{lab_dir}/{MARK}")
    body = (
        'st="$(suseconnect --status 2>/dev/null || true)"; '
        "if printf '%s' \"$st\" | grep -E '\"status\" *: *\"Registered\"' >/dev/null; then "
        "echo 'rodeo: host already registered'; else "
        "a=(-r -); "
        f'srv="$(sed -n 2p {pre})"; em="$(sed -n 3p {pre})"; '
        'if [ -n "$srv" ] && [ "$srv" != scc ]; then a+=(--url "$srv"); fi; '
        'if [ -n "$em" ]; then a+=(-e "$em"); fi; '
        f'head -n 1 {pre} | suseconnect "${{a[@]}}"; '
        'now="$(date -u +%Y-%m-%dT%H:%M:%S+00:00)"; '
        "umask 077; "
        'printf \'{\\n  "server": "%s",\\n  "registered_by": "rodeo",\\n  '
        '"registered_at": "%s"\\n}\\n\' "${srv:-scc}" "$now" '
        f"> {mark}; "
        "echo 'rodeo: host registered'; fi"
    )
    return (
        # Not `( ... ) || rc=$?`: bash ignores set -e inside a list like that.
        f"if [ -f {pre} ]; then set +e; ( set -euo pipefail; {body} ); rc=$?; set -e; "
        f"rm -f {pre}; if [ \"$rc\" -ne 0 ]; then "
        "echo 'rodeo: registration failed before installing rodeo' >&2; exit \"$rc\"; fi; fi; "
    )


def preregister_payload(cfg: dict[str, Any], arch: str = CLOUD_HOST_ARCH) -> bytes | None:
    """The _PREREGISTER file's content for *cfg* (loaded with secrets), or None without a block.

    *arch* is the target host's architecture (not the laptop's): it picks the code when
    ``regcode`` is a mapping by architecture."""
    from ..registration import parse

    reg = parse(cfg, arch=arch)
    if reg is None:
        return None
    return f"{reg.regcode}\n{reg.server}\n{reg.email}\n".encode()


_followed_job = hostjob.followed_job
_detached_job = hostjob.detached_job


def local_secrets(lab: Path) -> dict[str, Any]:
    """The secrets a local deploy of *lab* would use: global, then the lab's own."""
    from ..config import LAB_SECRETS_FILE, checked_lab_secrets
    from ..labfs import read_lab_file

    merged: dict[str, Any] = {}
    texts = []
    if rodeo_secrets_path().is_file():
        texts.append((rodeo_secrets_path(), rodeo_secrets_path().read_text()))
    # The lab's file is checked here too (no symlink, no hard link), not only by
    # an earlier load_config, and read without following links.
    if checked_lab_secrets(lab) is not None:
        texts.append((lab / LAB_SECRETS_FILE, read_lab_file(lab, LAB_SECRETS_FILE) or ""))
    for path, text in texts:
        try:
            merged.update(yaml.safe_load(text) or {})
        except yaml.YAMLError as exc:
            raise ConfigError(f"{path}: invalid YAML: {exc}")
    return merged


def referenced_secret_keys(lab: Path) -> set[str]:
    """The plain ``??key`` placeholders *lab*'s plan uses, as the host will load it.

    Same walker as secretgen.ensure_plan_secrets (plan_secret_keys, with the
    selected lab-in-a-box variant applied), run over the plan as load_config
    renders it, so Jinja in the plan does not hide a placeholder.
    """
    from ..config import load_config
    from ..labinabox import apply_variant
    from ..secretgen import plan_secret_keys

    plan = lab / "rodeo-plan.yaml"
    if not plan.is_file():
        return set()
    cfg = load_config(plan, config_dir=lab, secrets="off")
    return plan_secret_keys(apply_variant(cfg))


def shipped_secrets(lab: Path) -> dict[str, Any]:
    """The laptop's values for only the secrets *lab*'s plan references.

    The host never sees unrelated keys from ~/.rodeo/secrets.yaml (an SCC
    regcode, another lab's passwords, cloud keys).
    """
    keys = referenced_secret_keys(lab)
    return {k: v for k, v in local_secrets(lab).items() if k in keys}


def regcode_sources(lab: Path, regcode: object) -> tuple[dict[str, str], dict[str, str]]:
    """(plan text replacements, shipped secrets) for the regcode's ??cmd:/??env:/??file: entries.

    *regcode* is the laptop's resolved ``registration.regcode`` (a string or a mapping
    by architecture). The raw entries come from *lab*'s plan as the host will load it.
    Each source entry becomes ``??rodeo_shipped_regcode[_<arch>]`` in the shipped plan,
    with the laptop's value under that key. Plain ``??key`` entries already travel as
    shipped secrets and are left alone. Values never appear in error text.
    """
    from ..config import is_secret_source, load_config

    plan = lab / "rodeo-plan.yaml"
    if regcode is None or not plan.is_file():
        return {}, {}
    block = load_config(plan, config_dir=lab, secrets="off").get("registration")
    raw = block.get("regcode") if isinstance(block, dict) else None
    if isinstance(raw, dict) and isinstance(regcode, dict):
        pairs = [(str(k), v, regcode.get(k)) for k, v in raw.items()]
    else:
        pairs = [("", raw, regcode)]
    text = plan.read_text()
    replace: dict[str, str] = {}
    secrets: dict[str, str] = {}
    for arch, src, value in pairs:
        if not is_secret_source(src):
            continue
        where = f"registration.regcode{'.' + arch if arch else ''}"
        if not isinstance(value, str) or not value or value.startswith("??"):
            raise ConfigError(f"{where}: the source returned nothing on this machine, "
                              "check the variable, file or command")
        if replace_sources(text, {src: ""}) == text:
            raise ConfigError(f"{where}: write the ??cmd:/??env:/??file: source literally "
                              "in rodeo-plan.yaml (not built by a template), so the "
                              "shipped plan can carry the resolved code instead")
        key = _REGCODE_KEY + ("_" + "".join(c if c.isalnum() else "_" for c in arch) if arch else "")
        replace[src] = f"??{key}"
        secrets[key] = value
    return replace, secrets


def replace_sources(text: str, replace: dict[str, str]) -> str:
    """*text* with each whole source scalar in *replace* swapped for its placeholder.

    One pass, longest source first, and a source only matches where its scalar ends
    (quote, space, comma, brace or end of line), so ``??env:SCC`` never eats the start
    of ``??env:SCC_ARM`` and a placeholder is never replaced again.
    """
    if not replace:
        return text
    alts = "|".join(re.escape(s) for s in sorted(replace, key=len, reverse=True))
    return re.sub(rf"(?:{alts})(?=[\"'\s,}}]|$)", lambda m: replace[m.group(0)], text, flags=re.M)


def plan_dir_files(lab: Path) -> list[Path]:
    """The lab's chapter and check files, in a stable order.

    Regular files only, never a symlink: a link in the lab would otherwise ship whatever it
    points at on this machine. ConfigError when they weigh more than _MAX_DIR_BYTES.
    """
    found = []
    total = 0
    for name in _PLAN_DIRS:
        for path in sorted((lab / name).rglob("*")):
            if path.is_symlink() or not path.is_file():
                continue
            total += path.stat().st_size
            found.append(path)
    if total > _MAX_DIR_BYTES:
        raise ConfigError(
            f"{lab}: {'/ and '.join(_PLAN_DIRS)}/ weigh {total / (1024 * 1024):.1f} MiB, more than "
            f"the {_MAX_DIR_BYTES // (1024 * 1024)} MiB a lab ships to a host: keep the "
            "chapters text and fetch anything large on the host"
        )
    return found


def pack_plan_files(lab: Path, *, with_secrets: bool = False, preregister: bytes | None = None,
                    regcode: object = None) -> str:
    """Base64 tar of the lab's plan files (root-owned, 0600) for the remote.

    The rodeo's own chapters and their scripts (``story/``, ``checks/``) travel with the
    plan, so the host can serve the lab player; see plan_dir_files.

    *with_secrets* adds the laptop's values for the secrets the plan
    references (see shipped_secrets) so laptop and host share one set of
    passwords for them.

    *preregister* adds the _PREREGISTER file (see preregister_payload).

    *regcode* (with *with_secrets*) is the laptop's resolved ``registration.regcode``:
    its ??cmd:/??env:/??file: entries are shipped resolved (see regcode_sources).
    """
    replace, regcode_secrets = regcode_sources(lab, regcode) if with_secrets else ({}, {})
    buf = io.BytesIO()

    def _add(name: str, data: bytes) -> None:
        info = tarfile.TarInfo(name)
        info.size, info.mode = len(data), 0o600
        tar.addfile(info, io.BytesIO(data))

    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name in _PLAN_FILES:
            path = lab / name
            if not path.is_file():
                continue
            if name == "rodeo-plan.yaml" and replace:
                _add(name, replace_sources(path.read_text(), replace).encode())
            else:
                _add(name, path.read_bytes())
        for path in plan_dir_files(lab):
            _add(path.relative_to(lab).as_posix(), path.read_bytes())
        if with_secrets:
            secrets = {**shipped_secrets(lab), **regcode_secrets}
            if secrets:
                _add(_SHIPPED_SECRETS, yaml.safe_dump(secrets, sort_keys=True).encode())
        if preregister is not None:
            _add(_PREREGISTER, preregister)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def host_arch(cfg: dict[str, Any], inv: FleetInventory, fh: FleetHost, target: str) -> str:
    """The architecture of the host the lab goes to, for picking its regcode.

    AWS and GCP hosts are CLOUD_HOST_ARCH. Another target is the operator's own host:
    asked with ``uname -m`` over SSH, but only when the regcode is a mapping by
    architecture (a plain string fits any host, so nothing extra runs).
    """
    if target in CLOUD_TARGETS:
        return CLOUD_HOST_ARCH
    block = cfg.get("registration")
    if not (isinstance(block, dict) and isinstance(block.get("regcode"), dict)):
        return CLOUD_HOST_ARCH
    result = run_remote(inv, fh, ["uname", "-m"], timeout=60, as_root=False)
    words = (result.stdout or "").split()  # the last word: a login banner may come first
    arch = words[-1] if words else ""
    if not result.ok or not arch:
        raise ConfigError(f"registration: could not read the architecture of {fh.id} "
                          f"(`uname -m` exit {result.rc}) to pick its regcode")
    return arch


# What host_probe_script prints before the host's record, or instead of it.
_RECORD_MARK = "RODEO_HOST_RECORD"
_FREE_MARK = "RODEO_HOST_FREE"
_ALIVE_MARK = "RODEO_HOST_ALIVE"
_ELSEWHERE_MARK = "RODEO_HOST_DEPLOYED_IN"


def host_probe_script(base: str, record: str, lab_dir: str) -> str:
    """Shell that reports, and changes nothing: the running deploy of *base*'s pid file
    (hostjob's guard, same marker), the live rodeo pids of the host record, its copies'
    directories other than *lab_dir* that still have a lab.json, then the record."""
    from ..engine.labinabox_phase import LAB_JSON_RELPATH

    rec_q = shlex.quote(record)
    return (
        "set -eu; "
        f'log="$HOME/.rodeo/logs/{base}-up.log"; pidf="$HOME/.rodeo/logs/{base}-up.pid"; '
        'alive() { kill -0 "$1" 2>/dev/null && grep -qa rodeo "/proc/$1/cmdline" 2>/dev/null; }; '
        'p=""; if [ -s "$pidf" ]; then read -r p _ <"$pidf" || true; fi; '
        'if [ -n "$p" ] && alive "$p"; then '
        f"printf '{hostjob.UP_RUNNING} pid=%s log=%s\\n' \"$p\" \"$log\"; fi; "
        f"if [ ! -e {rec_q} ] && [ ! -L {rec_q} ]; then echo {_FREE_MARK}; exit 0; fi; "
        f"text=$(cat {rec_q}); "
        "for p in $(printf '%s\\n' \"$text\" | sed -n 's/^ *pid: \\([0-9][0-9]*\\)$/\\1/p'); do "
        f'if alive "$p"; then echo "{_ALIVE_MARK} $p"; fi; done; '
        # shortcut: a directory YAML quotes or wraps is missed here; the host's own check sees it.
        "printf '%s\\n' \"$text\" | sed -n 's/^ *dir: //p' | while IFS= read -r d; do "
        f'if [ -e "$d/{LAB_JSON_RELPATH}" ] && ! [ "$d" -ef {shlex.quote(lab_dir)} ]; then '
        f'echo "{_ELSEWHERE_MARK} $d"; fi; done; '
        f"echo {_RECORD_MARK}; printf '%s\\n' \"$text\""
    )


def refuse_busy_host(
    cfg: dict[str, Any],
    inv: FleetInventory,
    fh: FleetHost,
    *,
    owner: str,
    base: str,
    lab_dir: str,
    detach: bool,
) -> None:
    """Refuse the deploy before anything is sent to an operator's own host.

    HostBusy (exit 75) when its record or a running deploy refuses *owner*; with *detach* a
    running deploy is AlreadyRunning, as from the deploy script itself. A record that cannot
    be read is a ConfigError. The host's own ``rodeo up`` checks again when it takes the host.
    """
    path = str(host_lab_record_path())
    result = run_remote(inv, fh, ["sudo", "-n", "bash", "-lc", host_probe_script(base, path, lab_dir)], timeout=60)
    out = result.stdout or ""
    if not result.ok:
        raise ConfigError(
            f"could not read the host record {path} on {fh.public_ip} (exit {result.rc}): "
            f"{(result.stderr or out).strip()[-500:]}\n"
            f"Check that {inv.defaults['ssh_user']} can log in there and has passwordless sudo."
        )
    lines = out.splitlines()
    running = next((ln for ln in lines if ln.startswith(f"{hostjob.UP_RUNNING} ")), None)
    info = hostjob.marker_fields(running, hostjob.UP_RUNNING) if running else None
    if info and detach:
        raise AlreadyRunning({"state": "already_running", **info, "host": fh.id})

    text = out
    if _FREE_MARK in lines:
        text = ""
    elif _RECORD_MARK in lines:  # a login banner may come first
        text = "\n".join(lines[lines.index(_RECORD_MARK) + 1:])
    lab = host_lock.lab_of(cfg)._replace(dir=lab_dir)
    try:
        # No record is kept there for a lab whose VMs run somewhere else.
        if (text.strip() or _RECORD_MARK in lines) and not host_lock.vms_not_local(cfg):
            record = host_lock.parse_record(text, f"{path} on {fh.public_ip}")
            pids = {ln.split(" ", 1)[1] for ln in lines if ln.startswith(f"{_ALIVE_MARK} ")}

            def alive(pid: int) -> bool:
                return str(pid) in pids

            host_lock.refuse_owner_or_rodeo(record, lab, owner, alive)
            if not info:
                host_lock.refuse_deploy(record, lab, owner, alive)
            where = record["copies"].get(lab.copy, {}).get("dir")
            if lab.kind == host_lock.LAB_IN_A_BOX and f"{_ELSEWHERE_MARK} {where}" in lines:
                host_lock.refuse_elsewhere(lab, where)
        if info:
            raise host_lock.HostBusy(
                f"rodeo up is already running on this host (pid {info.get('pid')}). "
                f"Follow it there with: sudo tail -f {info.get('log')}"
            )
    except host_lock.HostBusy as exc:
        raise host_lock.HostBusy(f"{fh.public_ip}: {exc.message}") from None


def _refusal_text(stdout: str | None, stderr: str | None) -> str:
    """What the host said when it refused a deploy, without the log around it."""
    lines = [ln.strip() for ln in f"{stdout or ''}\n{stderr or ''}".splitlines()
             if ln.strip() and not ln.startswith(hostjob.UP_EXIT)]
    said = [ln for ln in lines if ln.startswith(("Error: ", "rodeo up is already running"))]
    if said:
        return said[-1].removeprefix("Error: ")
    return "\n".join(lines)[-1500:] or "the host refused the deploy (exit 75)"


def run_remote_up(
    cfg: dict[str, Any],
    host: ProvisionedHost,
    *,
    profile: str | None = None,
    ref: str | None = None,
    timeout: float = 7200.0,
    plan_dir: Path | None = None,
    target: str = "aws",
    log_name: str | None = None,
    ssh_user: str | None = None,
    identity_file: str | None = None,
    lab_dir: str | None = None,
    detach: bool = False,
    player: str = "",
    arch: str | None = None,
    owner: str = "",
) -> dict[str, Any] | None:
    """SSH to the provisioned host and run ``rodeo up`` as baremetal.

    *arch* is the host's architecture, for a regcode given per architecture; None
    works it out (see host_arch).

    With *plan_dir* the host deploys that lab's plan (see remote_up_script). *target*,
    *log_name*, *ssh_user*, *identity_file* and *lab_dir* serve a host that no provider
    created (``deployment_target: remote``); their defaults are the aws path unchanged.
    *player* is the lab player's install for the host, which every target sends for a lab
    that carries chapters (:func:`rodeo.player.deploy.command`).
    With *detach* it returns once the host has started the deploy:
    ``{"state": "started", "pid", "start", "log", "host"}``, or
    ``{"state": "already_running", ...}`` (raised as AlreadyRunning, exit 75).

    *owner* is for a host the operator owns (``deployment_target: remote``): it is asked
    first whether it is free for them (see refuse_busy_host), and its refusal of the deploy
    is a HostBusy. Cloud targets send none and are not asked.
    """
    inv, fh = _fleet_inventory_for(
        cfg, host, ssh_user=ssh_user, identity_file=identity_file, lab_dir=lab_dir,
    )
    provider_cfg = _provider_cfg(cfg)
    lab_dir = str(lab_dir or provider_cfg.get("lab_dir") or DEFAULT_LAB_DIR)
    install_url, resolved_ref = resolve_install_source(provider_cfg, ref=ref)
    if owner:
        refuse_busy_host(cfg, inv, fh, owner=owner, base=_log_base(log_name or target),
                         lab_dir=lab_dir, detach=detach)
    prereg = preregister_payload(cfg, arch or host_arch(cfg, inv, fh, target))
    script = remote_up_script(
        lab_dir=lab_dir,
        profile=profile,
        install_url=install_url,
        ref=resolved_ref,
        ship_plan=plan_dir is not None,
        detach=detach,
        target=target,
        log_name=log_name,
        player=player,
        preregister=prereg is not None,
        owner=owner,
    )
    extra: dict[str, Any] = {}
    if plan_dir is not None:
        block = cfg.get("registration")
        extra["stdin"] = pack_plan_files(
            plan_dir, with_secrets=True, preregister=prereg,
            regcode=block.get("regcode") if isinstance(block, dict) else None,
        )
    result = run_remote(
        inv,
        fh,
        ["sudo", "-n", "bash", "-lc", script],
        timeout=timeout,
        **extra,
    )
    if detach:
        info = hostjob.reported_already_running(result.rc, result.stdout)
        if info is not None:
            raise AlreadyRunning({"state": "already_running", **info, "host": host.id})
        info = hostjob.reported_detached(result.ok, result.stdout)
        if info is not None:
            return {"state": "started", **info, "host": host.id}
    refused = str(host_lock.HostBusy.exit_code)
    if owner and refused in (str(result.rc), hostjob.followed_exit_code(result.stdout or "")):
        raise host_lock.HostBusy(
            f"{host.public_ip}: {_refusal_text(result.stdout, result.stderr)}")
    if not result.ok:
        # Prefer stdout: the remote streams rodeo's own log there, while stderr
        # often holds only ssh noise ("Permanently added … to known hosts"),
        # which would otherwise be reported as the failure.
        parts = [p.strip() for p in (result.stdout, result.stderr) if (p or "").strip()]
        msg = "\n".join(parts) if parts else f"exit {result.rc}"
        msg = msg[-1500:]
        if result.rc in (124, 255):
            # Timeout or a dropped connection: rodeo does not die with the
            # session, so the deploy may well still be running on the host.
            raise ConfigError(
                f"lost the session to {host.public_ip} (exit {result.rc}): {msg}\n"
                "If the deploy had started, it keeps running on the host. Follow it with "
                f"`sudo tail -f /root/.rodeo/logs/{_log_base(log_name or target)}-up.log` "
                "there; re-running "
                "rodeo up refuses to start a second deploy while it runs."
            )
        if owner and "No such option: --owner" in msg:
            raise ConfigError(
                f"the rodeo-cli on {host.public_ip} is too old to record who owns its lab. "
                "Update it there with `rodeo self-update`, or deploy with --ref."
            )
        who = "the AMI's login user" if target == "aws" else f"{inv.defaults['ssh_user']} on the host"
        raise ConfigError(
            f"remote rodeo up failed on {host.public_ip} "
            f"(exit {result.rc}): {msg}\n"
            f"If the output is empty or mentions sudo, check that {who} "
            "has passwordless sudo; otherwise the message above is "
            "the real failure."
        )
    out = result.stdout or ""
    code = hostjob.followed_exit_code(out)
    if code is not None and code != "0":
        raise ConfigError(
            f"remote rodeo up exited {code} on {host.public_ip} "
            f"(see ~/.rodeo/logs/{_log_base(log_name or target)}-up.log on the host)"
        )
    if detach:
        raise ConfigError(
            f"remote rodeo up on {host.public_ip} did not report a pid: "
            f"{(out or result.stderr or '').strip()[-500:]}"
        )
    return None


class AlreadyRunning(ConfigError):
    """A detached ``rodeo up`` found a deploy already running on the host (exit 75)."""

    def __init__(self, info: dict[str, Any]):
        super().__init__(f"rodeo up is already running on the host (pid {info.get('pid')})")
        self.info = info


_marker_fields = hostjob.marker_fields


#: Most log lines ``remote_up_status`` returns.
MAX_STATUS_LINES = 500

_status_script = hostjob.status_script


def remote_up_status(
    cfg: dict[str, Any],
    *,
    lines: int = 40,
    timeout: float = 60.0,
    host: ProvisionedHost | None = None,
    log_name: str | None = None,
    ssh_user: str | None = None,
    identity_file: str | None = None,
) -> dict[str, Any]:
    """State of the last remote ``rodeo up`` on this plan's host, plus its log tail.

    ``state`` is ``running``, ``exited`` (with ``exit``), ``gone`` (a pid file
    whose process is dead or reused: killed, or the host rebooted) or ``none``.

    Without *host* the AWS host this plan provisioned is read from local state. A caller
    that already knows the host passes it with *log_name*, *ssh_user* and *identity_file*
    (``deployment_target: remote``, whose host no provider created).
    """
    if host is None:
        plan_name = str(cfg.get("name") or "rodeo")
        saved = load_aws_host_state(plan_name)
        if not saved or not saved.get("public_ip"):
            raise ConfigError(
                f"no cloud host recorded for plan '{plan_name}' on this machine "
                f"(rodeo up --target {_cloud_target(cfg)} records it)"
            )
        host = ProvisionedHost(
            id=str(saved.get("host_id") or SINGLE_HOST_ID),
            ssh=str(saved.get("ssh") or saved["public_ip"]),
            public_ip=str(saved["public_ip"]),
            labels=dict(saved.get("labels") or {}),
            provider_id=saved.get("provider_id"),
        )
    n = max(1, min(int(lines), MAX_STATUS_LINES))
    inv, fh = _fleet_inventory_for(
        cfg, host, ssh_user=ssh_user, identity_file=identity_file,
    )
    result = run_remote(
        inv, fh, ["bash", "-c", _status_script(log_name or _cloud_target(cfg)), "status", str(n)],
        timeout=timeout,
    )
    out = result.stdout or ""
    parsed = hostjob.parse_status(out) if result.ok else None
    if parsed is None:
        raise ConfigError(
            f"could not read the deploy state on {host.public_ip} (exit {result.rc}): "
            f"{(result.stderr or out).strip()[-500:]}"
        )
    info, tail = parsed
    return {**info, "host": host.id, "ip": host.public_ip, "lines": tail}


def destroy_primary(
    cfg: dict[str, Any],
    *,
    get_provider_fn: Callable[[str], Any] | None = None,
) -> list[Any]:
    """Terminate the ownership-tagged single-host instance for this plan."""
    provider_cfg = _provider_cfg(cfg)
    plan_name = str(cfg.get("name") or "rodeo")
    identity = resolve_ssh_identity(workshop=plan_name)
    ssh_user = str(provider_cfg.get("ssh_user") or default_ssh_user(provider_cfg["type"]))
    dep = lifecycle.Deployment(
        name=plan_name, host_ids=[SINGLE_HOST_ID], ssh_user=ssh_user, identity_file=identity,
        provider_cfg=provider_cfg, store=stores.SingleHostStore(plan_name),
    )
    return lifecycle.release(dep, get_provider_fn=get_provider_fn or get_provider)


def protect_primary(
    cfg: dict[str, Any],
    on: bool,
    *,
    get_provider_fn: Callable[[str], Any] | None = None,
) -> list[Any]:
    """Tag (or untag) this login's single host of the plan with the protect tag."""
    provider_cfg = _provider_cfg(cfg)
    plan_name = str(cfg.get("name") or "rodeo")
    spec = ProvisionSpec(workshop=plan_name, host_ids=[SINGLE_HOST_ID], ssh_user="",
                         wait_ssh=False, known_instance_ids=[h.provider_id for h in
                                             stores.SingleHostStore(plan_name).load()
                                             if h.provider_id])
    provider = (get_provider_fn or get_provider)(str(provider_cfg["type"]))
    return provider.set_protect(spec, provider_cfg, on)


def execute_aws_up(
    cfg: dict[str, Any],
    *,
    profile: str | None = None,
    ref: str | None = None,
    get_provider_fn: Callable[[str], Any] | None = None,
    remote_timeout: float = 7200.0,
    plan_dir: Path | None = None,
) -> ProvisionedHost:
    """Provision (or reuse) primary EC2 host, then remote-run ``rodeo up``."""
    host, _ = _provision_and_run(
        cfg, profile=profile, ref=ref, get_provider_fn=get_provider_fn,
        remote_timeout=remote_timeout, plan_dir=plan_dir, detach=False,
    )
    return host


def execute_aws_up_detached(
    cfg: dict[str, Any],
    *,
    profile: str | None = None,
    ref: str | None = None,
    get_provider_fn: Callable[[str], Any] | None = None,
    remote_timeout: float = 7200.0,
    plan_dir: Path | None = None,
) -> tuple[ProvisionedHost, dict[str, Any]]:
    """Like execute_aws_up, but return once the host has started ``rodeo up``.

    Returns the host and run_remote_up's record (pid, start, log, host).
    Raises AlreadyRunning when a deploy is already running there.
    """
    host, info = _provision_and_run(
        cfg, profile=profile, ref=ref, get_provider_fn=get_provider_fn,
        remote_timeout=remote_timeout, plan_dir=plan_dir, detach=True,
    )
    assert info is not None
    return host, info


def _provision_and_run(
    cfg: dict[str, Any],
    *,
    profile: str | None,
    ref: str | None,
    get_provider_fn: Callable[[str], Any] | None,
    remote_timeout: float,
    plan_dir: Path | None,
    detach: bool,
) -> tuple[ProvisionedHost, dict[str, Any] | None]:
    # Resolve the bootstrap source *before* provisioning: a typo'd ref must
    # cost nothing. Validating it at first use would reject it only after an
    # i7i is already running and billing.
    resolve_install_source(_provider_cfg(cfg), ref=ref)
    # Same for registration: the host is registered from the shipped plan (#417).
    if preregister_payload(cfg) is not None and plan_dir is None:
        raise ConfigError("registration: the host is registered from the shipped plan, "
                          "and this deploy ships none")
    host = provision_primary(cfg, get_provider_fn=get_provider_fn)
    lab_dir = str(_provider_cfg(cfg).get("lab_dir") or DEFAULT_LAB_DIR)
    # The host runs `rodeo up --target <aws|gcp>`: it detects that it *is* that cloud's
    # VM (on_cloud_host), deploys locally, and keeps the cloud's host shaping.
    info = run_remote_up(
        cfg, host, profile=profile, ref=ref, timeout=remote_timeout, plan_dir=plan_dir,
        detach=detach, target=_cloud_target(cfg),
        player=player_deploy.command(cfg, lab_dir, plan_dir, base=profile or ""),
    )
    return host, info
