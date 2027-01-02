"""Install the player on one lab host (``sudo rodeo player setup``).

Runs on the KVM host after ``rodeo up`` finished. Idempotent: re-running it
updates the track pin, the config and the units in place.

What it installs, all new names, nothing the existing lab uses:

- the ``student`` user, through the claim portal's own setup script and its
  proofs (no sudo, no privileged groups, cannot read the rodeo key), plus a
  copy of the lab kubeconfig the chapters tell the student to use;
- the track at a pinned commit, root-only (it holds the solve scripts), when
  the profile has one; without it the player shows the UIs, a terminal, the
  credentials and the web guide link (``guide_url``), with the guide folded;
- the player, one program of its own (suse-rodeo-player, pinned by version and
  checksum), as three units: ``rodeo-player`` (the page and the chapter scripts,
  loopback), ``rodeo-player-student`` (the terminal and the editor's files, as
  ``student``, loopback) and ``rodeo-player-front`` (HTTPS and the login, the only
  public listener: the player's name plus one per product UI);
- the lab's passwords as track variables, and the credentials the profile
  lists, resolved into a root-only file the player shows behind the login.

What the lab shows (title, track, product UIs, kubeconfig, variables) comes
from the lab profile's ``player.yaml`` (rodeo.player.profile).

Access: only a browser that opened the lab link gets in, on every name. The
link's token also ends up in that browser's history: treat it like the lab
password.

Names and TLS, two modes:

- test mode (no ``--domain``): ``<ip-dashed>.sslip.io``, ``<ui key>.`` under
  it (``hv.``, ``rancher.``), the player's own CA;
- owned zone (``--domain`` + ``--label``): flat names ``<label>`` and
  ``<ui key>-<label>`` under the zone, and the event's
  wildcard certificate pushed by the laptop (``--tls-stdin``). It lands in
  /etc/rodeo-player/tls, root-only 0600; the front door reads it through systemd
  ``LoadCredential``, so neither its account nor the student can open the key
  file. No ACME on the lab.

The player runs as root (chapter
scripts need the root kubeconfig and root's key to the Rancher VM) under the
systemd sandbox in player_unit().
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..gitsha import SHA_RE
from ..fleet.portal import STUDENT_SETUP_SCRIPT, STUDENT_USER
from .fromstory import build_track, has_story
from .profile import PLAYER_PORT, PUBLIC_PORT, STUDENT_PORT, PlayerMachine, PlayerProfile, PlayerUI, has_profile
from .profile import load as load_profile
from .track import CHAPTER_DIR, CHECK_TIMEOUT, DEFAULT_HOST, check_timeout_ok

# The player: https://github.com/SUSE-Technical-Marketing/suse-rodeo-player. One program,
# pinned here. The checksum is the one in the release's SHA256SUMS.
PLAYER_REPO = "https://github.com/SUSE-Technical-Marketing/suse-rodeo-player"
PLAYER_VERSION = "0.2.5"
PLAYER_SHA256 = "dad0be6e4dde93c300b97f78a271d90997e8e2e8f1e715d508bb30f1689aaab4"  # linux_amd64
PLAYER_URL = f"{PLAYER_REPO}/releases/download/v{PLAYER_VERSION}/suse-rodeo-player_{PLAYER_VERSION}_linux_amd64"
PLAYER_BIN = Path("/usr/local/bin/suse-rodeo-player")

ETC = Path("/etc/rodeo-player")
VAR = Path("/var/lib/rodeo-player")
TRACK_DIR = VAR / "track"
STATE_DIR = VAR / "state"
CONFIG = ETC / "config.json"
AUTH_FILE = VAR / "auth.json"     # root-only: lab secret + access token
CREDENTIALS_FILE = VAR / "credentials.json"  # root-only: what the student logs in with
# Sorts after the student's blanket deny (zz-rodeo-student, fleet/portal.py):
# sudo applies the last matching rule.
STUDENT_SUDOERS = Path("/etc/sudoers.d/zzz-rodeo-player-student")
STUDENT_RODEO_DIR = Path("/usr/local/libexec/rodeo-player")   # the student's rodeo shim + root wrapper
STUDENT_ROOT_RODEO = STUDENT_RODEO_DIR / "rodeo-root"
STUDENT_PROFILE_D = Path("/etc/profile.d/rodeo-player-student.sh")
STUDENT_VM_KEY = VAR / "student-vm-key"      # root-only copy of the student's key to the lab VMs
FRONT_USER = "rodeo-player-front"
FRONT_UNIT = "rodeo-player-front.service"
FRONT_DATA = Path("/var/lib/rodeo-player-front")
TLS_DIR = ETC / "tls"              # root 0700
TLS_CERT = TLS_DIR / "cert"         # root 0600, chain
TLS_KEY = TLS_DIR / "key"           # root 0600; the front door gets it via LoadCredential
CA_ROOT = FRONT_DATA / "pki" / "authorities" / "local" / "root.crt"
# rodeo up writes the kubeconfig to the invoking user's ~/.rodeo: /root on a
# single-host lab, the SSH user's home (ec2-user) on a fleet host. The player
# keeps its own root-only copy, so it does not depend on which one it was.
PLAYER_KUBECONFIG = VAR / "lab-kubeconfig"
STUDENT_GROUP = "rodeo-student"

_NAME_RE = re.compile(r"^(?=.{1,200}$)[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")


@dataclass(frozen=True)
class SetupOptions:
    base: str                       # e.g. 13-61-184-227.sslip.io
    track_ref: str                  # full commit SHA of the track ("" = profile has none)
    profile: PlayerProfile = field(default_factory=load_profile)
    track_repo: str = ""            # empty = the profile's
    # A lab directory whose own story/ becomes the track (rodeo.player.fromstory), or a
    # folder that is a track already.
    # Set, it replaces the git track: the chapters never leave this host.
    chapters: str = ""
    sandbox_id: str = ""
    check_timeout: int = CHECK_TIMEOUT  # seconds per check script
    # Owned-zone mode (flat names under one wildcard certificate):
    # base = <label>.<domain>, UIs = <key>-<label>.<domain> (hv-, rancher-).
    # Empty = the sslip.io test mode, UIs = <key>.<base>.
    domain: str = ""
    # Certificate chain + key (PEM). Empty = the player's own CA. Never in repr.
    tls_pem: str = field(default="", repr=False)

    @property
    def repo(self) -> str:
        """The git track to pin, or "" when there is none to fetch: a lab's own chapters
        (*chapters*) are built in place instead."""
        if self.chapters:
            return ""
        return self.track_repo or self.profile.track_repo

    @property
    def public_port(self) -> int:
        """The port in the addresses the student opens: the proxy's own, when there is one."""
        behind_proxy = self.domain and not self.tls_pem
        return PUBLIC_PORT if behind_proxy else self.profile.port

    def origin(self, name: str) -> str:
        """https://*name*, with the port when it is not the usual one."""
        return origin(name, self.public_port)

    @property
    def title(self) -> str:
        return self.profile.title

    def validate(self) -> None:
        self.profile.validate()
        for name in self.names.values():
            if not _NAME_RE.match(name):
                raise ValueError(f"not a DNS name: {name!r}")
        if self.domain and not self.base.endswith("." + self.domain):
            raise ValueError(f"{self.base!r} is not under --domain {self.domain!r}")
        if self.tls_pem:
            split_pem(self.tls_pem)
        if self.chapters:
            if self.track_repo or self.track_ref:
                raise ValueError("--chapters plays the lab's own chapters: drop --track-repo and --track-ref")
            lab = Path(self.chapters)
            if not lab.is_dir():
                raise ValueError(f"--chapters is not a directory: {self.chapters}")
            if not has_story(lab) and not chapter_count(lab):
                raise ValueError(f"{self.chapters} has no chapters: expected story/NN-<name>.md, "
                                 "or a track with NN-<name>/assignment.md")
        elif self.repo:
            if not SHA_RE.match(self.track_ref):
                raise ValueError("--track-ref must be a full 40-character commit SHA (pin the track)")
            if not self.repo.startswith("https://"):
                raise ValueError("--track-repo must be an https:// git URL")
        elif self.track_ref:
            raise ValueError(f"lab profile {self.profile.name} has no track: drop --track-ref")
        check_timeout_ok(self.check_timeout)

    @property
    def names(self) -> dict[str, str]:
        """``player`` and one name per product UI, keyed by the UI's key."""
        out = {"player": self.base}
        label = self.base.removesuffix(f".{self.domain}")
        for ui in self.profile.uis:
            out[ui.key] = f"{ui.key}-{label}.{self.domain}" if self.domain else f"{ui.key}.{self.base}"
        return out


def origin(name: str, port: int) -> str:
    return f"https://{name}" + ("" if port == PUBLIC_PORT else f":{port}")


_PEM_RE = re.compile(r"-----BEGIN ([A-Z ]+)-----\n.*?\n-----END \1-----\n?", re.DOTALL)


def split_pem(bundle: str) -> tuple[str, str]:
    """Certificate chain and private key out of one PEM bundle."""
    certs, keys = [], []
    for m in _PEM_RE.finditer(bundle.replace("\r\n", "\n")):
        block = m.group(0).rstrip("\n") + "\n"
        if m.group(1) == "CERTIFICATE":
            certs.append(block)
        elif m.group(1).endswith("PRIVATE KEY"):
            keys.append(block)
    if not certs or len(keys) != 1:
        raise ValueError("TLS bundle must hold the certificate chain and exactly one private key (PEM)")
    return "".join(certs), keys[0]


def setup_command(lab: str, base: str = "", rodeo: str = "rodeo", *,
                  domain: str = "", label: str = "") -> str:
    """The ``rodeo player setup`` that installs the player for the lab at *lab*.

    *lab* is the lab directory on the host the player will run on, *base* that lab's base
    profile and *rodeo* the binary to call there. ``--profile`` is passed only when *base*
    has a ``player.yaml``, since that authored file says what the student UI shows; without
    one the player reads the lab itself (:mod:`rodeo.player.fromplan`).

    *domain* and *label* name the lab in a zone a proxy serves (a hosted sandbox's service
    tabs), so the names are flat and the proxy's own certificate is the one the student
    meets; without them the player names itself after the host's own address.
    """
    profile = f"--profile {shlex.quote(base)} " if has_profile(base) else ""
    names = ""
    if domain:
        names = (f"--domain {shlex.quote(domain)} --label {shlex.quote(label or 'player')} "
                 "--behind-proxy ")
    return f"{shlex.quote(rodeo)} player setup {profile}{names}--chapters {shlex.quote(lab)}"


def domain_base(label: str, domain: str) -> str:
    """``k7q2mx`` + ``labs.example.com`` -> ``k7q2mx.labs.example.com``."""
    if not re.match(r"^[a-z0-9]([a-z0-9-]{0,40}[a-z0-9])?$", label):
        raise ValueError(f"bad lab label {label!r} (lowercase letters, digits, dashes)")
    return f"{label}.{domain.strip('.').lower()}"


def sslip_base(public_ip: str) -> str:
    """``1.2.3.4`` -> ``1-2-3-4.sslip.io`` (resolves to the IP, any prefix too)."""
    if not re.match(r"^\d{1,3}(\.\d{1,3}){3}$", public_ip):
        raise ValueError(f"not an IPv4 address: {public_ip!r}")
    return public_ip.replace(".", "-") + ".sslip.io"


def aws_public_ip(timeout: float = 3.0) -> str:
    """The instance's public IPv4 from IMDSv2."""
    token_req = urllib.request.Request(
        "http://169.254.169.254/latest/api/token", method="PUT",
        headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"})
    token = urllib.request.urlopen(token_req, timeout=timeout).read().decode()
    ip_req = urllib.request.Request(
        "http://169.254.169.254/latest/meta-data/public-ipv4",
        headers={"X-aws-ec2-metadata-token": token})
    return urllib.request.urlopen(ip_req, timeout=timeout).read().decode().strip()


def gce_public_ip(timeout: float = 3.0) -> str:
    """The instance's public IPv4 from the Compute Engine metadata server.

    The address is 1:1 NAT there, so the instance's own interface never carries it and
    route_ipv4() would hand out a private one.
    """
    req = urllib.request.Request(
        "http://metadata.google.internal/computeMetadata/v1/instance/"
        "network-interfaces/0/access-configs/0/external-ip",
        headers={"Metadata-Flavor": "Google"})
    return urllib.request.urlopen(req, timeout=timeout).read().decode().strip()


def route_ipv4() -> str:
    """This host's IPv4 address on its default route. ValueError when there is none to read."""
    try:
        res = subprocess.run(["ip", "-4", "route", "get", "8.8.8.8"],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f"cannot read this host's own address: {exc}") from exc
    parts = res.stdout.split()
    if res.returncode == 0 and "src" in parts:
        at = parts.index("src") + 1
        if at < len(parts):
            return parts[at]
    raise ValueError("this host has no IPv4 default route to take an address from")


def local_base() -> str:
    """The base name this host's player links use without ``--base`` or ``--domain``: the
    instance's public IPv4 where the cloud publishes one, else the host's default-route
    address, as an sslip.io name. ValueError when there is neither to read.

    A private address still works for a student on the same network, which is what a lab on a
    bare-metal host has.
    """
    for published in (aws_public_ip, gce_public_ip):
        try:
            return sslip_base(published())
        except (OSError, ValueError):
            continue
    return sslip_base(route_ipv4())


# ---------------------------------------------------------------- rendered files

def _tab_key(ui: PlayerUI) -> str:
    """How the player finds a tab's site: the port, after its machine unless that is the lab host."""
    return f"{ui.tab_host}:{ui.tab_port}" if ui.tab_host else str(ui.tab_port)


def _environment(env_file: str, environment: dict[str, str]) -> dict[str, Any]:
    return {**({"env_file": env_file} if env_file else {}), **({"environment": environment} if environment else {})}


def _machines_config(profile: PlayerProfile) -> dict[str, Any]:
    """What only a track on several machines, or a host with settings of its own, needs."""
    machines = {name: {**({"scripts": m.scripts} if m.scripts else {}), **({"student": m.student} if m.student else {}),
                       **_environment(m.env_file, m.environment)}
                for name, m in profile.machines.items()}
    return {
        **({"host": profile.lab_host} if profile.lab_host != DEFAULT_HOST else {}),
        **({"track_scripts": True} if profile.track_scripts else {}),
        **_environment(profile.env_file, profile.environment),
        **({"machines": machines} if machines else {}),
    }


def _lab_tabs(profile: PlayerProfile) -> list[dict[str, Any]]:
    """The tabs where the track names none: each UI, then a terminal on every machine."""
    def on(machine: str) -> dict[str, str]:
        return {"hostname": machine} if machine else {}

    def runs(cmd: str) -> dict[str, str]:
        return {"cmd": cmd} if cmd else {}

    return [
        # A <site>.<machine> only exists in a track's own addresses.
        *({"title": ui.label, "type": "service", "port": ui.tab_port, **on(ui.tab_host)}
          for ui in profile.uis if "." not in ui.tab_host),
        {"title": "Terminal", "type": "terminal", **runs(profile.cmd)},
        *({"title": f"Terminal ({name})", "type": "terminal", **on(name), **runs(m.cmd)}
          for name, m in profile.machines.items() if profile.shell_address(m)),
    ]


def player_config(opts: SetupOptions) -> dict:
    """The player's config.json. Its README documents every key; it refuses one it does not know."""
    n = opts.names
    creds = f"/run/credentials/{FRONT_UNIT}"  # where systemd puts LoadCredential's copies
    student = f"http://127.0.0.1:{STUDENT_PORT}/healthz"
    shells = {f"{name}:{part}": f"tcp://{address.rpartition('@')[2]}:22"
              for name, m in opts.profile.machines.items() if (address := opts.profile.shell_address(m))
              for part in ("terminal", "editor")}
    return {
        "track_dir": str(TRACK_DIR),
        "state_dir": str(STATE_DIR),
        "title": opts.title,
        "listen": "127.0.0.1",
        "port": PLAYER_PORT,
        "sandbox_id": opts.sandbox_id,
        "public_name": n["player"],
        "sites": {_tab_key(ui): {"host": n[ui.key], "upstream": f"{ui.scheme}://{ui.upstream}",
                                 **({"upstream_host": ui.upstream_host} if ui.upstream_host else {})}
                  for ui in opts.profile.uis},
        "front": {
            "data_dir": str(FRONT_DATA),
            "student_port": STUDENT_PORT,
            **({"listen": f":{opts.profile.port}"} if opts.profile.port != PUBLIC_PORT else {}),
            **({"public_port": opts.public_port} if opts.public_port != PUBLIC_PORT else {}),
            **({"certificate": f"{creds}/cert", "key": f"{creds}/key"} if opts.tls_pem else {}),
        },
        "check_timeout": opts.check_timeout,
        # The player probes every site's upstream by itself; "" is a UI the lobby does not wait for.
        "probes": {**{_tab_key(ui): "" for ui in opts.profile.uis if not ui.lobby},
                   "terminal": student, "editor": student, **shells},
        "track": bool(opts.repo or opts.chapters),
        "guide_url": opts.profile.guide_url,
        "lab_tabs": _lab_tabs(opts.profile),
        "credentials_file": str(CREDENTIALS_FILE),
        **({"credential_variables": [{k: v for k, v in asdict(c).items() if v}
                                     for c in opts.profile.credential_variables]}
           if opts.profile.credential_variables else {}),
        "auth_file": str(AUTH_FILE),
        "kubeconfig": str(PLAYER_KUBECONFIG) if opts.profile.kubeconfig else "",
        "root_tabs": opts.profile.root_tabs,
        "troubleshoot": opts.profile.troubleshoot,
        **_machines_config(opts.profile),
    }


def player_unit() -> str:
    return f"""[Unit]
Description=rodeo lab player (loopback)
After=network-online.target

[Service]
# Root, because the chapter scripts need the root kubeconfig and root's SSH
# key to the Rancher VM. Sandboxed so a bug in the web process cannot change
# the host: everything read-only except root's home (kubectl cache, ssh
# known_hosts) and the player's own state; no capabilities, so uid 0 only
# reaches what root owns. Every chapter script was run under exactly these
# settings on a live lab (2026-11-25). Root's terminal and editor tabs are not
# held to them: the player has systemd run those.
ExecStart={PLAYER_BIN} serve --config {CONFIG}
Restart=on-failure
ProtectSystem=strict
ReadWritePaths={VAR} /root
PrivateTmp=yes
NoNewPrivileges=yes
CapabilityBoundingSet=
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
RestrictSUIDSGID=yes
LockPersonality=yes
RestrictRealtime=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6

[Install]
WantedBy=multi-user.target
"""


def student_unit(opts: SetupOptions | None = None) -> str:
    libvirt = (" LIBVIRT_DEFAULT_URI=qemu:///system"
               if opts is not None and opts.profile.student_libvirt else "")
    # sudo needs new privileges: only labs whose guide runs rodeo commands as root.
    nnp = "no" if opts is not None and opts.profile.student_rodeo_commands else "yes"
    return f"""[Unit]
Description=rodeo lab player terminal and files (as {STUDENT_USER}, loopback)
After=network-online.target

[Service]
User={STUDENT_USER}
WorkingDirectory=~
Environment=HOME=/home/{STUDENT_USER}{libvirt}
ExecStart={PLAYER_BIN} student --port {STUDENT_PORT}
# Always: it runs as the student, who can stop it.
Restart=always
RestartSec=2
NoNewPrivileges={nnp}

[Install]
WantedBy=multi-user.target
"""


def front_unit(opts: SetupOptions | None = None) -> str:
    # The key stays root-only on disk; systemd hands the unit a private copy
    # that only this service can read.
    creds = (f"LoadCredential=cert:{TLS_CERT}\nLoadCredential=key:{TLS_KEY}\n"
             if opts is not None and opts.tls_pem else "")
    return f"""[Unit]
Description=rodeo lab player front door (HTTPS and the login)
After=network-online.target rodeo-player.service

[Service]
User={FRONT_USER}
Group={FRONT_USER}
ExecStart={PLAYER_BIN} front --config {CONFIG}
Restart=on-failure
StateDirectory={FRONT_DATA.name}
StateDirectoryMode=0700
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
{creds}
[Install]
WantedBy=multi-user.target
"""


# A lab that an older rodeo set up: ttyd and Caddy ran beside the player. The tester's
# browser trusts that Caddy's CA, so the new front door goes on with it. The caddy program
# stays, because a claim portal on the same host uses it too.
MIGRATE_SCRIPT = f"""
OLD_UNITS=/etc/systemd/system
if [ -f $OLD_UNITS/rodeo-player-caddy.service ] || [ -f $OLD_UNITS/rodeo-player-ttyd.service ]; then
  systemctl disable -q --now rodeo-player-ttyd rodeo-player-caddy 2>/dev/null || true
  if [ -d /var/lib/rodeo-player-caddy/caddy/pki ] && [ ! -e {FRONT_DATA}/pki ]; then
    install -d -m 700 {FRONT_DATA}
    cp -a /var/lib/rodeo-player-caddy/caddy/pki {FRONT_DATA}/pki
    chown -R {FRONT_USER}:{FRONT_USER} {FRONT_DATA}
  fi
  rm -rf /var/lib/rodeo-player-caddy
  rm -f $OLD_UNITS/rodeo-player-ttyd.service $OLD_UNITS/rodeo-player-caddy.service \\
    {ETC}/Caddyfile /usr/local/bin/ttyd
  userdel rodeo-player-caddy 2>/dev/null || true
fi
"""


def install_script(opts: SetupOptions, rodeo_bin: str, lab_user: str | None = None) -> str:
    """Idempotent root script: binaries, track, kubeconfig, files, units."""
    q = shlex.quote
    files = {
        str(CONFIG): json.dumps(player_config(opts), indent=2) + "\n",
        "/etc/systemd/system/rodeo-player.service": player_unit(),
        "/etc/systemd/system/rodeo-player-student.service": student_unit(opts),
        f"/etc/systemd/system/{FRONT_UNIT}": front_unit(opts),
    }
    writes = "\n".join(
        f"cat > {q(path)} <<'RODEO_PLAYER_EOF'\n{body}RODEO_PLAYER_EOF" for path, body in files.items()
    )
    port = opts.profile.port
    opening = "service=https" if port == PUBLIC_PORT else f"port={port}/tcp"
    home = f"/home/{STUDENT_USER}"
    kube = opts.profile.kubeconfig
    kube_check = (f'[ -s {PLAYER_KUBECONFIG} ] || {{ echo "{PLAYER_KUBECONFIG} missing: has rodeo up finished?" >&2; exit 2; }}'
                  if kube else "")
    kube_copy = f"""
# The kubeconfig the chapters tell the student to use (~/.rodeo/{kube}).
install -d -m 750 -o {STUDENT_USER} -g {STUDENT_GROUP} {home}/.rodeo
install -m 640 -o root -g {STUDENT_GROUP} {PLAYER_KUBECONFIG} {home}/.rodeo/{kube}
runuser -u {STUDENT_USER} -- test -r {home}/.rodeo/{kube}""" if kube else ""
    lab_key = opts.profile.student_ssh_key
    key_copy = f"""
# The lab VM key (the profile's student_ssh_key) as the student's default SSH
# key, so the assignment's bare `ssh sles@<vm>` works without naming a key.
# Never root's key: refuse if they were ever the same.
LABKEY={q(lab_key)}
if [ -f "$LABKEY" ]; then
  if [ -f /root/.ssh/id_ed25519 ] && cmp -s "$LABKEY" /root/.ssh/id_ed25519; then
    echo "the lab VM key is root's key; refusing to give it to {STUDENT_USER}" >&2; exit 3
  fi
  SG=$(id -gn {STUDENT_USER})
  install -d -m 700 -o {STUDENT_USER} -g "$SG" {home}/.ssh
  install -m 600 -o {STUDENT_USER} -g "$SG" "$LABKEY" {home}/.ssh/id_ed25519
  install -m 644 -o {STUDENT_USER} -g "$SG" "$LABKEY.pub" {home}/.ssh/id_ed25519.pub
fi
""" if lab_key else ""
    track = f"""# The track at a pinned commit, root-only: it holds the solve scripts.
command -v git >/dev/null || zypper -n -q in git-core
if [ ! -d {TRACK_DIR}/.git ]; then git init -q {TRACK_DIR}; fi
git -C {TRACK_DIR} fetch -q --depth 1 {q(opts.repo)} {q(opts.track_ref)}
git -C {TRACK_DIR} -c advice.detachedHead=false checkout -q --force FETCH_HEAD
git -C {TRACK_DIR} clean -ffdxq  # chapters that --chapters put here before
[ "$(git -C {TRACK_DIR} rev-parse HEAD)" = {q(opts.track_ref)} ]
chmod 700 {TRACK_DIR}
""" if opts.repo else f"""# The lab's own chapters, written here before this script ran: keep them, root-only.
install -d -m 700 {TRACK_DIR}
chmod 700 {TRACK_DIR}
""" if opts.chapters else f"""# No track in this profile: an empty, root-only track directory (no chapters).
rm -rf {TRACK_DIR}
install -d -m 700 {TRACK_DIR}
"""
    libvirt = f"""
# The guide drives the lab VMs with virsh: the student joins libvirt (the
# system connection). Root-equivalent on this host, which is why fleets with
# such a profile need one root key per host (per_host_ssh_key).
usermod -a -G libvirt {STUDENT_USER}
runuser -u {STUDENT_USER} -- env LIBVIRT_DEFAULT_URI=qemu:///system virsh list --all >/dev/null \\
  || {{ echo "{STUDENT_USER} cannot use virsh on qemu:///system" >&2; exit 4; }}
""" if opts.profile.student_libvirt else ""
    commands = opts.profile.student_rodeo_commands
    allowed = "|".join(commands)
    # rodeo keeps the lab's state (trust, secrets) under the invoking user's
    # home: ec2-user on a fleet host, root on a host set up as root. The
    # wrapper runs as that same user's rodeo, never as the student's.
    owner = lab_user if lab_user and lab_user != STUDENT_USER and re.match(r"^[a-z_][a-z0-9_-]{0,31}$", lab_user) else ""
    as_owner = f"export SUDO_USER={owner}" if owner else "unset SUDO_USER"
    rule = ", ".join(f"{STUDENT_ROOT_RODEO} {c}, {STUDENT_ROOT_RODEO} {c} *" for c in commands)
    sudo = f"""
# The rodeo commands the guide runs on the host, as root, and nothing else.
# sudo would set SUDO_USER to the student, and rodeo would then look for the
# lab's state, trust and secrets in the student's home: the root wrapper points
# it at the user who deployed the lab, and the student's own `rodeo` sends
# exactly these subcommands to it.
install -d -m 755 {STUDENT_RODEO_DIR} {STUDENT_RODEO_DIR}/bin
cat > "$WORK/rodeo-root" <<'__ROOT__'
#!/bin/sh
case "$1" in {allowed}) ;; *) echo "rodeo $1 is not allowed here" >&2; exit 2 ;; esac
unset SUDO_UID SUDO_GID SUDO_COMMAND
{as_owner}
exec {rodeo_bin} "$@"
__ROOT__
cat > "$WORK/rodeo" <<'__SHIM__'
#!/bin/sh
case "$1" in {allowed}) exec sudo -n {STUDENT_ROOT_RODEO} "$@" ;; esac
exec {rodeo_bin} "$@"
__SHIM__
install -m 755 "$WORK/rodeo-root" {STUDENT_ROOT_RODEO}
install -m 755 "$WORK/rodeo" {STUDENT_RODEO_DIR}/bin/rodeo
cat > {STUDENT_PROFILE_D} <<'__PROFILE__'
if [ "$(id -un)" = {STUDENT_USER} ]; then PATH={STUDENT_RODEO_DIR}/bin:$PATH; fi
__PROFILE__
chmod 644 {STUDENT_PROFILE_D}
cat > "$WORK/sudoers" <<'__SUDOERS__'
{STUDENT_USER} ALL=(root) NOPASSWD: {rule}
__SUDOERS__
visudo -cqf "$WORK/sudoers"
install -m 440 "$WORK/sudoers" {STUDENT_SUDOERS}
""" if commands else f"""rm -f {STUDENT_SUDOERS} {STUDENT_PROFILE_D}
rm -rf {STUDENT_RODEO_DIR}
"""
    vm_ips = " ".join(q(ip) for ip in opts.profile.student_vm_access)
    vm_access = f"""
# The student's own key to the lab VMs (root there), never root's key to this
# host: made once here, installed on each VM with root's key.
VMKEY={STUDENT_VM_KEY}
[ -f "$VMKEY" ] || ssh-keygen -q -t ed25519 -N '' -C {STUDENT_USER}@lab-vms -f "$VMKEY"
chmod 600 "$VMKEY"
if [ -f /root/.ssh/id_ed25519 ] && cmp -s "$VMKEY" /root/.ssh/id_ed25519; then
  echo "the student VM key is root's key" >&2; exit 3
fi
SG=$(id -gn {STUDENT_USER})
install -d -m 700 -o {STUDENT_USER} -g "$SG" {home}/.ssh
install -m 600 -o {STUDENT_USER} -g "$SG" "$VMKEY" {home}/.ssh/id_ed25519
install -m 644 -o {STUDENT_USER} -g "$SG" "$VMKEY.pub" {home}/.ssh/id_ed25519.pub
PUB=$(cat "$VMKEY.pub")
CFG={home}/.ssh/config
: > "$CFG"
for ip in {vm_ips}; do
  printf 'Host %s\\n  User root\\n  StrictHostKeyChecking accept-new\\n' "$ip" >> "$CFG"
  if timeout 30 ssh -i /root/.ssh/id_ed25519 -o BatchMode=yes -o ConnectTimeout=10 \\
       -o StrictHostKeyChecking=accept-new root@"$ip" \\
       "umask 077; mkdir -p ~/.ssh; grep -qxF '$PUB' ~/.ssh/authorized_keys 2>/dev/null || echo '$PUB' >> ~/.ssh/authorized_keys" \\
       </dev/null >/dev/null 2>&1; then
    echo "VM_ACCESS $ip ok"
  else
    echo "VM_ACCESS $ip unreachable"
  fi
done
chown {STUDENT_USER}:"$SG" "$CFG"; chmod 600 "$CFG"
""" if opts.profile.student_vm_access else ""
    return f"""set -euo pipefail
[ "$(uname -m)" = x86_64 ] || {{ echo "player setup supports x86_64 hosts only" >&2; exit 2; }}
{kube_check}
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
id {FRONT_USER} >/dev/null 2>&1 || useradd --system --user-group --home-dir {FRONT_DATA} --shell /usr/sbin/nologin {FRONT_USER}
install -d -m 700 {VAR} {STATE_DIR}
install -d -m 755 {ETC}

# The player, pinned and verified.
if ! echo "{PLAYER_SHA256}  {PLAYER_BIN}" | sha256sum -c --quiet - 2>/dev/null; then
  curl -fsSL --retry 3 -o "$WORK/player" {q(PLAYER_URL)}
  echo "{PLAYER_SHA256}  $WORK/player" | sha256sum -c --quiet -
  install -m 755 "$WORK/player" {PLAYER_BIN}
fi

{track}
getent group {STUDENT_GROUP} >/dev/null || groupadd --system {STUDENT_GROUP}
usermod -a -G {STUDENT_GROUP} {STUDENT_USER}{kube_copy}
if runuser -u {STUDENT_USER} -- test -r /root/.ssh/id_ed25519; then echo "student can read the rodeo key" >&2; exit 3; fi
{key_copy}{libvirt}{vm_access}{sudo}
{writes}
chmod 644 {CONFIG}
{MIGRATE_SCRIPT}
# Runtime + permanent, never --reload: a reload makes libvirt put its reject
# back in front of rodeo's DNAT accept and silently breaks the lab's own
# :8443/:30002 access (seen live 2026-11-25; rodeo's finalise re-asserts it).
if systemctl is-active -q firewalld; then
  firewall-cmd -q --add-{opening} && firewall-cmd -q --permanent --add-{opening}
fi
echo PLAYER_INSTALLED
"""


def start_script(opts: SetupOptions) -> str:
    """Root script: start what :func:`install_script` put there. On its own, because the
    track's own setup begins with the player and needs the variables by then."""
    q, port = shlex.quote, opts.profile.port
    return f"""set -euo pipefail
systemctl daemon-reload
UNITS="rodeo-player rodeo-player-student rodeo-player-front"
systemctl enable -q $UNITS
systemctl restart $UNITS
# Each part has to answer: one that refuses its configuration says why in the journal.
answers() {{
  for _ in $(seq 1 30); do
    curl -ksS --noproxy '*' --max-time 5 -o /dev/null "$@" 2>/dev/null && return
    sleep 1
  done
  echo "the player does not answer at ${{!#}}" >&2
  # What the parts said themselves, without systemd's lines about restarts.
  for u in $UNITS; do
    systemctl is-active -q "$u" || journalctl _SYSTEMD_UNIT="$u.service" -n 1 --no-pager -o cat >&2 || true
  done
  exit 5
}}
answers -f http://127.0.0.1:{PLAYER_PORT}/healthz
answers -f http://127.0.0.1:{STUDENT_PORT}/healthz
answers --resolve {q(opts.names["player"])}:{port}:127.0.0.1 {origin(opts.names["player"], port)}/
echo PLAYER_UP
"""


# ---------------------------------------------------------------- secrets

def _secrets_files(sudo_user: str | None) -> list[Path]:
    import pwd

    paths = []
    if sudo_user:
        try:
            paths.append(Path(pwd.getpwnam(sudo_user).pw_dir) / ".rodeo" / "secrets.yaml")
        except KeyError:
            pass
    paths.append(Path("/root/.rodeo/secrets.yaml"))
    return paths


def _last_lab(sudo_user: str | None) -> Path | None:
    """The lab ``rodeo up`` last ran (``~/.rodeo/last_lab`` of the deploying user, then root)."""
    import pwd

    homes = []
    if sudo_user:
        try:
            homes.append(Path(pwd.getpwnam(sudo_user).pw_dir))
        except KeyError:
            pass
    homes.append(Path("/root"))
    for home in homes:
        try:
            lab = Path((home / ".rodeo" / "last_lab").read_text().strip())
        except OSError:
            continue
        if lab.is_absolute() and lab.is_dir():
            return lab
    return None


def lab_secrets(sudo_user: str | None) -> dict[str, Any]:
    """What ``rodeo up`` resolved ``??keys`` from: the global secrets.yaml (the
    deploying user's over root's) and, over them, the lab's own
    ``.rodeo-secrets.yaml`` (suse-telco keeps mgmt_root_password there)."""
    import yaml

    from ..config import ConfigError, LAB_SECRETS_FILE, checked_lab_secrets
    from ..labfs import read_lab_file

    data: dict[str, Any] = {}
    for path in reversed(_secrets_files(sudo_user)):
        if path.is_file():
            data.update(yaml.safe_load(path.read_text()) or {})
    lab = _last_lab(sudo_user)
    if lab is not None:
        try:
            if checked_lab_secrets(lab) is not None:
                data.update(yaml.safe_load(read_lab_file(lab, LAB_SECRETS_FILE) or "") or {})
        except (ConfigError, OSError, yaml.YAMLError):
            pass
    return data


def lab_passwords(sudo_user: str | None, variables: dict[str, str] | None = None) -> dict[str, str]:
    """Track variables from the host's secrets.yaml (*variables*: TRACK_VAR -> secrets key;
    default: the virt-rodeo profile's)."""
    if variables is None:
        variables = load_profile().variables
    data = lab_secrets(sudo_user)
    return {var: str(data[key]) for var, key in variables.items() if data.get(key)}


def lab_credentials(sudo_user: str | None, profile: PlayerProfile) -> list[dict[str, str]]:
    """The profile's credentials with their passwords from secrets.yaml. A
    credential whose secret is missing is left out, never shown empty."""
    data = lab_secrets(sudo_user)
    return [{"label": c.label, "user": c.user, "password": str(data[c.secret])}
            for c in profile.credentials if data.get(c.secret)]


def write_credentials(creds: list[dict[str, str]], dest: Path = CREDENTIALS_FILE) -> None:
    """Root-only (0600) JSON the player reads and shows behind the lab login."""
    import os

    tmp = dest.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(creds, fh)
    os.replace(tmp, dest)
    dest.chmod(0o600)


# ---------------------------------------------------------------- run

def lab_kubeconfig(sudo_user: str | None, root_home: Path = Path("/root"),
                   name: str = "harvester-kubeconfig") -> Path:
    """The kubeconfig rodeo up wrote: the invoking user's ~/.rodeo, then root's."""
    import pwd

    homes = []
    if sudo_user:
        try:
            homes.append(Path(pwd.getpwnam(sudo_user).pw_dir))
        except KeyError:
            pass
    homes.append(root_home)
    for home in homes:
        path = home / ".rodeo" / name
        try:
            if path.is_file() and path.stat().st_size > 0:
                return path
        except OSError:  # e.g. an unreadable home: not this one
            continue
    raise RuntimeError(f"no ~/.rodeo/{name} for the invoking user or root: has rodeo up finished?")


def install_kubeconfig(src: Path, dest: Path = PLAYER_KUBECONFIG) -> None:
    import os

    data = src.read_bytes()
    fd = os.open(dest.with_suffix(".tmp"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.replace(dest.with_suffix(".tmp"), dest)
    dest.chmod(0o600)


ROOT_RODEO = Path("/root/.rodeo")


def ensure_root_kubeconfig(src: Path, dest: Path) -> bool:
    """Copy the lab kubeconfig to root's ~/.rodeo if root has none. True if copied."""
    if dest.exists() or src == dest:
        return False
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    install_kubeconfig(src, dest)
    return True


def install_tls(bundle: str, tls_dir: Path = TLS_DIR) -> None:
    """Write the pushed chain + key root-only (dir 0700, files 0600)."""
    import os

    chain, key = split_pem(bundle)
    tls_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    tls_dir.chmod(0o700)
    for name, body in (("cert", chain), ("key", key)):
        path = tls_dir / name
        tmp = tls_dir / f".{name}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(body)
        os.replace(tmp, path)
        path.chmod(0o600)


def install_local_track(lab: Path, host: str = DEFAULT_HOST) -> list[str]:
    """Put *lab*'s own chapters in place of the track directory; return the chapters.

    A lab with a story/ gets a track made from it; a folder that is a track already is
    copied, without its .git. The track holds the solve scripts, so its directory is 0700
    before anything is written to it. The old one stays when this fails.

    The lab's plan fills the deployment facts of a story's chapters; without a readable plan
    they are written as authored, because facts are the plan's job and a lab may have none.
    """
    new = TRACK_DIR.with_name(TRACK_DIR.name + ".new")
    if new.exists():
        shutil.rmtree(new)
    new.mkdir(mode=0o700, parents=True)
    if has_story(lab):
        chapters = build_track(lab, new, lab_plan(lab), host)
    else:
        try:
            shutil.copytree(lab, new, ignore=shutil.ignore_patterns(".git"), dirs_exist_ok=True,
                            ignore_dangling_symlinks=True)
        except OSError as exc:
            raise RuntimeError(f"cannot copy the track in {lab}: {exc}") from exc
        new.chmod(0o700)  # copytree gave it the mode of *lab*
        chapters = _chapters(new)
    if TRACK_DIR.exists():
        shutil.rmtree(TRACK_DIR)
    new.rename(TRACK_DIR)
    return chapters


def lab_plan(lab: Path) -> dict | None:
    """*lab*'s plan, for the chapters' deployment facts, or None when it cannot be read.

    Secrets stay out: a chapter's facts are topology, never credentials.
    """
    from ..config import ConfigError, load_config

    plan = lab / "rodeo-plan.yaml"
    if not plan.is_file():
        return None
    try:
        return load_config(str(plan), config_dir=str(lab), secrets="off")
    except (ConfigError, OSError):
        return None


def set_variables(values: dict[str, str]) -> None:
    """Give the guide the lab's variables: on stdin, so no password is in the process list."""
    res = subprocess.run([str(PLAYER_BIN), "set", "--config", str(CONFIG)], input=json.dumps(values),
                         text=True, capture_output=True, timeout=60)
    if res.returncode != 0:
        raise RuntimeError(f"the player did not take the track's variables: {res.stderr.strip()[-400:]}")


def _chapters(track_dir: Path) -> list[str]:
    """The chapters the player finds in *track_dir*, in order."""
    return sorted(d.name for d in track_dir.iterdir()
                  if CHAPTER_DIR.match(d.name) and (d / "assignment.md").is_file())


def chapter_count(track_dir: Path) -> int:
    """How many chapters the player finds in *track_dir*."""
    return len(_chapters(track_dir))


_FOUND = "RODEO_VARIABLES"


def host_variables(profile: PlayerProfile, sandbox_id: str = "") -> dict[str, str]:
    """The profile's host_variables, each read from its own machine.

    A machine's environment wins over its env_file, as in the player. RuntimeError when a
    machine or a value is not there: the guide would only show it to the student.
    """
    out: dict[str, str] = {}
    wanted: dict[str, list[str]] = {}
    for var, name in profile.host_variables.items():
        machine = profile.machine(name)
        assert machine is not None  # validate() refuses another
        if var in machine.environment:
            out[var] = machine.environment[var]
        else:
            wanted.setdefault(name, []).append(var)
    for name, keys in wanted.items():
        machine = profile.machine(name)
        assert machine is not None
        out.update(_read_env_file(name, machine, keys, sandbox_id))
    empty = [var for var in profile.host_variables if not out.get(var)]
    if empty:
        var = empty[0]
        raise RuntimeError(f"host_variables: {profile.host_variables[var]} has no value for {var}")
    return {var: out[var] for var in profile.host_variables}


def _read_env_file(name: str, machine: PlayerMachine, keys: list[str], sandbox_id: str) -> dict[str, str]:
    """The values *machine*'s env_file gives *keys*, read by bash as the player does for a script."""
    file = shlex.quote(machine.env_file)
    # What the file itself says goes nowhere: a bad line in it could hold a password.
    script = f"""export _SANDBOX_ID={shlex.quote(sandbox_id)}
[ -r {file} ] || {{ printf 'cannot read %s\\n' {file} >&2; exit 1; }}
set -a; . {file} </dev/null >/dev/null 2>&1; set +a
printf '{_FOUND}\\0'
for key in {' '.join(keys)}; do printf '%s\\0%s\\0' "$key" "${{!key-}}"; done
"""
    argv, env = ["bash", "-s"], {"PATH": os.defpath, "HOME": "/root", "LANG": "C.UTF-8"}
    if machine.scripts:
        env = None  # ssh's own
        argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "StrictHostKeyChecking=accept-new",
                machine.scripts, "bash -s"]
    try:
        res = subprocess.run(argv, input=script, text=True, capture_output=True, timeout=60, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"host_variables: cannot read them on {name}: {type(exc).__name__}") from exc
    # A login message may come first.
    _, found, values = res.stdout.partition(f"{_FOUND}\0")
    if res.returncode != 0 or not found:
        raise RuntimeError(f"host_variables: cannot read them on {name}: "
                           f"{res.stderr.strip()[-400:] or f'{machine.env_file} ends the shell'}")
    parts = values.split("\0")
    return dict(zip(parts[::2], parts[1::2]))


def _run_script(what: str, script: str, done: str) -> str:
    """What *script* prints. An error unless it got as far as printing *done*."""
    res = subprocess.run(["bash", "-c", script], text=True, capture_output=True, timeout=900)
    if res.returncode != 0 or done not in res.stdout:
        raise RuntimeError(f"player {what} failed (exit {res.returncode}): {res.stderr.strip()[-800:]}")
    return res.stdout


def run_setup(opts: SetupOptions, *, sudo_user: str | None) -> dict:
    """Do the whole install. Returns URLs and the CA path, never a password."""
    opts.validate()
    # First, because it can fail: a player that is already here then stays as it is.
    from_hosts = host_variables(opts.profile, opts.sandbox_id)
    rodeo_bin = shutil.which("rodeo") or "/usr/local/bin/rodeo"
    from . import auth

    # Before the units start: the player refuses to run without it.
    VAR.mkdir(mode=0o700, parents=True, exist_ok=True)
    if opts.chapters:
        install_local_track(Path(opts.chapters), opts.profile.lab_host)
    kube = opts.profile.kubeconfig
    if kube:
        src = lab_kubeconfig(sudo_user, name=kube)
        install_kubeconfig(src)
        # Track scripts hard-code /root/.rodeo/<kubeconfig> (the layout the
        # track was written for). On a fleet host rodeo up wrote it for the SSH
        # user, so give root the same file. Never overwrite one root already has.
        ensure_root_kubeconfig(src, ROOT_RODEO / kube)
    if opts.tls_pem:
        install_tls(opts.tls_pem)
    access = auth.ensure(AUTH_FILE)
    write_credentials(lab_credentials(sudo_user, opts.profile))
    student = subprocess.run(["bash", "-c", STUDENT_SETUP_SCRIPT], input="", text=True,
                             capture_output=True, timeout=300)
    if student.returncode != 0 or "STUDENT_OK" not in student.stdout:
        raise RuntimeError(f"student user setup failed: {student.stderr.strip()[-400:]}")
    installed = _run_script("install", install_script(opts, rodeo_bin, sudo_user), "PLAYER_INSTALLED")
    variables = {**lab_passwords(sudo_user, opts.profile.variables), **from_hosts}
    if variables:
        set_variables(variables)
    # Last: with track_scripts this also begins the track's own setup.
    _run_script("start", start_script(opts), "PLAYER_UP")
    n = opts.names
    return {
        "access_url": f"{opts.origin(n['player'])}/enter?t={access.token}",
        "player": f"{opts.origin(n['player'])}/",
        "profile": opts.profile.name,
        "uis": [{"key": ui.key, "label": ui.label, "url": f"{opts.origin(n[ui.key])}/"} for ui in opts.profile.uis],
        "ca_root": "" if opts.tls_pem else str(CA_ROOT),
        "variables_seeded": list(variables),
        "chapters": chapter_count(TRACK_DIR),
        "credentials": len(opts.profile.credentials) + len(opts.profile.credential_variables),
        "vm_access": {parts[1]: parts[2] for parts in (line.split() for line in installed.splitlines())
                      if len(parts) == 3 and parts[0] == "VM_ACCESS"},
    }
