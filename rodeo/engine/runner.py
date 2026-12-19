"""Deploy pipeline runner — single source of truth for all phase execution."""
from __future__ import annotations

import atexit
import hashlib
import json
import logging
import os
import signal
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import yaml

from ..config import ConfigError, provisioner
from ..inventory import harvester_vm_names
from ..ssh import ssh_opts
from ..state import (
    is_phase_done,
    load_state,
    mark_phase_done,
    mark_phase_failed,
    reset_from,
    save_state,
)

logger = logging.getLogger(__name__)

# VM flavors of Rancher-provisioned downstream cluster nodes (rancher profiles).
DOWNSTREAM_FLAVORS = ("k3s-node", "rke2-node")


# ---------- Ansible extra-vars (unsafe strings) ----------
#
# Ansible templates variable values when it uses them, as root on the
# controller. A plan string such as "{{ lookup('pipe', 'id') }}" (kept literal
# through rodeo's own render with {% raw %}) would run there with no trust
# prompt. Every string in the vars file is therefore tagged `!unsafe`, which
# tells Ansible to use the value as data and never template it. No key is
# exempt: no rodeo-built value relies on Ansible templating it.

class _AnsibleUnsafe(str):
    """A str that dumps as Ansible's `!unsafe` scalar."""


class _UnsafeVarsDumper(yaml.Dumper):
    pass


_UnsafeVarsDumper.add_representer(
    _AnsibleUnsafe,
    lambda dumper, data: dumper.represent_scalar("!unsafe", str(data)),
)


def _mark_unsafe(obj):
    """Return a copy of obj with every non-empty string tagged `!unsafe` (keys stay plain)."""
    if isinstance(obj, dict):
        return {k: _mark_unsafe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_mark_unsafe(v) for v in obj]
    # Empty strings stay plain: nothing to template, and Ansible reads an
    # empty `!unsafe ''` scalar back as null instead of "".
    if isinstance(obj, str) and obj:
        return _AnsibleUnsafe(obj)
    return obj


def dump_ansible_vars(data: dict, stream) -> None:
    """Write data as an Ansible extra-vars YAML file with every string `!unsafe`."""
    yaml.dump(_mark_unsafe(data), stream, Dumper=_UnsafeVarsDumper, default_flow_style=False)


class _UnsafeVarsLoader(yaml.SafeLoader):
    pass


_UnsafeVarsLoader.add_constructor(
    "!unsafe", lambda loader, node: loader.construct_scalar(node)
)


def load_vars_file(path: Path | str) -> dict:
    """Read a vars file written by dump_ansible_vars back into plain Python values."""
    return yaml.load(Path(path).read_text(), Loader=_UnsafeVarsLoader)


# ---------- Networking helpers ----------

def _detect_ext_iface() -> str:
    """Return the interface that holds the default route (the external NIC)."""
    try:
        r = subprocess.run(
            ["ip", "route", "show", "default"],
            capture_output=True, text=True, timeout=5,
        )
        for line in r.stdout.splitlines():
            parts = line.split()
            if "dev" in parts:
                return parts[parts.index("dev") + 1]
    except Exception:
        pass
    return "eth0"


# ---------- Events ----------

@dataclass
class DeployEvent:
    pass


@dataclass
class PhaseStarted(DeployEvent):
    phase: str


@dataclass
class PhaseSkipped(DeployEvent):
    phase: str
    reason: str = ""  # "done" | "before_start"


@dataclass
class PhaseDone(DeployEvent):
    phase: str
    elapsed: float


@dataclass
class PhaseFailed(DeployEvent):
    phase: str
    rc: int
    message: str = ""


@dataclass
class LogLine(DeployEvent):
    line: str


@dataclass
class ProgressUpdate(DeployEvent):
    step: str
    elapsed: float
    total: float
    detail: str = ""


@dataclass
class DeployComplete(DeployEvent):
    pass


# Known Harvester ISO checksums (releases.rancher.com). A plan that will
# download a Harvester ISO must hit this map, or set versions.harvester_iso_checksum.
# An unknown version is a hard failure, not an unverified download.
_HARVESTER_ISO_CHECKSUMS = {
    "1.8.2": "sha512:3f53f3a38b6496b86e8f23912999bb32ac7d93caba5b1245598390145dae369fd1dd54fff0fbc8839b13ebae8be295695bbf33356920a979b684ea75e5d18625",
    "1.8.1": "sha512:b1950e7d0543b813711e1b5006eafe1bb042cc3625449180a987a21d31bc70de9111df270b7911fafbfbd53a86b834f7f8f3fbfcd2ad81ee86fa2d9f1bd8a5a0",
    "1.8.0": "sha512:dcbe2b2ba47e1f15854eb054f0cf5a5efe711db7aa86c4a4e50410e0f12aa5481085f99b85e62e89ddb53b95b61dc859b8568152f986be7d4168fd6b8ead026a",
}


# ---------- Runner ----------

# Folders rodeo itself keeps in a lab dir; stream_apply never treats them as
# per-host manifest dirs (unless a VM really has that name).
_LAB_DIRS = frozenset(
    {"story", "custom", "certs", "manifests", "checks", "guide", "scripts", "bake"}
)


# Kinds the apply phase never deletes when they leave a node's folder (#460):
# deleting them would take everything inside with them.
_PRUNE_KEEP_KINDS = frozenset({"Namespace", "CustomResourceDefinition"})

# kubectl's answer when an object's kind is gone from the cluster (its CRD was
# uninstalled): nothing is left to delete, so the object counts as gone.
_KIND_GONE = ("no matches for kind", "the server doesn't have a resource type")


def _kubectl_remote(kubectl: str) -> str:
    """The remote command for the apply phase: *kubectl* under sudo with the node's kubeconfig.

    Harvester nodes SSH in as the non-root `rancher` user, but the RKE2
    kubeconfig (/etc/rancher/rke2/rke2.yaml) is root-only (0600), so a plain
    `kubectl apply` fails with "permission denied". Run kubectl under sudo with
    whichever kubeconfig exists (RKE2 on Harvester, K3s on the Rancher node) and
    the rke2/k3s bin dirs on PATH: works on any node regardless of the login user.
    K3s links kubectl into /usr/local/bin, which sudo's secure_path leaves out on Leap 16.
    """
    return (
        "sudo bash -c '"
        "for f in /etc/rancher/rke2/rke2.yaml /etc/rancher/k3s/k3s.yaml; do "
        "[ -f \"$f\" ] && export KUBECONFIG=\"$f\" && break; done; "
        "export PATH=\"$PATH:/usr/local/bin:/var/lib/rancher/rke2/bin:/var/lib/rancher/k3s/bin\"; "
        f"{kubectl}"
        "'"
    )


def _manifest_objects(data: bytes) -> list[dict]:
    """The ids (apiVersion, kind, namespace, name) of the objects in a manifest file."""
    out = []
    for doc in yaml.safe_load_all(data):
        if not isinstance(doc, dict):
            continue
        meta = doc.get("metadata") or {}
        if not (doc.get("apiVersion") and doc.get("kind") and meta.get("name")):
            continue
        out.append({"apiVersion": str(doc["apiVersion"]), "kind": str(doc["kind"]),
                    "namespace": str(meta.get("namespace") or ""), "name": str(meta["name"])})
    return out


def _object_id(obj: dict) -> tuple:
    """The key that tells whether two recorded objects are the same live object.

    The API server serves one object under every version of its group, so the
    version is left out (autoscaling/v1 and autoscaling/v2 are one HPA), and a
    missing namespace means `default`. Without this, bumping an apiVersion or
    writing `namespace: default` out made the old id look stale and the prune
    deleted the object it had just applied.
    """
    api = str(obj.get("apiVersion") or "")
    group = api.rsplit("/", 1)[0] if "/" in api else ""
    namespace = obj.get("namespace") or ""
    if namespace == "default":
        namespace = ""
    return (group, obj.get("kind"), namespace, obj.get("name"))


def _kubectl_delete(ssh_argv: list[str], docs: list[dict]) -> tuple[bool, str]:
    """Delete *docs* (minimal manifests) on the node; return (ok, kubectl output)."""
    try:
        r = subprocess.run(
            [*ssh_argv, _kubectl_remote("kubectl delete --ignore-not-found --wait=false -f -")],
            input=yaml.safe_dump_all(docs, sort_keys=False),
            capture_output=True, text=True, timeout=120,
        )
    except subprocess.TimeoutExpired:
        return False, "timed out after 120 s"
    return r.returncode == 0, r.stdout + r.stderr


def keep_autostart(stack: dict, uri: str) -> None:
    """Keep autostart on for VMs whose domain already has it (#399).

    The lab stack leaves `autostart` out, so lever apply would switch it off on every
    pass and only `finalise` turns it back on. A re-run of the vms phase on a finished
    lab that stops before `finalise` would then leave the lab down after a host reboot.
    A new domain still starts with autostart off until `finalise`."""
    from ..lever.identity import resolve
    from .libvirt import LibvirtDriver

    names = resolve(stack)
    todo = {names[vm["name"]]["domain"]: vm for vm in stack.get("vms", []) if "autostart" not in vm}
    if not todo:
        return
    try:
        with LibvirtDriver(uri) as lv:
            infos = lv.list_vms(list(todo))
    except Exception:  # can't read the flags: lever's default stands, as before #399
        return
    for info in infos:
        if info.autostart:
            todo[info.name]["autostart"] = True


class DeployRunner:
    """Run the deploy pipeline and stream typed events.

    Usage:
        runner = DeployRunner(cfg, root)
        for event in runner.run():
            ... handle event ...
    """

    def __init__(
        self,
        cfg: dict,
        root: Path,
        from_phase: str | None = None,
        install_collections: bool = True,
        force: bool = False,
        include_guarded: bool = False,
        ansible_verbose: int = 0,
        reconcile: bool = True,
    ) -> None:
        self.cfg = cfg
        self.root = root
        self.from_phase = from_phase
        self.install_collections = install_collections
        self.force = force
        self.include_guarded = include_guarded
        self.ansible_verbose = ansible_verbose
        self.reconcile = reconcile
        self._plan_name = cfg.get("name", "default")
        self._proc: subprocess.Popen | None = None
        self._last_rc: int = 0
        self.stop = threading.Event()
        self._background_rancher = None  # set by stream_cluster when setup ran in background

    def terminate(self) -> None:
        """Stop the pipeline: signal poll loops and SIGTERM the subprocess group."""
        self.stop.set()
        if self._proc and self._proc.poll() is None:
            try:
                os.killpg(os.getpgid(self._proc.pid), signal.SIGTERM)
            except (ProcessLookupError, OSError):
                self._proc.terminate()

    def _sleep(self, seconds: float) -> bool:
        """Sleep, but wake early on cancellation. Returns True if cancelled."""
        return self.stop.wait(seconds)

    def run(self) -> Iterator[DeployEvent]:
        """Yield deploy events for all phases. Stops after first failure.

        Each event also goes, redacted, to the registered event sinks
        (:mod:`rodeo.hooks`). With no sink registered this is a plain pass-through.
        """
        from ..hooks import emit_event, event_record, event_sinks

        sinks = event_sinks()
        if not sinks:
            yield from self._run_events()
            return
        from ..config import lab_dir_of
        from ..redact import Redactor

        redact = Redactor(self.cfg)
        lab = lab_dir_of(self.cfg)
        phase: str | None = None
        for event in self._run_events():
            if isinstance(event, PhaseStarted):
                phase = event.phase
            try:
                record = event_record(event, lab=lab, phase=phase, redact=redact)
            except Exception as exc:  # building a record never fails the deploy
                logger.warning("event record failed: %s", exc)
            else:
                emit_event(record, sinks)
            yield event

    def _run_events(self) -> Iterator[DeployEvent]:
        """The pipeline itself: every event, unredacted, for run() to yield."""
        from ..profiles import get_profile
        profile = get_profile(self.cfg.get("type", "suse-virt"))

        if self.from_phase:
            profile.check_phase(self.from_phase)
            reset_from(self.from_phase, self._plan_name, profile.phases)

        start_idx = (
            profile.phases.index(self.from_phase)
            if self.from_phase and self.from_phase in profile.phases
            else 0
        )

        # Drift reconcile is the default. Memory/vcpu/DHCP-host mismatch clears
        # the vms phase cache so deploy re-enters it instead of skipping.
        # --no-reconcile keeps phase-cache-only behaviour.
        # A lever lab follows lever's plan (the one `rodeo plan --diff` shows), which
        # also sees VMs added or removed; when that plan cannot be read it falls back
        # to the memory/vCPU/DHCP check below, never resetting on a guess.
        lever_handled = False
        if (self.reconcile and not self.force and "vms" in profile.phases
                and provisioner(self.cfg) == "lever"):
            from ..commands.plan_cmd import diff_rows
            from ..drift import lever_reconcile_reset

            rows, note = diff_rows(self.cfg, profile)
            if note is None:
                lever_handled = True
                for r in rows:
                    if r["state"] in ("create", "delete", "update", "drift"):
                        detail = f" ({'; '.join(r['diff'])})" if r.get("diff") else ""
                        yield LogLine(f"  {r['op']} drift: {r['kind']} {r['name']}{detail}")
                reset = lever_reconcile_reset(rows, self._plan_name, profile.phases)
                if reset == ["vms"]:
                    yield LogLine(
                        "  ⚠  --reconcile: resetting only 'vms' (VM changed). A running VM "
                        "takes its new size at its next reboot."
                    )
                elif reset:
                    yield LogLine(
                        "  ⚠  --reconcile: resetting from 'vms' onwards: "
                        f"{', '.join(reset)} (VM added or removed)."
                    )
                if reset:
                    start_idx = min(start_idx, profile.phases.index("vms"))
        if self.reconcile and not self.force and "vms" in profile.phases and not lever_handled:
            from ..drift import collect_drift, reconcile_reset

            report = collect_drift(self.cfg)
            if "vms" in report.phases_affected:
                for line in report.resource_change_lines():
                    yield LogLine(f"  ~ drift: {line}")
                reset = reconcile_reset(report, self._plan_name, profile.phases)
                scope = (
                    "resetting only 'vms' (memory/vCPU drift)"
                    if reset == ["vms"]
                    else f"resetting from 'vms' onwards: {', '.join(reset)} (DHCP drift)"
                )
                yield LogLine(
                    f"  ⚠  --reconcile: {scope}. "
                    "Running domains may still need `rodeo clean` + redeploy to apply "
                    "memory/vCPU (libvirt redefine alone is not enough); DHCP host "
                    "redefine also requires VMs stopped."
                )
                start_idx = min(start_idx, profile.phases.index("vms"))

        # Install Ansible collections if any ansible phase will run
        first_ansible = next(
            (i for i, p in enumerate(profile.phases) if p in profile.ansible_phases),
            len(profile.phases),
        )
        if self.install_collections and start_idx <= first_ansible:
            from ..galaxy_collections import ensure_collections

            req_file = self.root / "ansible" / "requirements.yml"
            if req_file.exists():
                ran, result = ensure_collections(req_file)
                if not ran:
                    yield LogLine("  ✓  Ansible collections up to date")
                else:
                    yield LogLine("Installing Ansible collections...")
                    if result is not None and result.returncode != 0:
                        yield LogLine(f"  ✗  ansible-galaxy failed: {result.stderr.strip()}")
                        yield PhaseFailed("setup", result.returncode, "collection install failed")
                        return
                    yield LogLine("  ✓  collections installed")

        vars_file = self._write_vars_file()

        guard_active = (
            self.cfg.get("deployment_target", "baremetal") == "instruqt"
            and not self.include_guarded
        )

        for idx, phase in enumerate(profile.phases):
            if idx < start_idx:
                yield PhaseSkipped(phase, "before_start")
                continue
            key = profile.phase_key(phase, self.cfg)
            if phase == "vms" and provisioner(self.cfg) == "lever":
                # A lab moved to lever runs vms again; ansible labs keep their key.
                key = f"{key}|lever" if key else "lever"
            if not self.force and is_phase_done(phase, self._plan_name, key):
                yield PhaseSkipped(phase, "done")
                continue
            if guard_active and phase in profile.guarded_phases:
                yield LogLine(
                    f"  ⚠  {phase} skipped: deployment_target is 'instruqt' and this "
                    "phase breaks Instruqt image save. Run with --finalise after the "
                    "image snapshot, or set deployment_target: baremetal."
                )
                yield PhaseSkipped(phase, "instruqt")
                continue
            if self.stop.is_set():
                mark_phase_failed(phase, "cancelled", self._plan_name)
                yield PhaseFailed(phase, 130, "cancelled")
                return

            yield PhaseStarted(phase)
            t0 = time.monotonic()

            try:
                yield from self._tee_phase(profile.run_phase(phase, self, vars_file))
            except Exception as exc:
                self._last_rc = 1
                yield LogLine(f"  ✗  {phase}: unexpected error: {exc}")

            elapsed = time.monotonic() - t0
            ok = self._last_rc == 0

            if ok:
                if phase not in getattr(profile, "no_cache_phases", frozenset()):
                    mark_phase_done(phase, self._plan_name, key)
                yield PhaseDone(phase, elapsed)
                if phase == "vms":
                    yield from self._write_lab_inventory()
            else:
                mark_phase_failed(phase, f"{phase} exited {self._last_rc}", self._plan_name)
                yield PhaseFailed(phase, self._last_rc, f"{phase} failed")
                return

        if "vms" in profile.phases:
            yield from self._write_lab_inventory()
        yield DeployComplete()

    def stream_lever_vms(self, profile, vars_file: Path) -> Iterator[DeployEvent]:
        """The vms phase with provisioner: lever. Ansible's vms role prepares images,
        seeds and DNS (lever_provisioned skips its pool, network and VM tasks), then
        lever apply creates the lab's networks, disks and VMs."""
        yield LogLine("vms: provisioner lever")
        yield from self.stream_ansible("vms", vars_file, {"lever_provisioned": True})
        if self._last_rc != 0:
            return
        from .. import lab_inventory
        from ..lever.apply import apply
        from ..lever.backend import LibvirtBackend
        from ..lever.schema import check_stack
        from ..lever.writer import LibvirtWriter

        uri = self.cfg.get("libvirt", {}).get("uri", "qemu:///system")
        try:
            stack = check_stack(profile.lever_stack(self.cfg, lab_inventory.stack_id(self._plan_name)))
            keep_autostart(stack, uri)
            report = apply(stack, LibvirtBackend(uri), LibvirtWriter(uri))
        except Exception as exc:
            self._last_rc = 1
            yield LogLine(f"  ✗  lever apply: {type(exc).__name__}: {exc}")
            return
        for row in report["actions"]:
            yield LogLine(f"  lever: {row['action']} {row['kind']} {row['name']}")
        if not report["actions"]:
            yield LogLine("  lever: nothing to change")
        for name in report["reboot_needed"]:
            yield LogLine(f"  ⚠  {name}: config changed, takes effect at its next reboot")
        for name in report["restart_needed"]:
            yield LogLine(f"  ⚠  network {name}: config changed, takes effect at its next restart")
        self._last_rc = 0

    def _write_lab_inventory(self) -> Iterator[DeployEvent]:
        """Write the lab's lever inventory (lever phase 2). Nothing reads it yet, so a
        failure is a warning and never fails the deploy."""
        from .. import lab_inventory

        try:
            path = lab_inventory.write_from_libvirt(self.cfg)
        except Exception as exc:
            yield LogLine(f"  ⚠  lever inventory not written: {type(exc).__name__}: {exc}")
            return
        yield LogLine(f"  lever inventory: {path}")

    # ---------- Subprocess helpers ----------

    @property
    def _log_file(self) -> Path:
        from ..paths import rodeo_logs_dir

        log_dir = rodeo_logs_dir()
        log_dir.mkdir(parents=True, exist_ok=True)
        return log_dir / f"{self._plan_name}.log"

    def _stream_subprocess(
        self, cmd: list[str], env: dict | None = None
    ) -> Iterator[DeployEvent]:
        """Launch a subprocess, stream stdout as LogLine events, set _last_rc."""
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            bufsize=1,
            env=env,
            start_new_session=True,
        )
        with open(self._log_file, "a", errors="replace") as lf:
            lf.write(f"\n--- {' '.join(cmd)} ---\n")
            for raw in self._proc.stdout:  # type: ignore[union-attr]
                lf.write(raw)
                yield LogLine(raw.rstrip())
        self._proc.wait()
        self._last_rc = self._proc.returncode
        self._proc = None

    def _tee_phase(self, events: Iterator[DeployEvent]) -> Iterator[DeployEvent]:
        """Yield events from a Python phase and mirror LogLine text to the log file."""
        with open(self._log_file, "a", errors="replace") as lf:
            for event in events:
                if isinstance(event, LogLine):
                    lf.write(event.line + "\n")
                yield event

    # ---------- Phase runners (public API for profiles) ----------

    def stream_ansible(self, tags: str, vars_file: Path,
                       extra_vars: dict | None = None) -> Iterator[DeployEvent]:
        inventory = self.root / self.cfg["ansible"]["inventory"]
        playbook = self.root / "ansible" / "playbook.yml"
        cmd = [
            "ansible-playbook",
            "-i", str(inventory),
            str(playbook),
            "--tags", tags,
            "-e", f"@{vars_file}",
        ]
        if extra_vars:
            cmd += ["-e", json.dumps(extra_vars)]
        if self.ansible_verbose > 0:
            cmd.append("-" + "v" * min(self.ansible_verbose, 4))
        yield from self._stream_subprocess(cmd)

    def _start_firewalld(self) -> Iterator[DeployEvent]:
        """Unmask, start, and target-aware configure firewalld.

        kvm_host masks firewalld during the Ansible phase to protect Instruqt's
        external NIC from zone reassignment. This method unmaskes it, starts it,
        and applies target-specific hardening before the first DNAT'd packet arrives.
        """
        target = self.cfg.get("deployment_target", "baremetal")
        yield LogLine(f"Starting firewalld (target: {target})...")
        subprocess.run(["systemctl", "unmask", "firewalld"], capture_output=True)
        subprocess.run(["systemctl", "enable", "firewalld"], capture_output=True)
        subprocess.run(["systemctl", "start", "firewalld"], capture_output=True)

        if target == "instruqt":
            # On Instruqt (GCP), cloud-init doesn't assign a firewalld zone to the
            # external NIC. Without an explicit assignment the NIC falls into the
            # default zone (usually public), but we pin it to be safe — the DNAT
            # port_forward rules are in the public zone and only apply to interfaces
            # that are in it.
            ext = _detect_ext_iface()
            yield LogLine(f"  Instruqt: pinning {ext} to public zone...")
            subprocess.run(
                ["firewall-cmd", "--zone=public", f"--change-interface={ext}", "--permanent"],
                capture_output=True,
            )
            # Instruqt agent (Terminal / Editor tabs, lifecycle scripts). Required on
            # custom hostimages; without these, a cold boot after Save sticks on
            # "Please Wait" even though SSH may still work via other paths.
            # Permanent rules are also staged in kvm_host/tasks/firewall.yml; re-assert
            # here so cluster/boot/finalise heal older images that re-run this path.
            yield LogLine("  Instruqt: allowing agent ports 15778/15779...")
            for port in ("15778", "15779"):
                subprocess.run(
                    ["firewall-cmd", "--zone=public", f"--add-port={port}/tcp", "--permanent"],
                    capture_output=True,
                )

        r = subprocess.run(["firewall-cmd", "--reload"], capture_output=True, text=True)
        if r.returncode != 0:
            yield LogLine(f"  ⚠  firewall-cmd reload: {r.stderr.strip()}")

        # Re-trigger the libvirt hook so `ct status dnat accept` lands in guest_input
        # now that firewalld's DNAT rules are actually active. The hook also fires on
        # VM plug-in events, but this covers the gap between firewalld start and the
        # first VM boot.
        hook = Path("/etc/libvirt/hooks/network")
        if hook.exists():
            subprocess.run([str(hook), "default", "started"], capture_output=True)

        if target == "instruqt":
            net = self.cfg.get("network", {})
            ui_port = net.get("harvester_ui_port", 8443)
            rport = net.get("rancher_nodeport", 30002)
            yield LogLine(
                f"  Instruqt: host ports {ui_port} (Harvester) and {rport} (Rancher) "
                "are forwarded. Make sure both are declared as services in the "
                "Instruqt track configuration so GCP opens them."
            )

    def stream_cluster(self) -> Iterator[DeployEvent]:
        yield from self._start_firewalld()

        from .cluster import ClusterPhase
        phase = ClusterPhase(self.cfg, stop=self.stop)
        yield from phase.stream()
        self._last_rc = 0 if phase.success else 1
        if phase.error:
            yield LogLine(f"  ✗  cluster: {phase.error}")
        # Pass the background RancherPhase to stream_rancher if setup completed.
        if phase._background_rancher is not None and phase._background_rancher.setup_done:
            self._background_rancher = phase._background_rancher

    def stream_boot(self) -> Iterator[DeployEvent]:
        """Bring up host network + start the lab VMs (for non-Harvester profiles).

        The suse-virt pipeline starts VMs inside ClusterPhase (which also waits on the
        Harvester VIP, etcd join, and nodes Ready). Profiles without a Harvester cluster
        (e.g. rancher, suse-edge) use this lighter step instead: start firewalld,
        activate the libvirt network, and boot the defined VMs so the next phase can
        SSH to them.

        Edge nodes (suse-edge) are defined but deliberately left diskless until a
        student builds + attaches an Elemental image via ``rodeo pull-edge-image`` —
        they're skipped here the same way ``rodeo start`` already skips them
        (start_cmd.py), instead of crashing the whole boot phase on a libvirt
        "no such file" error for an intentionally-missing disk.
        """
        yield from self._start_firewalld()

        uri = self.cfg.get("libvirt", {}).get("uri", "qemu:///system")
        vm_names = list(self.cfg.get("vms", {}).keys())
        edge_node_names = set(
            self.cfg.get("edge_node_names")
            or [n for n in vm_names if n.startswith("edge")]
        )
        image_dir = Path(self.cfg.get("storage", {}).get("image_dir", "/var/lib/libvirt/images"))
        try:
            from .libvirt import LibvirtDriver
            with LibvirtDriver(uri) as lv:
                if provisioner(self.cfg) == "lever":
                    yield LogLine("Lab network is lever's, leaving libvirt's default network down.")
                else:
                    yield LogLine("Ensuring libvirt network (virbr0) is up...")
                    try:
                        lv.net_start("default")
                        lv.net_set_autostart("default", True)
                        yield LogLine("  virbr0 active.")
                    except Exception as exc:
                        yield LogLine(f"  ⚠  network start: {exc}")
                for name in vm_names:
                    if name in edge_node_names and not (image_dir / f"{name}-vda.qcow2").exists():
                        yield LogLine(
                            f"  {name}: no disk yet — build + attach an Elemental image, "
                            "then 'rodeo pull-edge-image' (skipping)."
                        )
                        continue
                    info = lv.get_vm(name)
                    if info.state == "not found":
                        yield LogLine(f"  ✗ {name}: domain not found — was the vms phase completed?")
                        self._last_rc = 1
                        return
                    if info.state == "running":
                        yield LogLine(f"  {name}: already running.")
                    else:
                        try:
                            lv.start(name)
                            yield LogLine(f"  {name}: started.")
                        except Exception as exc:
                            yield LogLine(f"  ✗ {name}: failed to start: {exc}")
                            self._last_rc = 1
                            return
        except Exception as exc:
            yield LogLine(f"  ✗  libvirt: {exc}")
            self._last_rc = 1
            return
        self._last_rc = 0

    def stream_rancher(self) -> Iterator[DeployEvent]:
        from .rancher import RancherPhase
        background = self._background_rancher
        if background is not None and background.setup_done:
            # K3s + Helm + Rancher Prime already completed during the cluster phase wait.
            # Still need to run the cluster-side steps: UI extension + Harvester import.
            yield LogLine("Rancher K3s/Helm already complete — running import and final steps...")
            phase = background
            yield from phase.stream_import()
        else:
            phase = RancherPhase(self.cfg, stop=self.stop)
            yield from phase.stream()
        self._last_rc = 0 if phase.success else 1
        if phase.error:
            yield LogLine(f"  ✗  rancher: {phase.error}")

    def stream_elemental(self) -> Iterator[DeployEvent]:
        from .rancher import RancherPhase
        phase = RancherPhase(self.cfg, stop=self.stop)
        ok = yield from phase._install_elemental()
        self._last_rc = 0 if ok else 1
        if phase.error:
            yield LogLine(f"  ✗  elemental: {phase.error}")

    def stream_downstream(self) -> Iterator[DeployEvent]:
        from .rancher import RancherPhase
        phase = RancherPhase(self.cfg, stop=self.stop)
        ok = yield from phase.stream_downstream_clusters()
        self._last_rc = 0 if ok else 1
        if phase.error:
            yield LogLine(f"  ✗  downstream: {phase.error}")

    def stream_apply(self) -> Iterator[DeployEvent]:
        """Apply custom YAML manifests to VMs via SSH + kubectl apply.

        Walks <config_dir>/<hostname>/ for each hostname subdirectory,
        SSHes into that VM, and runs 'kubectl apply -f -' for every *.yaml / *.yml
        file found, in sorted order. Silent no-op when no hostname dirs are present.

        What each file applied is recorded in the lab state (ids only, never the
        manifest content), so an object whose file, or whose entry in a file, left
        the folder is deleted on the next run (#460). Namespaces and CRDs are left
        in place; a failed delete is a warning and is tried again next run.
        """
        config_dir = self.cfg.get("config_dir", "")
        if not config_dir:
            self._last_rc = 0
            return

        manifests_root = Path(config_dir)
        if not manifests_root.is_dir():
            self._last_rc = 0
            return

        key = self.cfg.get("ssh", {}).get("identity_file", "")
        if not key:
            key = "/root/.ssh/id_ed25519" if os.geteuid() == 0 else str(Path.home() / ".ssh" / "id_ed25519")

        vm_cfg = self.cfg.get("vms", {})
        record = load_state(self._plan_name).get("applied_manifests") or {}
        failed = 0

        host_files: dict[str, list[Path]] = {}
        for host_dir in sorted(d for d in manifests_root.iterdir() if d.is_dir()):
            hostname = host_dir.name
            # The lab dir also holds rodeo's own folders (story/chapters.yaml,
            # custom/, certs/, ...). They are not hosts: without this, a rancher
            # lab tried `ssh story` and printed "Could not resolve hostname story".
            if hostname in _LAB_DIRS and hostname not in vm_cfg:
                continue
            host_files[hostname] = sorted(
                f for f in host_dir.iterdir()
                if f.is_file() and f.suffix in (".yaml", ".yml")
            )
        # A node whose whole folder is gone still gets its applied objects pruned.
        for hostname in record:
            if hostname in vm_cfg and hostname not in host_files:
                host_files[hostname] = []

        for hostname in sorted(host_files):
            files = host_files[hostname]
            old = record.get(hostname) or {}
            if not files and not old:
                continue

            vm = vm_cfg.get(hostname, {})
            user = vm.get("user", "root")
            host = vm.get("ip", hostname)  # fall back to bare hostname (libvirt DNS)
            # "--": a plan user such as "-oProxyCommand=..." is not an option.
            ssh_argv = ["ssh", "-i", key, *ssh_opts(), "--", f"{user}@{host}"]

            new: dict[str, dict] = {}
            node_failed = False
            if files:
                yield LogLine(f"Applying {len(files)} manifest(s) on {hostname} ({host})...")
            for f in files:
                yield LogLine(f"  {hostname}: applying {f.name}...")
                data = f.read_bytes()
                try:
                    r = subprocess.run(
                        [*ssh_argv, _kubectl_remote("kubectl apply -f -")],
                        input=data.decode(),
                        capture_output=True, text=True, timeout=120,
                    )
                except subprocess.TimeoutExpired:
                    yield LogLine(f"  ✗ {hostname}: {f.name} timed out after 120 s")
                    failed += 1
                    node_failed = True
                    continue
                for line in (r.stdout + r.stderr).splitlines():
                    if line.strip():
                        yield LogLine(f"    {line}")
                if r.returncode != 0:
                    yield LogLine(f"  ✗ {hostname}: {f.name} returned rc={r.returncode}")
                    failed += 1
                    node_failed = True
                    continue
                yield LogLine(f"  ✓ {hostname}: {f.name} applied")
                try:
                    objects = _manifest_objects(data)
                except yaml.YAMLError as exc:
                    yield LogLine(f"  ⚠ {hostname}: could not read the objects of {f.name} ({exc}); keeping its old record")
                    node_failed = True
                    continue
                new[f.name] = {"sha256": hashlib.sha256(data).hexdigest(), "objects": objects}

            if node_failed:
                # An object may have moved into the file that failed: deleting it
                # now would remove what the folder still asks for. Keep the whole
                # old record (with the new entries on top) and prune next run.
                yield LogLine(f"  {hostname}: a manifest failed, so nothing is deleted on this node this run")
                merged = dict(old)
                for fname, entry in new.items():
                    # Keep the old objects of a changed file too: one dropped from it
                    # must stay tracked until a clean run deletes it.
                    ids = {_object_id(o) for o in entry.get("objects", [])}
                    kept = [o for o in (old.get(fname) or {}).get("objects", []) if _object_id(o) not in ids]
                    merged[fname] = {**entry, "objects": [*entry.get("objects", []), *kept]}
                new = merged
            else:
                yield from self._prune_applied(hostname, ssh_argv, old, new)

            state = load_state(self._plan_name)
            applied = state.setdefault("applied_manifests", {})
            if new:
                applied[hostname] = new
            else:
                applied.pop(hostname, None)
            if not applied:
                state.pop("applied_manifests", None)
            save_state(state, self._plan_name)

        self._last_rc = 1 if failed else 0

    def _prune_applied(self, hostname: str, ssh_argv: list[str],
                       old: dict, new: dict) -> Iterator[DeployEvent]:
        """Delete the objects in *old* that no file in *new* holds any more.

        Namespaces and CRDs are dropped from the record and left on the node. An
        object whose delete fails is put back in *new*, so the next run tries again.
        """
        keep = {_object_id(o) for entry in new.values() for o in entry.get("objects", [])}
        stale: list[tuple[str, dict]] = []
        seen: set[tuple] = set()
        for fname, entry in old.items():
            for obj in entry.get("objects", []):
                oid = _object_id(obj)
                if oid in keep or oid in seen:
                    continue
                seen.add(oid)
                if obj.get("kind") in _PRUNE_KEEP_KINDS:
                    yield LogLine(
                        f"  {hostname}: left {obj['kind'].lower()} {obj['name']} in place "
                        "(delete it by hand if you no longer need it)."
                    )
                    continue
                stale.append((fname, obj))
        if not stale:
            return

        docs = []
        for _, obj in stale:
            meta = {"name": obj["name"]}
            if obj.get("namespace"):
                meta["namespace"] = obj["namespace"]
            docs.append({"apiVersion": obj["apiVersion"], "kind": obj["kind"], "metadata": meta})
        names = ", ".join(f"{o['kind']}/{o['name']}" for _, o in stale)
        yield LogLine(f"  {hostname}: deleting {len(stale)} object(s) no longer in its folder: {names}")
        ok, detail = _kubectl_delete(ssh_argv, docs)
        for line in detail.splitlines():
            if line.strip():
                yield LogLine(f"    {line}")
        if ok:
            yield LogLine(f"  ✓ {hostname}: deleted {len(stale)} object(s)")
            return
        if any(m in detail for m in _KIND_GONE):
            # One object's kind is gone from the cluster: tell it apart from the
            # rest by deleting them one by one.
            left = []
            for (fname, obj), doc in zip(stale, docs):
                one_ok, one_detail = _kubectl_delete(ssh_argv, [doc])
                if one_ok or any(m in one_detail for m in _KIND_GONE):
                    continue
                left.append((fname, obj))
            gone = len(stale) - len(left)
            yield LogLine(f"  ✓ {hostname}: deleted {gone} object(s) (a kind no longer on the cluster counts as deleted)")
            stale = left
            if not stale:
                return
        yield LogLine(f"  ⚠ {hostname}: delete failed; rodeo tries again on the next run")
        for fname, obj in stale:
            entry = new.setdefault(fname, {"sha256": old[fname].get("sha256", ""), "objects": []})
            entry["objects"] = [*entry.get("objects", []), obj]

    def stream_custom_scripts(self) -> Iterator[DeployEvent]:
        """Run ``<config_dir>/custom/scripts/*`` in sorted (numbered) order.

        Documented since the config-dir feature shipped (README convention:
        "numbered scripts run in order for custom bootstrap or post-deploy
        steps") but never actually executed until now — ``config_dir.py``
        discovered them into ``_config_dir['custom_scripts']`` and nothing
        consumed it.

        Runs after ``finalise`` (guarded the same way — skipped on
        ``deployment_target: instruqt`` unless ``--finalise``, since these
        scripts create persistent cluster state that belongs baked into an
        image snapshot, not re-run on every session boot) and is a
        ``no_cache_phase`` like ``apply``: authors are expected to write
        idempotent scripts (check-then-create), so every ``rodeo up``
        re-verifies rather than silently skipping once done.

        Each script gets ``KUBECONFIG`` (Harvester's kubeconfig, if it
        exists) plus a few identifying env vars, and is expected to be
        independently idempotent — a failing script is reported loudly but
        does not stop the rest from running (they are typically independent
        steps: create VM 1, create VM 2, ...), though the phase itself is
        marked failed if any script failed, so state/CI notice.
        """
        config_dir = self.cfg.get("config_dir", "")
        if not config_dir:
            self._last_rc = 0
            return

        scripts_dir = Path(config_dir) / "custom" / "scripts"
        if not scripts_dir.is_dir():
            self._last_rc = 0
            return

        scripts = sorted(
            f for f in scripts_dir.iterdir()
            if f.is_file() and os.access(f, os.X_OK)
        )
        if not scripts:
            # Distinguish "no custom scripts convention used" (nothing at all,
            # the common case) from "the directory exists but nothing in it is
            # runnable" (e.g. a stray placeholder or scripts that lost their
            # +x bit) — the latter is worth a log line, not a silent no-op.
            if any(scripts_dir.iterdir()):
                yield LogLine(
                    f"  ⚠ {scripts_dir} has no executable scripts — nothing to run."
                )
            self._last_rc = 0
            return

        env = os.environ.copy()
        env["RODEO_PLAN_NAME"] = self._plan_name
        env["RODEO_LAB_DIR"] = str(self.root)
        env["RODEO_CONFIG_DIR"] = config_dir

        from ..paths import harvester_kubeconfig_path

        kubeconfig = harvester_kubeconfig_path()
        if kubeconfig.exists():
            env["KUBECONFIG"] = str(kubeconfig)

        failed = 0
        for script in scripts:
            yield LogLine(f"Running custom script {script.name}...")
            try:
                r = subprocess.run(
                    [str(script)],
                    cwd=str(scripts_dir),
                    env=env,
                    capture_output=True, text=True, timeout=1800,
                )
            except subprocess.TimeoutExpired:
                yield LogLine(f"  ✗  {script.name} timed out after 1800 s")
                failed += 1
                continue
            except OSError as exc:
                yield LogLine(f"  ✗  {script.name}: {exc}")
                failed += 1
                continue
            for line in (r.stdout + r.stderr).splitlines():
                if line.strip():
                    yield LogLine(f"  {line}")
            if r.returncode != 0:
                yield LogLine(f"  ✗  {script.name} exited {r.returncode}")
                failed += 1
            else:
                yield LogLine(f"  ✓  {script.name}")

        self._last_rc = 1 if failed else 0

    def stream_labinabox_host(self) -> Iterator[DeployEvent]:
        """lab-in-a-box platform: prepare this host (see labinabox_phase.py)."""
        from .labinabox_phase import stream_labinabox_host

        yield from stream_labinabox_host(self)

    def stream_labinabox(self) -> Iterator[DeployEvent]:
        """lab-in-a-box platform: build the lab with setup_lab.py (see labinabox_phase.py)."""
        from .labinabox_phase import stream_labinabox

        yield from stream_labinabox(self)

    def stream_finalise(self) -> Iterator[DeployEvent]:
        vm_names = list(self.cfg.get("vms", {}).keys())
        successes = 0
        try:
            from .libvirt import LibvirtDriver
            with LibvirtDriver(self.cfg["libvirt"]["uri"]) as lv:
                for vm in vm_names:
                    try:
                        lv.set_autostart(vm, True)
                        yield LogLine(f"  autostart enabled: {vm}")
                        successes += 1
                    except Exception as exc:
                        yield LogLine(f"  ⚠  autostart {vm}: {exc}")
        except Exception as exc:
            yield LogLine(f"  ✗  libvirt: {exc}")
            self._last_rc = 1
            return

        if successes == 0:
            yield LogLine("  ✗  No VMs got autostart — aborting finalise")
            self._last_rc = 1
            return

        r = subprocess.run(
            ["systemctl", "enable", "--now", "libvirt-guests"],
            capture_output=True, text=True,
        )
        if r.returncode != 0:
            yield LogLine(f"  ⚠  libvirt-guests enable --now: {r.stderr.strip()}")
        else:
            yield LogLine("  libvirt-guests enabled and started")

        yield from self._start_firewalld()

        yield from self._reassert_dnat_accept()

        self._last_rc = 0

    def _reassert_dnat_accept(self) -> Iterator[DeployEvent]:
        """Final, post-settle re-assert of the libvirt guest_input DNAT-accept.

        libvirt rebuilds its ``guest_input`` chain (re-adding the reject that
        blocks new DNAT'd inbound) every time a guest NIC attaches or its
        firewall is reapplied. During a long Harvester install this happens
        repeatedly, and the last rebuild lands *after* the network/qemu hooks
        have fired — leaving libvirt's reject in front of our ``ct status dnat
        accept`` and silently breaking external access (Harvester UI :8443,
        Rancher :30002). The hooks can't win that race because they only run on
        VM/network events, not on the later rebuilds.

        finalise is the last thing the deploy does, and the chain is stable once
        it settles, so re-run the network hook here — last of all — and verify
        the accept ends up above the reject, retrying briefly to ride out any
        rebuild triggered by the firewalld reload just above.
        """
        if self.cfg.get("network", {}).get("mode", "nat") != "nat":
            return
        hook = Path("/etc/libvirt/hooks/network")
        if not hook.exists():
            return

        yield LogLine("Re-asserting DNAT-accept in libvirt guest_input (post-settle)...")

        def _reject_handle() -> str | None:
            r = subprocess.run(
                ["nft", "-a", "list", "chain", "ip", "libvirt_network", "guest_input"],
                capture_output=True, text=True,
            )
            for ln in r.stdout.splitlines():
                if "reject" in ln and "handle" in ln:
                    return ln.rsplit("handle", 1)[-1].strip()
            return None

        # The firewalld reload just above triggers an ASYNC libvirt rebuild of
        # guest_input (it re-adds its reject on top). Inserting our accept before
        # that rebuild lands just gets it buried again — which is exactly what a
        # naive insert-and-retry did. So first let the rebuild start, then wait
        # until libvirt is done: the chain is settled once the reject rule's
        # handle stops changing across a few reads.
        if self._sleep(2):
            return
        prev, stable = None, 0
        for _ in range(30):
            h = _reject_handle()
            stable = stable + 1 if (h is not None and h == prev) else 0
            prev = h
            if stable >= 3:  # reject handle unchanged ~3 s → libvirt has settled
                break
            if self._sleep(1):
                return

        # Now insert the accept above the settled reject. Nothing rebuilds the
        # chain after finalise, so this sticks.
        ok = False
        for _ in range(3):
            subprocess.run([str(hook), "default", "started"], capture_output=True, text=True)
            chk = subprocess.run(
                ["nft", "-a", "list", "chain", "ip", "libvirt_network", "guest_input"],
                capture_output=True, text=True,
            )
            lines = chk.stdout.splitlines()
            acc = next((i for i, ln in enumerate(lines) if "ct status dnat accept" in ln), None)
            rej = next((i for i, ln in enumerate(lines) if "reject" in ln), None)
            # Accept present and ahead of the reject (or no reject at all) = good.
            if acc is not None and (rej is None or acc < rej):
                ok = True
                break
            if self._sleep(1):
                return

        if ok:
            yield LogLine("  ✓  DNAT'd inbound allowed to lab guests")
        else:
            yield LogLine(
                "  ⚠  Could not confirm DNAT-accept above libvirt's reject — "
                "external access to guests may be blocked"
            )

    # ---------- Config helpers ----------

    def _disk_driver_vars(self) -> dict[str, str]:
        """Guest qcow2 cache/io for Ansible/vm.xml.j2.

        baremetal keeps O_DIRECT (none/native). Instruqt nested cloud disks
        default to writeback/threads — still overridable via plan
        ``libvirt.disk_cache`` / ``libvirt.disk_io``.
        """
        libvirt = self.cfg.get("libvirt", {})
        target = self.cfg.get("deployment_target", "baremetal")
        if target == "instruqt":
            default_cache, default_io = "writeback", "threads"
        else:
            default_cache, default_io = "none", "native"
        return {
            "libvirt_disk_cache": libvirt.get("disk_cache", default_cache),
            "libvirt_disk_io": libvirt.get("disk_io", default_io),
        }

    def _write_vars_file(self) -> Path:
        """Write all plan values to a tempfile (mode 600) for Ansible -e @file.

        Keeps secrets off argv and wires resources/versions/network into Ansible.
        For the Harvester/SUSE Virtualization rodeo, vm_nodes (full with MACs, UUIDs,
        per-node interfaces/cables) now come from the centralized definition file
        (rodeo/data/platforms/suse-virt/definition.yaml) via the inventory renderer.
        From the definition's host_prep only selinux_mode is passed; no role reads the rest.
        Explicit values in the definition are used (matching previous defaults exactly).
        Generation happens for omitted fields. File deleted on exit via atexit.
        """
        creds = self.cfg.get("credentials", {})
        net = self.cfg.get("network", {})
        ver = self.cfg.get("versions", {})
        resources = self.cfg.get("resources", {})
        h_res = resources.get("harvester", {})
        r_res = resources.get("rancher", {})
        storage = self.cfg.get("storage", {})

        # No hardcoded fallback passwords/tokens live in the Ansible role defaults
        # (rodeo/data/ansible/roles/vms/defaults/main.yml) — every VM-facing secret
        # must come from here, generated at 'rodeo init'/'rodeo up' time into
        # secrets.yaml. Fail loud instead of silently deploying an empty or
        # committed-to-git credential when a plan is missing one a VM needs.
        vms = self.cfg.get("vms", {})
        harvester_node_names = self.cfg.get("harvester_node_names")
        if harvester_node_names is not None:
            needs_harvester = any(n in vms for n in harvester_node_names)
        else:
            needs_harvester = bool(harvester_vm_names(self.cfg))
        needs_rancher_vm = "rancher" in vms or "eib" in vms

        harvester_os_password = creds.get("harvester_os_password", "")
        if needs_harvester and not harvester_os_password:
            raise RuntimeError(
                "credentials.harvester_os_password is missing or empty — refusing to "
                "deploy with an undefined Harvester OS console password. Set "
                "'??harvester_os_password' in rodeo-plan.yaml (resolved from "
                "~/.rodeo/secrets.yaml — run 'rodeo init' to generate one)."
            )

        # rancher_vm_password is its own credential (suse-edge sets it directly);
        # profiles that only define harvester_os_password share that value instead
        # (secretgen.py writes both to the same random password) — never derive
        # it by discarding whatever the plan actually resolved for this key.
        rancher_vm_password = creds.get("rancher_vm_password") or harvester_os_password
        if needs_rancher_vm and not rancher_vm_password:
            raise RuntimeError(
                "credentials.rancher_vm_password is missing or empty — refusing to "
                "deploy with an undefined Rancher/EIB VM console password. Set "
                "'??rancher_vm_password' (or '??harvester_os_password' as the shared "
                "fallback) in rodeo-plan.yaml, or run 'rodeo init'."
            )

        harvester_token = creds.get("harvester_token", "")
        if needs_harvester and not harvester_token:
            raise RuntimeError(
                "credentials.harvester_token is missing or empty — refusing to deploy "
                "without a cluster join token. Set '??harvester_token' in "
                "rodeo-plan.yaml, or run 'rodeo init'."
            )

        version = ver.get("harvester", "1.8.2")
        checksum = (
            ver.get("harvester_iso_checksum")
            or _HARVESTER_ISO_CHECKSUMS.get(version, "")
        )
        if needs_harvester and not str(checksum).startswith("sha512:"):
            raise RuntimeError(
                f"No pinned sha512 checksum for Harvester {version}. "
                "Refusing to download the ISO unverified. Pin the digest in "
                "rodeo/engine/runner.py or set versions.harvester_iso_checksum: "
                "sha512:<digest> in the plan."
            )
        vars_data = {
            "network_mode":          net.get("mode", "nat"),
            "host_bridge":           net.get("host_bridge", "br0"),
            "harvester_vip":         net.get("vip", "192.168.122.10"),
            "rancher_ip":            net.get("rancher_ip", "192.168.122.9"),
            "lab_dns_domain":        net.get("dns_domain", "rodeo.lab"),
            "libvirt_network_gateway": net.get("gateway", "192.168.122.1"),
            # Consumed by kvm_host firewall.yml (Instruqt agent ports 15778/15779).
            "deployment_target":     self.cfg.get("deployment_target", "baremetal"),
            "provisioner":           provisioner(self.cfg),
            "rodeo_plan_name":       self._plan_name,
            "harvester_os_password": harvester_os_password,
            "rancher_vm_password":   rancher_vm_password,
            "harvester_version":     version,
            "harvester_iso_checksum": checksum,
            # Nested structure matches what roles/vms actually consumes
            # (vm.xml.j2, images.yml) — flat per-flavor keys are not read.
            "libvirt_flavors": {
                "harvester": {
                    "memory_mib": h_res.get("memory_mib", 16384),
                    "vcpu":       h_res.get("vcpu", 8),
                    "disk_gb":    h_res.get("disk_gb", 270),
                },
                "rancher": {
                    "memory_mib": r_res.get("memory_mib", 8192),
                    "vcpu":       r_res.get("vcpu", 4),
                    "disk_gb":    r_res.get("disk_gb", 60),
                },
                "eib": {
                    "memory_mib": resources.get("eib", {}).get("memory_mib", 12288),
                    "vcpu":       resources.get("eib", {}).get("vcpu", 4),
                    "disk_gb":    resources.get("eib", {}).get("disk_gb", 100),
                },
                "edge-node": {
                    "memory_mib": resources.get("edge-node", {}).get("memory_mib", 4096),
                    "vcpu":       resources.get("edge-node", {}).get("vcpu", 2),
                    "disk_gb":    resources.get("edge-node", {}).get("disk_gb", 20),
                },
            },
            "image_dir":             storage.get("image_dir", "/var/lib/libvirt/images"),
            "libvirt_pool_name":     storage.get("libvirt_pool_name", "default"),
            "libvirt_pool_path":     storage.get("libvirt_pool_path", storage.get("image_dir", "/var/lib/libvirt/images")),
            # aws / NVMe instance-store: kvm_host formats+mounts into image_dir.
            "host_storage_backend":  storage.get("backend", ""),
            # True for profiles using Traefik ingress + Let's Encrypt (suse-edge).
            "rancher_ingress_enabled": self.cfg.get("rancher_tls", {}).get("source") == "letsEncrypt",
            **self._disk_driver_vars(),
        }
        if harvester_token:
            vars_data["harvester_token"] = harvester_token
        if provisioner(self.cfg) == "lever":
            # The lab network is lever's (<stack>-lab), not 'default': the bmc role checks it.
            # Not libvirt_network_name: the vms role stops that network on lever labs.
            from ..lab_stack import stack_name
            from ..lever.identity import network_name

            vars_data["bmc_network_name"] = network_name(
                {"name": stack_name(self._plan_name)}, "lab")
            # sushy-tools stores virtual-media ISOs in a libvirt pool; lever labs have no
            # 'default' pool (the vms role skips it), only lever's.
            from ..lever.render import POOL

            vars_data["bmc_storage_pool"] = POOL
        # Downstream cluster node flavors exist only in profiles that size them,
        # so every other profile's vars file stays byte-identical.
        for flavor in DOWNSTREAM_FLAVORS:
            if flavor in resources:
                vars_data["libvirt_flavors"][flavor] = {
                    "memory_mib": resources[flavor].get("memory_mib", 4096),
                    "vcpu":       resources[flavor].get("vcpu", 2),
                    "disk_gb":    resources[flavor].get("disk_gb", 30),
                }

        # Profile-specific role vars (e.g. suse-telco's bmc role). A type with
        # no registered profile simply adds none.
        from ..profiles import get_profile
        try:
            profile = get_profile(self.cfg.get("type", "suse-virt"))
        except ValueError:
            profile = None
        extra_vars = getattr(profile, "ansible_vars", None)
        if extra_vars is not None:
            vars_data.update(extra_vars(self.cfg))

        # Wire the full vm_nodes (with MACs, UUIDs, interfaces, etc.) from the centralized
        # definition (rodeo/data/profiles/suse-virt/topology.yaml via inventory.py).
        # This makes the definition the source for both Python side and Ansible provisioning
        # for the Harvester/SUSE Virtualization rodeo. Values match the previous role defaults
        # exactly for this explicit definition, so deployment behavior is unchanged.
        # If fields are omitted in the definition, the renderer generates them.
        try:
            from .. import inventory
            inv = inventory.build_inventory(self.cfg)
            vm_nodes = inv.get("vm_nodes")
            if vm_nodes:
                vars_data["vm_nodes"] = vm_nodes
            # Only selinux_mode from the definition's host_prep feeds a role
            # (kvm_host/tasks/selinux.yml); the rest of host_prep stays in the
            # inventory and is not passed to Ansible.
            host_prep = inv.get("host_prep", {})
            if host_prep:
                vars_data["selinux_mode"] = host_prep.get("selinux_mode", "")
        except ConfigError:
            raise
        except Exception as exc:
            # A broken definition must stop the deploy: falling back to role
            # defaults deploys wrong MACs and the wrong VM list (gap G8).
            raise ConfigError(
                f"plan '{self.cfg.get('name', '?')}': cannot build the inventory "
                f"for the Ansible vars ({type(exc).__name__}: {exc})"
            ) from exc

        from ..paths import rodeo_dir as rodeo_data_dir

        data_dir = rodeo_data_dir()
        data_dir.mkdir(parents=True, exist_ok=True)
        # Sweep vars files left behind by a previous SIGKILL'd run.
        for stale in data_dir.glob("rodeo-vars-*.yaml"):
            stale.unlink(missing_ok=True)
        fd, path_str = tempfile.mkstemp(
            prefix="rodeo-vars-", suffix=".yaml", dir=data_dir
        )
        os.chmod(path_str, 0o600)
        os.close(fd)
        with open(path_str, "w") as f:
            dump_ansible_vars(vars_data, f)

        path = Path(path_str)
        atexit.register(lambda p=path: p.unlink(missing_ok=True))
        return path
