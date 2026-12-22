"""Abstract base for all rodeo profiles.

A profile is thin by design: it declares *what* a lab looks like (phases, VM
inventory, resources, versions) and lets this base class drive *how* the config
is assembled and phases are dispatched. Concrete profiles should only carry the
data that makes them different — see rancher.py for the minimal example.
"""
from __future__ import annotations

import copy
import logging
from abc import ABC
from pathlib import Path
from typing import TYPE_CHECKING, Iterator

from ..config import ConfigError
from ..config import provisioner as _provisioner

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from ..engine.runner import DeployEvent, DeployRunner

try:
    from .. import inventory as _inv
except ImportError:
    _inv = None  # type: ignore[assignment]


# libvirt's default image pool. Profiles that don't select a dedicated disk in
# their definition fall back to this.
STORAGE_DEFAULT: dict = {
    "device": "",
    "mount_point": "/var/lib/libvirt/images",
    "image_dir": "/var/lib/libvirt/images",
}

# Versions shared by every profile's management cluster (Rancher Prime on K3s).
# Profile-specific versions (Harvester, Elemental, EIB) extend these with {**BASE_VERSIONS, ...}.
BASE_VERSIONS: dict = {
    "rancher":      "2.14.1",
    "k3s":          "v1.35.3+k3s1",
    "cert_manager": "v1.20.1",
}

# Non-ansible phases and how to stream them: phase -> (DeployRunner method, needs_rancher).
# needs_rancher phases are skipped when the topology has no rancher node.
# Extend with register_stream_phase() — don't edit this dict from outside.
_STREAM_PHASES: dict[str, tuple[str, bool]] = {
    "boot":            ("stream_boot",           False),
    "cluster":         ("stream_cluster",        False),
    "rancher":         ("stream_rancher",        True),
    "elemental":       ("stream_elemental",      True),
    "downstream":      ("stream_downstream",     True),
    "apply":           ("stream_apply",          False),
    "custom_scripts":  ("stream_custom_scripts", False),
    "finalise":        ("stream_finalise",        False),
}


def register_stream_phase(
    phase: str,
    runner_method: str,
    *,
    needs_rancher: bool = False,
    replace: bool = False,
) -> None:
    """Register a Python-driven phase for profiles to include in ``phases``.

    ``runner_method`` names a generator method on DeployRunner (existing or
    attached by a plugin) that yields DeployEvents and sets runner._last_rc.
    ``needs_rancher`` phases are skipped when the topology has no rancher node.
    """
    if not phase or not runner_method:
        raise ValueError("register_stream_phase requires a phase and a runner method name")
    if phase in _STREAM_PHASES and not replace:
        raise ValueError(
            f"stream phase '{phase}' is already registered (pass replace=True to override)"
        )
    _STREAM_PHASES[phase] = (runner_method, needs_rancher)


class RodeoProfile(ABC):
    """Defines the phases, VM inventory, and phase dispatch for one rodeo type."""

    name: str
    phases: list[str]
    vm_names: list[str]
    ansible_phases: frozenset[str]
    # Phases skipped when deployment_target is "instruqt" (they break image save)
    # unless the user passes --finalise.
    guarded_phases: frozenset[str] = frozenset()
    # Phases whose completion is never cached — they re-run on every rodeo up.
    no_cache_phases: frozenset[str] = frozenset()

    # --- Config data (overridden by concrete profiles) ---
    # Fallback VM inventory used when the definition file cannot be loaded.
    static_vms: dict[str, dict] = {}
    # VM sizing, keyed by flavor/role.
    resources: dict[str, dict] = {}
    # Component versions. For suse-virt these are only a fallback; see below.
    versions: dict[str, str] = {}
    # When True, versions come from the definition file (single source of truth)
    # and `versions` above is only used if the definition can't be loaded.
    versions_from_definition: bool = False
    # When False, the success panel shows no Harvester/Rancher URLs or logins: the
    # lab's VMs are not rodeo's own Harvester and Rancher nodes.
    native_logins: bool = True
    # How the Rodeo Builder offers this type: ``title``, ``base`` (the bundled profile a
    # new rodeo starts from, None for an external engine), ``provides`` (capabilities its
    # chapters can use), ``note`` and ``external`` (optional). None: not offered.
    builder: dict | None = None
    # When True, `provisioner: lever` is allowed: lever_stack() describes the lab's
    # VMs, disks and networks and lever creates them in the vms phase.
    lever_vms: bool = False

    def lever_stack(self, cfg: dict, stack_id: str) -> dict:
        """The lever stack (contract v0.2) for this lab. Profiles with lever_vms override it."""
        raise ConfigError(f"Profile {self.name} has no lever stack.")

    def plan_artifacts(self, cfg: dict) -> list[dict]:
        """The files a deploy makes or fetches, as `rodeo plan` lists them. Each row:
        ``artifact``, ``section`` (storage|pxe), ``action``, ``path``. Default: each
        VM's root disk in storage.image_dir. Override to add base images or PXE files."""
        images = Path(cfg["storage"]["image_dir"])
        return [artifact_row(f"{name}-vda.qcow2", images) for name in cfg.get("vms", {})]

    def phase_key(self, phase: str, cfg: dict) -> str | None:
        """What a cached phase's completion depends on: when it differs from the key
        recorded at completion, the phase runs again. None: completion alone counts."""
        return None

    # --- Config assembly ---
    def default_cfg(self, config_dir: str | None = None) -> dict:
        """Type-specific config defaults, derived from the definition file when present."""
        inv = self._load_inventory(config_dir)
        if inv is not None:
            vms = self._vms_from_inventory(inv) or self._static_vms_copy()
            storage = inv.get("storage", STORAGE_DEFAULT)
            versions = (inv.get("versions") or self.versions) if self.versions_from_definition else self.versions
            ui_extensions = inv.get("rancher", {}).get("ui_extensions", [])
        else:
            logger.warning(
                "Profile %s: falling back to static VM inventory — definition was not loaded",
                self.name,
            )
            vms = self._static_vms_copy()
            storage = STORAGE_DEFAULT
            versions = self.versions
            ui_extensions = []

        cfg = {
            "vms": vms,
            "resources": self.resources,
            "versions": versions,
            "storage": storage,
            # Rancher Prime UI extensions declared in the definition (rancher.ui_extensions).
            # The RancherPhase reconciles these to their pinned versions after import.
            "rancher_ui_extensions": ui_extensions,
        }
        # Rancher-provisioned K3s/RKE2 clusters on lab VMs. Only set when the
        # definition declares some, so every other profile's config is unchanged.
        downstream = inv.get("downstream_clusters") if inv is not None else None
        if downstream:
            cfg["downstream_clusters"] = downstream
        # #444: a declared harvester_node_names (even []) wins over the name
        # heuristic in harvester_vm_names(); a missing key leaves it None.
        declared = inv.get("harvester_node_names") if inv is not None else None
        if declared is not None:
            cfg["harvester_node_names"] = list(declared)
        cfg.update(self.extra_cfg())
        # Return a deep copy so callers that merge/mutate the config in place
        # never corrupt the shared class-attribute defaults for later calls.
        return copy.deepcopy(cfg)

    def extra_cfg(self) -> dict:
        """Profile-specific config keys merged on top of the common shape. Override as needed."""
        return {}

    def ansible_vars(self, cfg: dict) -> dict:
        """Profile-specific vars merged into the Ansible vars file. Override as needed.

        Lets a profile feed its own roles (e.g. suse-telco's bmc role) without
        adding profile checks to DeployRunner._write_vars_file.
        """
        return {}

    def finalize_cfg(self, cfg: dict) -> dict:
        """Last pass over the fully merged config (plan + secrets). Override as needed."""
        return cfg

    def _default_user(self, node: dict) -> str:
        """SSH user for an inventory node when the definition doesn't set one. Override as needed."""
        return "root"

    def _static_vms_copy(self) -> dict:
        return {name: dict(spec) for name, spec in self.static_vms.items()}

    def _load_inventory(self, config_dir: str | None) -> dict | None:
        """Render the topology from the definition file, or None if it can't be loaded."""
        if _inv is None:
            return None
        try:
            inv_cfg: dict = {"type": self.name}
            if config_dir:
                inv_cfg["config_dir"] = config_dir
            return _inv.build_inventory(inv_cfg)
        except (ConfigError, FileNotFoundError, ValueError):
            raise
        except Exception as exc:
            logger.warning(
                "Failed to load inventory for profile %s (%s: %s)",
                self.name,
                type(exc).__name__,
                exc,
            )
            return None

    def _vms_from_inventory(self, inv: dict) -> dict:
        return {
            node["name"]: {
                "ip": node["ip"],
                "user": node.get("ssh_user", self._default_user(node)),
                # mgmt_mac is present on every normalized vm_nodes entry (see
                # inventory.py) — needed by e.g. suse-edge's generated NMState
                # configs, which EIB's nmc tool refuses without an explicit
                # mac-address (confirmed live: "Detected Ethernet interfaces
                # without a MAC address" when this was missing).
                "mac": node.get("mgmt_mac", ""),
            }
            for node in inv.get("vm_nodes", [])
        }

    # --- Success screen hooks ---
    # The success panel (rodeo/success.py) renders access URLs and credentials
    # itself; the profile owns the narrative parts so a new lab type (including
    # one from a plugin) never has to patch success.py.
    def success_extra_sections(self, cfg: dict) -> list[str]:
        """Optional Rich-markup lines shown before 'First things to try'."""
        return []

    def success_next_steps(self, cfg: dict) -> list[str]:
        """Rich-markup lines under 'First things to try'."""
        return default_success_next_steps(cfg)

    # --- Phase dispatch ---
    def check_phase(self, phase: str) -> None:
        """Raise ConfigError when *phase* is not one of this profile's phases."""
        if phase not in self.phases:
            raise ConfigError(
                f"Unknown phase '{phase}'. Valid phases: {', '.join(self.phases)}"
            )

    def run_phase(
        self,
        phase: str,
        runner: "DeployRunner",
        vars_file: Path,
    ) -> Iterator["DeployEvent"]:
        """Yield DeployEvents for one phase. Sets runner._last_rc."""
        if phase == "vms" and _provisioner(runner.cfg) == "lever":
            yield from runner.stream_lever_vms(self, vars_file)
            return
        if phase in self.ansible_phases:
            yield from runner.stream_ansible(phase, vars_file)
            return

        spec = _STREAM_PHASES.get(phase)
        if spec is None:
            self.check_phase(phase)
            raise ConfigError(
                f"Phase '{phase}' has no handler (not an Ansible phase or a "
                f"registered stream phase). Valid phases: {', '.join(self.phases)}"
            )

        method, needs_rancher = spec
        if needs_rancher and "rancher" not in runner.cfg.get("vms", {}):
            from ..engine.runner import LogLine
            yield LogLine(f"No Rancher node in topology — skipping {phase} phase.")
            runner._last_rc = 0
            return

        yield from getattr(runner, method)()


#: The cloud image the vms role fetches into storage.image_dir for rancher and downstream disks.
LEAP16_CLOUD = "Leap-16.0-Cloud.qcow2"


def artifact_row(artifact: str, folder: Path, action: str = "create", section: str = "storage") -> dict:
    """One plan_artifacts() row for *artifact* in *folder*."""
    return {"artifact": artifact, "section": section, "action": action, "path": folder / artifact}


def default_success_next_steps(cfg: dict) -> list[str]:
    """Generic 'First things to try' lines, keyed on what the topology includes.

    Module-level so success.py can fall back to it when the plan's type doesn't
    resolve to a registered profile.
    """
    vms = cfg.get("vms", {})
    harvester_nodes = _inv.harvester_vm_names(cfg) if _inv is not None else [
        n for n in vms if n not in ("rancher", "eib") and not n.startswith("edge")
    ]
    has_harvester = bool(harvester_nodes)
    has_rancher = "rancher" in vms or any(
        isinstance(c, dict) and c.get("name") == "rancher"
        for c in cfg.get("components", [])
    )
    ssh_target = harvester_nodes[0] if has_harvester else next(iter(vms), "rancher")
    lines = [f"  rodeo ssh {ssh_target}{' ' * max(1, 16 - len(ssh_target))}# shell into the VM"]
    if has_harvester:
        lines.append("  In Harvester: create a VM from an image, then watch it boot")
    elif has_rancher:
        lines.append("  In Rancher: explore Cluster Management and install an app from Charts")
    return lines
