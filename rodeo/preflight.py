"""Host readiness checks and profile-fit detection.

Two audiences share this module:

- ``rodeo deploy --check`` and ``rodeo up`` call :func:`run_preflight` with a loaded
  plan to confirm the host can build *that* lab (RAM/disk sized from the plan).
- ``rodeo doctor`` and ``rodeo up`` (before a lab exists) call :func:`detect_host` +
  :func:`recommend_profile` to inspect the machine and suggest the largest lab that fits.

Detection uses only the stdlib (``/proc``, ``os``, ``shutil``) so it adds no deps and
degrades gracefully when a value cannot be read.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
from pathlib import Path

from rich.console import Console

from .config import provisioner

console = Console()

DEFAULT_IMAGE_DIR = "/var/lib/libvirt/images"

CORE_TOOLS = ("ansible-playbook", "ansible-galaxy", "kubectl")
OPTIONAL_TOOLS = ("virsh", "ssh")
# Python modules the deploy needs: libvirt-python (LibvirtDriver) and lxml
# (community.libvirt Ansible modules in the vms phase). Missing lxml only surfaces
# ~20 min into vms, so we check up front.
CORE_PY_MODULES = ("libvirt", "lxml")

# Beginner-facing profiles, smallest first, with the RAM each realistically needs.
# `up`/`doctor` recommend the largest profile whose need fits available RAM.
PROFILE_SIZING = [
    {"name": "rancher-test", "ram_gib": 18, "label": "Rancher Prime + single-node K3s and RKE2 clusters"},
    {"name": "rancher", "ram_gib": 30, "label": "Rancher Prime + K3s, RKE2 and 3-node RKE2 clusters"},
    {"name": "test", "ram_gib": 36, "label": "2-node Harvester (no Rancher)"},
    {"name": "harvester-ha", "ram_gib": 52, "label": "3-node Harvester, no Rancher (etcd HA)"},
    {"name": "harvester", "ram_gib": 72, "label": "3-node Harvester + Rancher Prime"},
]


def _read_meminfo() -> tuple[int, int]:
    """Return (total_mib, available_mib) from /proc/meminfo, or (0, 0)."""
    total = avail = 0
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                total = int(line.split()[1]) // 1024
            elif line.startswith("MemAvailable:"):
                avail = int(line.split()[1]) // 1024
    except OSError:
        pass
    return total, avail


def _read_avail_mib() -> int:
    """Available RAM in MiB (kept for the plan-sized RAM check)."""
    return _read_meminfo()[1]


def _lab_running_mib(cfg: dict) -> int:
    """RAM (MiB) held by this lab's own VMs that already run on this host.

    MemAvailable already excludes it, so a rerun that recreates nothing for
    them must not count it as used. A VM counts when its domain is stamped
    with this plan (rodeo's own VMs) or, for lab-in-a-box, carries the lab's
    FQDN domain name. 0 when libvirt can't be asked.
    """
    names = list(cfg.get("vms") or {})
    if not names:
        return 0
    from .engine.libvirt import LibvirtDriver, domain_name

    domains = [domain_name(cfg, n) for n in names]
    try:
        with LibvirtDriver(cfg.get("libvirt", {}).get("uri", "qemu:///system")) as lv:
            ours = set(domains) if cfg.get("type") == "lab-in-a-box" else set(lv.domains_owned_by(cfg.get("name", "")))
            return sum(vm.memory_mib or 0 for vm in lv.list_vms(domains)
                       if vm.state == "running" and vm.name in ours)
    except Exception:  # noqa: BLE001 - no libvirt or no connection: nothing to credit
        return 0


def _nested_enabled() -> bool:
    for p in (
        "/sys/module/kvm_intel/parameters/nested",
        "/sys/module/kvm_amd/parameters/nested",
    ):
        try:
            if Path(p).read_text().strip() in ("1", "Y"):
                return True
        except OSError:
            pass
    return False


def _module_present(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _in_libvirt_group() -> bool:
    """Whether the current process's groups include 'libvirt'.

    Checks the live session's supplementary groups (not just /etc/group
    membership) so a user just added via usermod still correctly shows False
    until they start a new session — matching reality (group changes need a
    fresh login).
    """
    try:
        import grp

        libvirt_gid = grp.getgrnam("libvirt").gr_gid
    except KeyError:
        return True  # no libvirt group on this host — nothing to warn about
    return libvirt_gid in os.getgroups()


def lever_checks(cfg: dict) -> list[tuple[str, bool, str, bool]]:
    """Python modules a ``provisioner: lever`` lab needs; none for Ansible labs."""
    if provisioner(cfg) != "lever":
        return []
    return [("python: jsonschema", _module_present("jsonschema"),
             "Python module 'jsonschema' not importable, lever needs it: pip install 'rodeo-cli[lever]'", False)]


def detect_pkg_mgr() -> str:
    """Best-effort package manager: zypper | apt | dnf | unknown."""
    for tool, mgr in (("zypper", "zypper"), ("apt-get", "apt"), ("dnf", "dnf")):
        if shutil.which(tool):
            return mgr
    return "unknown"


def _free_gib(image_dir: str) -> int:
    try:
        return shutil.disk_usage(image_dir).free // (1024 ** 3)
    except OSError:
        return -1


def detect_host(image_dir: str = DEFAULT_IMAGE_DIR) -> dict:
    """Inspect the machine. All fields degrade gracefully when unreadable."""
    total_mib, avail_mib = _read_meminfo()
    return {
        "is_root": os.geteuid() == 0,
        "pkg_mgr": detect_pkg_mgr(),
        "has_kvm": Path("/dev/kvm").exists(),
        "nested": _nested_enabled(),
        "ram_total_gib": total_mib // 1024 if total_mib else 0,
        "ram_avail_gib": avail_mib // 1024 if avail_mib else 0,
        "cpus": os.cpu_count() or 0,
        "image_dir": image_dir,
        "disk_free_gib": _free_gib(image_dir),
        "core_tools": {t: shutil.which(t) is not None for t in CORE_TOOLS},
        "optional_tools": {t: shutil.which(t) is not None for t in OPTIONAL_TOOLS},
        "py_modules": {m: _module_present(m) for m in CORE_PY_MODULES},
    }


def missing_core_tools(host: dict) -> list[str]:
    missing = [t for t, ok in host["core_tools"].items() if not ok]
    missing += [f"python3-{m}" for m, ok in host.get("py_modules", {}).items() if not ok and m == "lxml"]
    return missing


def recommend_profile(host: dict) -> tuple[str, bool]:
    """Return (profile_name, fits). Largest profile whose RAM need is met.

    When nothing fits, returns the smallest profile with ``fits=False`` so the caller
    can warn honestly instead of silently starting a deploy that will fail.
    """
    avail = host.get("ram_avail_gib") or host.get("ram_total_gib") or 0
    best = None
    for tier in PROFILE_SIZING:
        if avail >= tier["ram_gib"]:
            best = tier["name"]
    if best is not None:
        return best, True
    return PROFILE_SIZING[0]["name"], False


def profile_label(name: str) -> str:
    for tier in PROFILE_SIZING:
        if tier["name"] == name:
            return tier["label"]
    return name


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #

def _print_checks(title: str, checks: list[tuple[str, bool, str, bool]]) -> bool:
    """Print a check list. ``checks`` items are (label, ok, detail, optional).

    Optional failures render as warnings and do not flip the overall result.
    """
    console.print(f"\n[bold]{title}[/bold]\n")
    all_ok = True
    for label, ok, detail, optional in checks:
        if ok:
            console.print(f"  [green]✓[/green]  {label}")
        elif optional:
            console.print(f"  [yellow]⚠[/yellow]  {label}  [dim]{detail}[/dim]")
        else:
            console.print(f"  [red]✗[/red]  {label}  [dim]{detail}[/dim]")
            all_ok = False
    console.print()
    return all_ok


def _pending_nvme_pool_gib(
    storage: dict,
    *,
    sys_block: Path = Path("/sys/block"),
    proc_mounts: Path = Path("/proc/mounts"),
    by_id: Path = Path("/dev/disk/by-id"),
) -> int:
    """GiB that kvm_host is about to provide from an unmounted NVMe device.

    With ``storage.backend: nvme`` (set by host_context on aws), the kvm_host
    phase formats the largest non-root NVMe instance-store device and mounts it
    at ``storage.mount_point`` — see roles/kvm_host/tasks/nvme_storage.yml. That
    happens *after* preflight, so measuring free space in image_dir sees only
    the small root EBS volume and fails a deploy that would in fact have had
    terabytes: "need ~2420 GB, have 7 GB free" beside an idle 3.4 TB device.

    Report the pending capacity so the check reflects what the deploy will
    actually have. Returns 0 when this does not apply, leaving the ordinary
    free-space check in charge.
    """
    if str(storage.get("backend") or "").strip().lower() != "nvme":
        return 0
    try:
        mounted = proc_mounts.read_text()
    except OSError:
        return 0
    try:
        candidates = sorted(sys_block.glob("nvme*n1"))
    except OSError:
        return 0
    # GCE local SSD: kvm_host stripes every google-local-nvme-ssd-* disk into one
    # RAID0 pool, so the pending capacity is their sum, not the largest one.
    try:
        gce = {p.resolve().name for p in by_id.glob("google-local-nvme-ssd-*") if "-part" not in p.name}
    except OSError:
        gce = set()
    best = 0
    gce_total = 0
    for dev in candidates:
        name = dev.name
        # In use as a whole disk, or via any of its partitions (the root volume).
        if f"/dev/{name} " in mounted:
            continue
        if any(f"/dev/{part.name} " in mounted for part in dev.glob(f"{name}p*")):
            continue
        try:
            sectors = int((dev / "size").read_text().strip())
        except (OSError, ValueError):
            continue
        gib = sectors * 512 // (1024**3)
        best = max(best, gib)
        if name in gce:
            gce_total += gib
    return max(best, gce_total)


def _resource_needs(cfg: dict) -> tuple[int, int]:
    """Compute (need_mib, need_gb) from the actual VM set in cfg.

    Sums resources per VM by matching names to flavor keys in cfg["resources"].
    Falls back to the legacy Harvester×3+Rancher formula when the vms dict is absent.
    """
    res = cfg.get("resources", {})
    vms = cfg.get("vms", {})

    if vms:
        need_mib = need_gb = 0
        from .inventory import vm_flavor_map

        flavors = vm_flavor_map(cfg)
        for name in vms:
            if name.startswith("harvester"):
                r = res.get("harvester", {})
            elif name == "rancher":
                r = res.get("rancher", {})
            elif name == "eib":
                r = res.get("eib", {})
            elif name.startswith("edge"):
                r = res.get("edge-node", {})
            else:
                r = res.get(flavors.get(name) or vms[name].get("flavor", ""), {})
            need_mib += r.get("memory_mib", 0)
            need_gb  += r.get("disk_gb", 0)
        if need_mib > 0 or need_gb > 0:
            return need_mib, need_gb + 20  # +20 GB headroom

    # Legacy fallback: Harvester-only formula
    return (
        res.get("harvester", {}).get("memory_mib", 16384) * 3
        + res.get("rancher", {}).get("memory_mib", 8192),
        res.get("harvester", {}).get("disk_gb", 320) * 3
        + res.get("rancher", {}).get("disk_gb", 60)
        + 30,
    )


def run_preflight(cfg: dict, root: Path, phases_to_run: list[str] | None = None) -> bool:
    """Plan-sized preflight for ``deploy --check`` / ``up``. Prints results, returns ok.

    Core tools (ansible, kubectl) and host basics are hard requirements; virsh/ssh are
    warnings only (day-2 + fallbacks, libvirt-python is the primary path).

    ``phases_to_run`` is the list of phases that will actually execute (e.g. when
    ``--from rancher`` is used, only post-vms phases run). RAM and disk checks are
    skipped when ``vms`` is not in that list — VMs are already allocated on the host
    and checking free resources against full provisioning needs would always fail.

    They are also skipped when ``vms`` *is* in that list but this plan's ``vms``
    phase already completed once (per ``~/.rodeo/state``) — a re-run against an
    already-deployed lab (idempotency check, node-count-preserving edit, resumed
    ``--from vms``) doesn't need fresh capacity, the VMs already hold their RAM/disk.
    A first-time deploy always starts with empty state, so this never masks the
    real check for genuinely new provisioning.
    """
    storage = cfg.get("storage", {})
    image_dir = storage.get("image_dir", DEFAULT_IMAGE_DIR)

    # Resource checks only make sense when we are (re-)creating VMs that don't
    # already exist.
    from .state import is_phase_done

    plan_name = cfg.get("name", "rodeo")
    # The phase that creates the VMs: rodeo's own, or lab-in-a-box's setup_lab.py.
    vm_phase = "labinabox" if cfg.get("type") == "lab-in-a-box" else "vms"
    vms_already_deployed = is_phase_done(vm_phase, plan_name)
    check_resources = (
        (phases_to_run is None or vm_phase in phases_to_run) and not vms_already_deployed
    )

    checks: list[tuple[str, bool, str, bool]] = []
    checks.append(("root", os.geteuid() == 0, "not running as root — some phases require root", False))
    # lab-in-a-box labs whose VMs run in a cloud account need no KVM here at all.
    cloud_vms = False
    if cfg.get("type") == "lab-in-a-box":
        from .labinabox_host import cloud

        cloud_vms = cloud(cfg) is not None
    if cloud_vms:
        check_resources = False
    else:
        checks.append(("/dev/kvm", Path("/dev/kvm").exists(), "/dev/kvm not found — is KVM enabled?", False))
        checks.append(("nested virt", _nested_enabled(), "nested virtualization not enabled in kvm module", False))

    if check_resources:
        need_mib, need_gb = _resource_needs(cfg)
        avail_mib = _read_avail_mib()
        if avail_mib > 0:
            held_mib = _lab_running_mib(cfg)
            held = f" (+{held_mib // 1024} GiB held by this lab's running VMs)" if held_mib else ""
            checks.append(("RAM", avail_mib + held_mib >= need_mib,
                           f"need {need_mib // 1024} GiB, have {avail_mib // 1024} GiB available{held}", False))
        else:
            checks.append(("RAM", True, "could not read /proc/meminfo", False))

        free_gb = _free_gib(image_dir)
        pending_gb = _pending_nvme_pool_gib(storage)
        if pending_gb > max(free_gb, 0):
            # kvm_host will mount this before any VM disk is written.
            checks.append(("disk", pending_gb >= need_gb,
                           f"need ~{need_gb} GB, {pending_gb} GB pending on an unmounted "
                           f"NVMe device (kvm_host mounts it at {image_dir})", False))
        elif free_gb >= 0:
            checks.append(("disk", free_gb >= need_gb,
                           f"need ~{need_gb} GB, have {free_gb} GB free in {image_dir}", False))
        else:
            checks.append(("disk", True, f"cannot stat {image_dir}", False))

        # Soft: Instruqt nested KVM hates guest vCPU ≈ host vCPU.
        from .sizing import vcpu_overcommit_detail

        over = vcpu_overcommit_detail(cfg, os.cpu_count() or 0)
        if over:
            checks.append(("guest vCPU budget", False, over, True))

    from .awscli import check_credentials, ensure_on_path, labinabox_aws

    aws_spec = labinabox_aws(cfg)
    if aws_spec is not None:
        checks.append(("aws CLI", ensure_on_path() is not None,
                       "aws CLI not installed — run: sudo rodeo install-deps --aws", False))
        aws_ok, aws_detail = check_credentials(cfg)
        checks.append(("AWS credentials", aws_ok, aws_detail, False))
        # lab-in-a-box adds its SSH rule only to a group it is given; the VPC's
        # default group admits nothing from outside AWS.
        checks.append(("AWS security group", bool((aws_spec.get("settings") or {}).get("AWS_SECURITY_GROUP_ID")),
                       "set lab_in_a_box.cloud.settings.AWS_SECURITY_GROUP_ID to a security group in the "
                       "lab's VPC (an empty one will do): without it the VMs land in the VPC's default "
                       "group and rodeo cannot reach them", False))

    for tool in CORE_TOOLS:
        checks.append((tool, shutil.which(tool) is not None, f"{tool} not found in PATH", False))
    for mod in CORE_PY_MODULES:
        checks.append((
            f"python: {mod}", _module_present(mod),
            f"Python module '{mod}' not importable — run: sudo rodeo install-deps", False,
        ))
    checks.extend(lever_checks(cfg))
    for tool in OPTIONAL_TOOLS:
        checks.append((tool, shutil.which(tool) is not None,
                       f"{tool} not found in PATH (needed for 'attach', 'ssh', and some fallbacks)", True))

    if os.geteuid() != 0:
        checks.append(("libvirt group", _in_libvirt_group(),
                        "not in the 'libvirt' group — 'status'/'plan' will need sudo "
                        "to open the libvirt socket. Fix: sudo usermod -aG libvirt "
                        f"{os.environ.get('USER', '$USER')} (then log out/in)", True))

    title = f"Preflight — {cfg.get('name', 'rodeo')}"
    all_ok = _print_checks(title, checks)
    if all_ok:
        console.print("[bold green]All checks passed.[/bold green]\n")
    else:
        console.print("[bold red]One or more checks failed.[/bold red]\n")
    return all_ok
