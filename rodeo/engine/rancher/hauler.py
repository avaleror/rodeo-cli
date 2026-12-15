"""Hauler store population — airgap artifacts for EIB image builds."""
from __future__ import annotations

import re
from typing import Generator

from ...shellquote import heredoc, q
from ..runner import DeployEvent, LogLine


# The elemental RPMs come from a rolling OBS dev channel: each rebuild bumps the
# release (slfo.1.2.8 -> slfo.1.2.9) and removes the old file, so a pinned URL
# 404s sooner or later. fetch_rpm tries the pinned URL, then the newest build of
# the same package in the same directory listing.
FETCH_RPM_FN = (
    "fetch_rpm() {\n"
    '  curl -fsSL --retry 3 --retry-delay 5 -o "$2" "$1" && return 0\n'
    '  local dir="${1%/*}/" name\n'
    '  name=$(curl -fsSL --retry 3 --retry-delay 5 "$dir" | grep -o "$3-[0-9][^\\"<>/ ]*\\.x86_64\\.rpm"'
    " | sort -uV | tail -1 || true)\n"
    '  [ -n "$name" ] || { echo "no $3 rpm in $dir" >&2; return 1; }\n'
    '  echo "$3: the pinned rpm is gone upstream, using $name"\n'
    '  curl -fsSL --retry 5 --retry-delay 10 --retry-all-errors -o "$2" "$dir$name"\n'
    "}\n"
)


def rpm_package(url: str) -> str:
    """``.../elemental-register-1.8.0~dev-slfo.1.2.8.x86_64.rpm`` -> ``elemental-register``."""
    m = re.match(r"^([A-Za-z0-9_.+-]+?)-\d", url.rsplit("/", 1)[-1])
    return m.group(1) if m else ""


class HaulerMixin:
    """Populate the Hauler OCI registry + fileserver on the eib VM."""

    def _populate_hauler(self) -> Generator[DeployEvent, None, bool]:
        """Populate the Hauler store on the eib VM with SUSE Edge artifacts.

        Runs after all Rancher/Elemental artifacts are fully downloaded so internet
        bandwidth is free. Downloads into /var/lib/hauler on the eib VM, then
        enables and starts the Hauler OCI registry (port 5000) and fileserver
        (port 8080) so participants can build EIB images fully offline.

        Also pre-stages the EIB image definition template at /home/eib-config/ with
        a placeholder for the MachineRegistration URL that participants fill in.
        """
        prefix = self.elemental_reg_prefix
        reg_name = f"{prefix}-reg-1"
        # Fixed lowercase names (self.iso_fname/raw_fname_dl/raw_fname, set once in
        # RancherPhase.__init__ and shared with content.py) — hauler's `store add
        # file` reference-name parser rejects uppercase, and openSUSE's filenames
        # ("openSUSE-Leap-Micro...") are uppercase.
        iso_fname = self.iso_fname
        raw_fname_dl = self.raw_fname_dl
        # openSUSE ships the raw appliance .xz-compressed; EIB needs a plain .raw
        # baseImage, so it gets decompressed after staging (see the curl/xz block
        # below). self.raw_fname (used in content.py) is the name EIB
        # definitions actually reference.
        raw_decompress_cmd = f"xz -d -f {q('/home/eib-config/base-images/' + raw_fname_dl)}\n"

        # Written inside two nested quoted heredocs (K3S_REG, then EOF).
        mirror_host = heredoc(heredoc(str(self.eib_ip), "K3S_REG"), "EOF")
        script = (
            "set -euo pipefail\n"
            + FETCH_RPM_FN
            + "STORE=/var/lib/hauler\n"
            "HAULER=/usr/local/bin/hauler\n\n"
            # Mirror the EIB container image into Hauler so participants can run
            # EIB without internet access from the eib VM.
            f"$HAULER store add image {q(self.eib_image)} --store $STORE\n"
            # Elemental register agent — EIB embeds this into the edge node image
            # so nodes can phone home to the Elemental Operator on first boot.
            # There is no standalone "elemental-register" image at registry.suse.com
            # (confirmed live: NAME_UNKNOWN) — the register binary ships inside the
            # elemental-operator image itself, same tag as the operator Deployment
            # (confirmed live: registry.suse.com/rancher/elemental-operator:1.9.0
            # pulls fine; this is the exact image already deployed by the elemental
            # phase's own Helm install a few steps earlier).
            f"$HAULER store add image {q(f'registry.suse.com/rancher/elemental-operator:{self.elemental_op_version}')} --store $STORE\n"
            # Demo app image (Fleet-deployed to edge clusters, from cfg["alien_geeko"]["image"]);
            # edge nodes pull from Hauler via k3s registry mirror (docker.io → eib:5000).
            f"$HAULER store add image {q(self.alien_geeko_image)} --store $STORE\n"
            # Leap Micro 6.2 SelfInstall ISO — EIB base for Elemental ISO builds (edge1/edge2).
            # Download via curl, not hauler's own HTTP client: opensuse.org's
            # redirector picks a rotating mirror, and at least one observed mirror
            # (pkg.adfinis-on-exoscale.ch) fails hauler's Go TLS client outright
            # ("tls: protocol version not supported") — curl (used everywhere else
            # in this codebase for large downloads) negotiates it fine. Then add the
            # already-downloaded local file with an explicit lowercase --name.
            f'curl -4 --http1.1 -fsSL --retry 5 --retry-delay 10 --retry-all-errors '
            f'-o "/tmp/{iso_fname}" {q(self.leap_micro_iso_url)}\n'
            f'$HAULER store add file "/tmp/{iso_fname}" --name "{iso_fname}" --store $STORE\n'
            f'rm -f "/tmp/{iso_fname}"\n'
            # Leap Micro 6.2 Default RAW (.xz) — EIB base for standalone K3s/RKE2 builds (edge3/edge4)
            f'curl -4 --http1.1 -fsSL --retry 5 --retry-delay 10 --retry-all-errors '
            f'-o "/tmp/{raw_fname_dl}" {q(self.leap_micro_raw_url)}\n'
            f'$HAULER store add file "/tmp/{raw_fname_dl}" --name "{raw_fname_dl}" --store $STORE\n'
            f'rm -f "/tmp/{raw_fname_dl}"\n'
            # elemental-register/elemental-system-agent RPMs — side-loaded into
            # Elemental builds (edge1/edge2) so they need no SUSE Customer Center
            # registration code. Fixed lowercase local names, decoupled from the
            # upstream dev channel's exact (and possibly changing) filename.
            f'fetch_rpm {q(self.elemental_register_rpm_url)} /tmp/elemental-register.rpm '
            f'{q(rpm_package(self.elemental_register_rpm_url) or "elemental-register")}\n'
            f'$HAULER store add file "/tmp/elemental-register.rpm" --name "elemental-register.rpm" --store $STORE\n'
            f'rm -f "/tmp/elemental-register.rpm"\n'
            f'fetch_rpm {q(self.elemental_system_agent_rpm_url)} /tmp/elemental-system-agent.rpm '
            f'{q(rpm_package(self.elemental_system_agent_rpm_url) or "elemental-system-agent")}\n'
            f'$HAULER store add file "/tmp/elemental-system-agent.rpm" --name "elemental-system-agent.rpm" --store $STORE\n'
            f'rm -f "/tmp/elemental-system-agent.rpm"\n\n'
            # Enable and start Hauler services (service units written by cloud-init)
            "systemctl daemon-reload\n"
            "systemctl enable --now hauler-registry.service hauler-fileserver.service\n\n"
            # enable --now returns once systemd has forked the unit, not once the
            # fileserver is actually bound and listening — curling immediately here
            # raced the startup and failed "Could not connect to server". Poll until
            # it answers (fileserver has no dedicated health path; a bare GET 404
            # still proves the socket is up) before staging the base images below.
            "for i in $(seq 1 30); do\n"
            '  curl -sS -o /dev/null "http://localhost:8080/" 2>/dev/null && break\n'
            "  sleep 1\n"
            "done\n\n"
            # Stage Leap Micro base images from Hauler fileserver into eib-config/base-images
            # so participants can reference them by filename in EIB definition files without
            # needing internet. The ISO is for Elemental builds; the RAW is for standalone builds.
            "mkdir -p /home/eib-config/scripts /home/eib-config/base-images "
            "/home/eib-config/rpms /home/eib-output\n"
            f'curl -fsSL "http://localhost:8080/{iso_fname}" -o "/home/eib-config/base-images/{iso_fname}"\n'
            f'curl -fsSL "http://localhost:8080/{raw_fname_dl}" -o "/home/eib-config/base-images/{raw_fname_dl}"\n'
            f"{raw_decompress_cmd}\n"
            f'curl -fsSL "http://localhost:8080/elemental-register.rpm" -o "/home/eib-config/rpms/elemental-register.rpm"\n'
            f'curl -fsSL "http://localhost:8080/elemental-system-agent.rpm" -o "/home/eib-config/rpms/elemental-system-agent.rpm"\n'
            # Registry mirror script — runs as a combustion script on first boot to
            # write registries.yaml so ALL container pulls (docker.io,
            # registry.suse.com, ghcr.io) go through the Hauler registry,
            # keeping edge nodes fully airgapped. Writes both paths: K3s reads
            # /etc/rancher/k3s/, RKE2 (edge3) reads /etc/rancher/rke2/ — the
            # k3s-only version silently left the RKE2 node without the mirror.
            f"cat > /home/eib-config/scripts/99-k3s-registries.sh << 'K3S_REG'\n"
            "#!/bin/bash\n"
            "set -euo pipefail\n"
            "for d in /etc/rancher/k3s /etc/rancher/rke2; do\n"
            "mkdir -p \"$d\"\n"
            "cat > \"$d/registries.yaml\" << 'EOF'\n"
            "mirrors:\n"
            '  "docker.io":\n'
            "    endpoint:\n"
            f'      - "http://{mirror_host}:5000"\n'
            '  "registry.suse.com":\n'
            "    endpoint:\n"
            f'      - "http://{mirror_host}:5000"\n'
            '  "ghcr.io":\n'
            "    endpoint:\n"
            f'      - "http://{mirror_host}:5000"\n'
            "EOF\n"
            "done\n"
            "K3S_REG\n"
            "chmod +x /home/eib-config/scripts/99-k3s-registries.sh\n\n"
        )
        yield LogLine(
            f"Populating Hauler store on eib VM ({self.eib_ip}) "
            "with SUSE Edge artifacts (may take 15-30 min)..."
        )
        if not (yield from self._wait_eib_ssh()):
            self.error = f"eib VM SSH not reachable after {self.SSH_TIMEOUT // 60} min"
            yield LogLine(f"  ✗ {self.error}")
            return False
        r = self._eib_ssh_script(script, timeout=2400)
        for line in (r.stdout + r.stderr).splitlines():
            if line.strip():
                yield LogLine(f"  {line}")
        if r.returncode != 0:
            self.error = "Hauler store population failed"
            yield LogLine(f"  ✗ {self.error}")
            return False
        yield LogLine(
            "  Hauler store populated. Registry: "
            f"http://{self.eib_ip}:5000  Fileserver: http://{self.eib_ip}:8080"
        )
        yield LogLine(
            "  Elemental register/system-agent RPMs staged (side-loaded, no SCC "
            "registration code needed): /home/eib-config/rpms/\n"
            f"  Set registration URL: kubectl get machineregistration {reg_name} "
            f"-n fleet-default -o jsonpath='{{{{.status.registrationURL}}}}'"
        )
        return True
