"""rodeo install-deps — provision system packages for the rodeo."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

import tempfile
from typing import IO

import click
from rich.console import Console
from rich.markup import escape

from ..galaxy_collections import mark_collections_installed
from ..paths import invoking_home

console = Console()

_ZYPPER_PATTERNS = ["kvm_server", "kvm_tools"]
# python3-lxml is required by the community.libvirt Ansible modules (virt_net etc.)
# in the vms phase. On SUSE the generic name resolves via capabilities to the
# versioned package (e.g. python313-lxml).
# guestfs-tools provides virt-customize, used to inject cloud-init into the
# Rancher VM image (Leap 16 base images ship without it). See roles/vms images.yml.
_ZYPPER_PACKAGES = [
    "jq", "curl", "tmux", "xorriso", "qemu-tools",
    "qemu-ovmf-x86_64", "firewalld", "python3-firewall",
    "python3-libvirt-python", "python3-lxml", "guestfs-tools",
]
_APT_PACKAGES = [
    "qemu-kvm", "libvirt-daemon-system", "libvirt-clients",
    "xorriso", "tmux", "python3-libvirt", "python3-lxml", "libguestfs-tools",
    "jq", "curl", "firewalld",
]
_DNF_PACKAGES = [
    "qemu-kvm", "libvirt", "virt-install", "xorriso",
    "tmux", "python3-libvirt", "python3-lxml", "guestfs-tools",
    "jq", "curl", "firewalld",
]
_K8S_CHANNEL = "v1.36"


def zypper_boot_install_script() -> str:
    """Bash for an EC2 lab host's boot script: install what install-deps (and
    install.sh) would, while the laptop is still waiting for SSH.

    Best effort. It waits for the SLES PAYG repos to register, then installs
    the same set with the same flags, so install-deps finds it done. If it
    fails or runs late, install-deps installs as before (ZYPP_LOCK_TIMEOUT
    makes the two wait for each other instead of failing with exit 7).
    Live on AWS: ~1 min of zypper that used to start only after SSH.
    """
    patterns = " ".join(f"pattern:{p}" for p in _ZYPPER_PATTERNS)
    packages = " ".join(_ZYPPER_PACKAGES + ["ansible-core", "python3", "python3-pip", "git"])
    return (
        "#!/bin/bash\n"
        "command -v zypper >/dev/null || exit 0\n"
        "export ZYPP_LOCK_TIMEOUT=600\n"
        "for _ in $(seq 1 60); do zypper -n -q lr >/dev/null 2>&1 && break; sleep 5; done\n"
        f"zypper -n --gpg-auto-import-keys install {patterns} {packages}\n"
    )


def _run(cmd: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=check)


def _detect_distro() -> str:
    try:
        text = Path("/etc/os-release").read_text()
        ltext = text.lower()
        if "suse" in ltext or "opensuse" in ltext:
            return "suse"
        if "ubuntu" in ltext or "debian" in ltext:
            return "debian"
        if "fedora" in ltext or "rhel" in ltext or "centos" in ltext:
            return "fedora"
    except FileNotFoundError:
        pass
    for tool, distro in [("zypper", "suse"), ("apt-get", "debian"), ("dnf", "fedora")]:
        if shutil.which(tool):
            return distro
    return "unknown"


def _install_suse() -> None:
    console.print("[bold]  Installing zypper patterns...[/bold]")
    _run(["zypper", "--non-interactive", "install", "-t", "pattern"] + _ZYPPER_PATTERNS)
    console.print("[bold]  Installing zypper packages...[/bold]")
    _run(["zypper", "--non-interactive", "install"] + _ZYPPER_PACKAGES)
    # Ensure the libvirt Python binding is present.
    # On SLES/SUSE the package is python3-libvirt-python (suppress "no provider" if already satisfied or variant).
    try:
        _run(["zypper", "--non-interactive", "install", "python3-libvirt-python"], check=False)
    except Exception:
        pass
    # Start libvirt daemons (modular virtqemud on SLES 16+) so the socket exists for `plan` and `status`
    # to inspect current host state. This is needed before any deploy.
    # Note: some units may not exist on modular SLES; ignore failures (suppress stderr to avoid noise).
    try:
        for svc in ("virtqemud", "virtnetworkd", "virtstoraged"):
            _run(["systemctl", "enable", "--now", svc], check=False, stderr=subprocess.DEVNULL)
    except Exception:
        pass
    console.print("[bold]  Adding Kubernetes repo for kubectl...[/bold]")
    try:
        repo_url = f"https://pkgs.k8s.io/core:/stable:/{_K8S_CHANNEL}/rpm/"
        _run(["zypper", "--non-interactive", "addrepo", "--gpgcheck-strict", repo_url, "kubernetes"], check=False)
        _run(["zypper", "--non-interactive", "--gpg-auto-import-keys", "refresh"])
        _run(["zypper", "--non-interactive", "install", "kubectl"])
    except subprocess.CalledProcessError:
        console.print("[yellow]  ⚠  kubectl install failed — add the Kubernetes zypper repo manually[/yellow]")


def _install_debian() -> None:
    _run(["apt-get", "update", "-q"])
    _run(["apt-get", "install", "-y"] + _APT_PACKAGES)
    _install_kubectl_apt()


def _install_kubectl_apt() -> None:
    try:
        keyring = "/etc/apt/keyrings/kubernetes-apt-keyring.gpg"
        os.makedirs("/etc/apt/keyrings", exist_ok=True)
        urllib.request.urlretrieve(
            f"https://pkgs.k8s.io/core:/stable:/{_K8S_CHANNEL}/deb/Release.key",
            "/tmp/k8s-release.key",
        )
        _run(["gpg", "--dearmor", "-o", keyring, "/tmp/k8s-release.key"])
        with open("/etc/apt/sources.list.d/kubernetes.list", "w") as f:
            f.write(
                f"deb [signed-by={keyring}] "
                f"https://pkgs.k8s.io/core:/stable:/{_K8S_CHANNEL}/deb/ /\n"
            )
        _run(["apt-get", "update", "-q"])
        _run(["apt-get", "install", "-y", "kubectl"])
    except Exception as exc:
        console.print(f"[yellow]  ⚠  kubectl install failed: {exc}[/yellow]")


def _install_fedora() -> None:
    _run(["dnf", "install", "-y"] + _DNF_PACKAGES)
    try:
        with open("/etc/yum.repos.d/kubernetes.repo", "w") as f:
            f.write(
                "[kubernetes]\n"
                "name=Kubernetes\n"
                f"baseurl=https://pkgs.k8s.io/core:/stable:/{_K8S_CHANNEL}/rpm/\n"
                "enabled=1\ngpgcheck=1\n"
                f"gpgkey=https://pkgs.k8s.io/core:/stable:/{_K8S_CHANNEL}/rpm/repodata/repomd.xml.key\n"
            )
        _run(["dnf", "install", "-y", "kubectl"])
    except Exception as exc:
        console.print(f"[yellow]  ⚠  kubectl install failed: {exc}[/yellow]")


_ANSIBLE_DISTRO_PKG = {
    "suse":   ["zypper", "--non-interactive", "install", "ansible-core"],
    "debian": ["apt-get", "install", "-y", "ansible-core"],
    "fedora": ["dnf", "install", "-y", "ansible-core"],
}


def _install_ansible_core(distro: str) -> None:
    """Prefer the distro package (plays nice with PEP 668); fall back to pip."""
    if shutil.which("ansible-playbook"):
        console.print("[bold]  ansible-playbook already present — skipping install.[/bold]")
        return

    pkg_cmd = _ANSIBLE_DISTRO_PKG.get(distro)
    installed = False
    if pkg_cmd:
        console.print(f"[bold]  Installing ansible-core via {pkg_cmd[0]}...[/bold]")
        installed = _run(pkg_cmd, check=False).returncode == 0 and \
            shutil.which("ansible-playbook") is not None

    if not installed:
        console.print("[bold]  Installing ansible-core via pip...[/bold]")
        _run([sys.executable, "-m", "pip", "install", "--quiet", "ansible-core>=2.16"])


def _install_ansible(distro: str) -> None:
    _install_ansible_core(distro)
    _finish_ansible_collections(_start_ansible_collections())


_REQUIREMENTS = Path(__file__).parent.parent / "data" / "ansible" / "requirements.yml"
_GALAXY_FAILED = (
    "[red]  ✗  ansible-galaxy collection install failed — "
    "rodeo deploy will retry, but check network access to galaxy.ansible.com[/red]"
)


def _start_ansible_collections() -> tuple[subprocess.Popen, IO[bytes]] | None:
    """Start ansible-galaxy in the background and return it, or None.

    It only needs the network, so on SUSE it downloads while zypper installs
    the KVM stack (live on AWS: ~38 s that used to run after zypper)."""
    console.print("[bold]  Installing Ansible collections (in the background)...[/bold]")
    if not _REQUIREMENTS.exists():
        console.print("[yellow]  ⚠  requirements.yml not found, skipping collection install[/yellow]")
        return None
    # Output to a temp file, not a pipe: nobody reads the pipe while zypper
    # runs, and a full pipe would stall galaxy.
    out = tempfile.TemporaryFile()
    try:
        proc = subprocess.Popen(
            ["ansible-galaxy", "collection", "install", "-r", str(_REQUIREMENTS)],
            stdout=out, stderr=subprocess.STDOUT,
        )
    except OSError as exc:
        out.close()
        console.print(f"[red]  ✗  could not start ansible-galaxy: {escape(str(exc))}[/red]")
        return None
    return proc, out


def _finish_ansible_collections(started: tuple[subprocess.Popen, IO[bytes]] | None) -> None:
    if started is None:
        return
    proc, out = started
    with out:
        rc = proc.wait()
        out.seek(0)
        text = out.read().decode(errors="replace").strip()
    if rc != 0:
        if text:
            console.print(text[-2000:])
        console.print(_GALAXY_FAILED)
        return
    console.print("[green]  ✓  Ansible collections installed[/green]")
    # The deploy runner reinstalls unless its marker says the requirements are
    # installed. Write it only when galaxy installed into the same home the
    # marker lives in (plain root, or sudo -H): under plain sudo the two can
    # differ, and a marker there would skip a needed install.
    if Path.home().resolve() == invoking_home().resolve():
        try:
            mark_collections_installed(_REQUIREMENTS)
        except OSError:
            pass


_AWS_PREREQS = {
    "suse":   ["zypper", "--non-interactive", "install", "curl", "gpg2", "unzip"],
    "debian": ["apt-get", "install", "-y", "curl", "gnupg", "unzip"],
    "fedora": ["dnf", "install", "-y", "curl", "gnupg2", "unzip"],
}


def install_aws_cli(distro: str) -> None:
    """The AWS CLI v2 from AWS (signature-checked, rodeo/awscli.py), plus curl, gpg
    and unzip for its installer. Skipped when an aws CLI is already installed."""
    from ..awscli import ensure_on_path, install_cli

    existing = ensure_on_path()
    if existing:
        console.print(f"[bold]  aws CLI already present ({existing}) — skipping install.[/bold]")
        return
    if any(shutil.which(t) is None for t in ("curl", "gpg", "unzip")) and distro in _AWS_PREREQS:
        _run(_AWS_PREREQS[distro])
    console.print("[bold]  Installing the AWS CLI v2 (installer signature checked)...[/bold]")
    try:
        version = install_cli()
    except RuntimeError as exc:
        console.print(f"[red]  ✗  AWS CLI install failed: {escape(str(exc))}[/red]")
        raise SystemExit(1)
    console.print(f"[green]  ✓  {version}[/green]")


def _install_story_deps(distro: str) -> None:
    """rmstory + multilang from their GitHub release distro packages (never PyPI)."""
    from ..storydeps import install_story_deps, rmstory_available

    console.print("[bold]  Installing story dependencies (rmstory + multilang)...[/bold]")
    names = install_story_deps(distro)
    for name in names:
        console.print(f"[green]  ✓  {name}[/green]")
    if rmstory_available():
        console.print("[green]  rmstory importable.[/green]")
    else:
        console.print(
            "[yellow]  ⚠  rmstory installed but not importable in this Python. "
            "If using a venv, recreate it with --system-site-packages.[/yellow]"
        )


def _ensure_invoking_user_in_libvirt_group() -> None:
    """Add the real (non-root) user to the ``libvirt`` group.

    rodeo's privileged deploy phases self-escalate via sudo (see privilege.py),
    but read-only commands (``status``, ``plan``) only need to open the libvirt
    socket — they should never require root. Without ``libvirt`` group
    membership, a non-root ``qemu:///system`` connection fails outright
    ("no polkit agent available"), forcing every user to reach for sudo just to
    check status. Most distros ship a default polkit rule granting
    ``libvirt`` group members that access, so group membership alone is
    normally enough.

    Uses ``SUDO_USER`` (set by the ``sudo rodeo install-deps`` invocation this
    command already requires) rather than any hardcoded name, so this benefits
    whoever actually runs it. No-op when genuinely root with no invoking user
    (nothing to grant access to) or when the host has no ``libvirt`` group.
    """
    user = os.environ.get("SUDO_USER")
    if not user or user == "root":
        return
    if subprocess.run(["getent", "group", "libvirt"], capture_output=True).returncode != 0:
        console.print("[yellow]  ⚠  no 'libvirt' group on this host — skipping unprivileged libvirt access setup[/yellow]")
        return
    current_groups = subprocess.run(
        ["id", "-nG", user], capture_output=True, text=True
    ).stdout.split()
    if "libvirt" in current_groups:
        console.print(f"[green]  ✓  {user} already in the libvirt group[/green]")
        return
    r = _run(["usermod", "-aG", "libvirt", user], check=False)
    if r.returncode == 0:
        console.print(
            f"[green]  ✓  Added {user} to the libvirt group[/green] "
            "[dim](log out/in, or run `newgrp libvirt`, for it to take effect — "
            "then 'rodeo status'/'rodeo plan' work without sudo)[/dim]"
        )
    else:
        console.print(
            f"[yellow]  ⚠  Could not add {user} to the libvirt group (usermod exit {r.returncode}) "
            "— read-only commands will need sudo[/yellow]"
        )


@click.command("install-deps")
@click.option("--skip-ansible", is_flag=True, help="Skip ansible-core pip install.")
@click.option("--story", is_flag=True, default=False,
              help="Also install the story/i18n dependencies (rmstory + multilang) "
                   "as distro packages from their GitHub releases — never from PyPI.")
@click.option("--aws", "aws", is_flag=True, default=False,
              help="Also install the AWS CLI v2 (from AWS, signature-checked), needed to deploy "
                   "lab-in-a-box VMs into AWS.")
@click.option("--link", is_flag=True, help="Create/update /usr/local/bin/rodeo symlink to this invocation (so plain 'rodeo' and 'sudo rodeo' work without exports or full paths).")
@click.option("--force-link", is_flag=True, help="Force overwrite an existing /usr/local/bin/rodeo symlink.")
def install_deps_cmd(skip_ansible: bool, story: bool, aws: bool, link: bool, force_link: bool) -> None:
    """Install system packages and tools required to run rodeo deploy."""
    if os.geteuid() != 0:
        console.print("[red]Must run as root: sudo rodeo install-deps[/red]")
        raise SystemExit(1)

    # Wait for another zypper (an EC2 lab host installs these packages from its
    # boot script, see build_ec2_userdata) instead of failing with exit 7.
    os.environ.setdefault("ZYPP_LOCK_TIMEOUT", "600")

    distro = _detect_distro()
    console.print(f"\n[bold cyan]Installing packages for: {distro}[/bold cyan]")

    galaxy = None
    try:
        if distro == "suse":
            if not skip_ansible:
                # ansible-core first (small), so galaxy downloads during the
                # long KVM pattern install below.
                _install_ansible_core(distro)
                galaxy = _start_ansible_collections()
            _install_suse()
        elif distro == "debian":
            _install_debian()
        elif distro == "fedora":
            _install_fedora()
        else:
            console.print("[red]Cannot detect distro. Install packages manually.[/red]")
            raise SystemExit(1)

        if not skip_ansible:
            if distro == "suse":
                _finish_ansible_collections(galaxy)
                galaxy = None
            else:
                _install_ansible(distro)

        if story:
            _install_story_deps(distro)

        if aws:
            install_aws_cli(distro)
    except subprocess.CalledProcessError as exc:
        if galaxy is not None:
            galaxy[0].kill()
            galaxy[1].close()
        cmd = " ".join(str(c) for c in exc.cmd[:4])
        console.print(
            f"\n[red]✗  Package installation failed (exit {exc.returncode}): {cmd} ...[/red]\n"
            "Check network access and repository configuration, then re-run."
        )
        raise SystemExit(exc.returncode or 1)

    console.print("\n[bold green]✓  Dependencies installed.[/bold green]")

    _ensure_invoking_user_in_libvirt_group()

    # Verify critical Python bindings (especially for SLES where libvirt-python
    # is a system package that venvs need --system-site-packages to see).
    try:
        import libvirt  # noqa: F401
        console.print("[green]  libvirt-python binding importable.[/green]")
    except ImportError:
        console.print(
            "[yellow]  ⚠  libvirt-python binding not importable in this Python. "
            "If using a venv, recreate it with --system-site-packages.[/yellow]"
        )

    # Make rodeo feel like a normal system binary: create a stable symlink in /usr/local/bin.
    # This is the main win for the "first phase" friction (no more export RODEO=long/path every shell,
    # and 'sudo rodeo' becomes possible without remembering the venv location).
    # Call with --link (or --force-link) on the *first* sudo $RODEO install-deps.
    # The symlink points at the venv's rodeo script (its shebang keeps the correct python + site-packages).
    # Re-run --force-link if you move/ recreate the venv later.
    rodeo_bin = os.path.realpath(sys.argv[0]) if sys.argv[0] else None
    target = Path("/usr/local/bin/rodeo")
    if (link or force_link) and rodeo_bin and Path(rodeo_bin).exists():
        try:
            cur = os.path.realpath(str(target)) if (target.exists() or target.is_symlink()) else None
            desired = os.path.realpath(rodeo_bin)
            if target.exists() or target.is_symlink():
                if force_link:
                    target.unlink(missing_ok=True)
                    target.symlink_to(rodeo_bin)
                    console.print(f"[green]✓  /usr/local/bin/rodeo -> {rodeo_bin} (overwritten)[/green]")
                elif cur == desired:
                    console.print("[green]✓  /usr/local/bin/rodeo already points here[/green]")
                else:
                    console.print("[yellow]⚠  /usr/local/bin/rodeo exists and points elsewhere — use --force-link to replace[/yellow]")
            else:
                target.symlink_to(rodeo_bin)
                console.print(f"[green]✓  /usr/local/bin/rodeo -> {rodeo_bin}[/green]")
            console.print("[dim]  Now 'rodeo' (in PATH) and 'sudo rodeo' should work. If sudo restricts PATH, use: sudo env PATH=/usr/local/bin:$PATH rodeo ...[/dim]")
        except Exception as exc:
            console.print(f"[yellow]⚠  Could not create /usr/local/bin/rodeo link: {exc}[/yellow]")
    elif rodeo_bin:
        # Always give the one-liner so users know the easy path even if they didn't pass --link this time.
        console.print("\n[bold]Make 'rodeo' a normal command (recommended, run once):[/bold]")
        console.print(f"  sudo {rodeo_bin} install-deps --link")
        console.print("  # (or sudo ln -s " + rodeo_bin + " /usr/local/bin/rodeo )")
        console.print("  # After this, drop the 'export RODEO=...' and long paths in future shells.")

    console.print("Next step: [bold]rodeo init[/bold]  (or `rodeo init --example harvester-lab-config /path/to/lab` for the 2-node test variant)")
    console.print("[dim]After --link above you can usually just use 'rodeo' and 'sudo -E rodeo ...'[/dim]")
