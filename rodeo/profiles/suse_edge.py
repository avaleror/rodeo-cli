"""SUSE Edge 3.7 rodeo profile — Rancher Prime + Elemental + EIB + edge nodes on KVM."""
from __future__ import annotations

from pathlib import Path

from .base import LEAP16_CLOUD, BASE_VERSIONS, RodeoProfile, artifact_row


class SuseEdgeProfile(RodeoProfile):
    name = "suse-edge"
    builder = {"title": "SUSE Edge", "base": "suse-edge", "provides": ["rancher", "fleet", "elemental", "eib"],
               "note": "Rancher Prime, Elemental and EIB with four edge nodes."}
    # pxe_server and cluster phases are suse-virt specific — Edge uses cloud-init VMs.
    # elemental installs Elemental Operator (CRDs + Operator) on the management cluster
    # after Rancher Prime is up. Edge nodes then register via TPM + Elemental.
    phases = ["kvm_host", "vms", "boot", "rancher", "elemental", "apply", "finalise", "custom_scripts"]
    vm_names = ["rancher", "eib", "edge1", "edge2", "edge3", "edge4"]
    ansible_phases = frozenset(["kvm_host", "vms"])
    guarded_phases = frozenset(["finalise", "custom_scripts"])
    no_cache_phases = frozenset(["apply", "custom_scripts"])

    static_vms = {
        "rancher": {"ip": "192.168.122.9",  "user": "root"},
        "eib":     {"ip": "192.168.122.20", "user": "root"},
        "edge1":   {"ip": "192.168.122.31", "user": "root"},
        "edge2":   {"ip": "192.168.122.32", "user": "root"},
        "edge3":   {"ip": "192.168.122.33", "user": "root"},
        "edge4":   {"ip": "192.168.122.34", "user": "root"},
    }

    # SUSE Edge 3.7 component versions.
    # Management cluster uses K3s (lab) — production SUSE Edge uses RKE2 v1.36.3+rke2r1.
    # Rancher/K3s are pinned here instead of inherited from BASE_VERSIONS: Rancher
    # 2.15 needs Kubernetes >= 1.36 support (chart kubeVersion < 1.37.0-0), while
    # the Harvester-family profiles still run 2.14.x on 1.35.
    versions = {
        **BASE_VERSIONS,
        "rancher":                 "2.15.1",
        "k3s":                     "v1.36.3+k3s1",
        "elemental_operator_crds": "1.9.2",
        "elemental_operator":      "1.9.2",
        "elemental_ui_extension":  "3.0.3",
        "eib":                     "1.3.4",
    }

    resources = {
        # Same sizing as the rancher VM in the suse-virt profile.
        "rancher":    {"memory_mib": 8192,  "vcpu": 4, "disk_gb": 60},
        # EIB VM: needs room for the EIB container + base OS images + built artifacts.
        "eib":        {"memory_mib": 12288, "vcpu": 4, "disk_gb": 100},
        # Edge nodes: minimum for Leap Micro 6.2 + Elemental agent.
        "edge-node":  {"memory_mib": 4096,  "vcpu": 2, "disk_gb": 20},
    }

    # `provisioner: lever` off Instruqt. Ansible still builds the rancher and eib images and
    # their seeds. lever creates the edge nodes once (blank disk, UEFI, TPM, not started):
    # after that the student's pull-edge-image and eject-iso own them, so a re-run never
    # puts them back.
    lever_vms = True

    def lever_stack(self, cfg: dict, stack_id: str) -> dict:
        from pathlib import Path

        from ..lab_stack import lab_stack

        images = Path(cfg["storage"]["image_dir"])
        own = {"rancher": "rancher", "eib": "eib"}

        def image(vm: str) -> Path | None:
            return images / f"{own[vm]}-vda.qcow2" if vm in own else None

        def seed(vm: str) -> Path | None:
            return images / f"{own[vm]}-cloud-init.iso" if vm in own else None

        def vm_extra(node: dict) -> dict:
            if node["flavor"] == "eib":
                return {"firmware": "efi"}
            if node["flavor"] == "edge-node":
                return {"firmware": "efi", "tpm": True, "start": False, "reconcile": "create"}
            return {}

        return lab_stack(cfg, stack_id, image, seed, vm_extra)

    def plan_artifacts(self, cfg: dict) -> list[dict]:
        """The rancher and eib disks and the images they are built from. The edge
        nodes' disks are not a deploy's: rodeo pull-edge-image makes them later."""
        images = Path(cfg["storage"]["image_dir"])
        vms = cfg.get("vms", {})
        rows = []
        for vm, base in (("rancher", LEAP16_CLOUD), ("eib", "Leap-Micro-6.2.qcow2")):
            if vm in vms:
                rows += [artifact_row(base, images, action="download"),
                         artifact_row(f"{vm}-vda.qcow2", images)]
        return rows

    def extra_cfg(self) -> dict:
        return {
            "harvester_node_names": [],
            "rancher_tls": _RANCHER_TLS,
            "elemental": _ELEMENTAL,
        }

    # --- Success screen ---

    def success_extra_sections(self, cfg: dict) -> list[str]:
        edge_nodes = [(n, v) for n, v in cfg.get("vms", {}).items() if n.startswith("edge")]
        if not edge_nodes:
            return []
        lines = ["[bold]Edge node reference[/bold]  (static IP baked into each EIB image, matched by MAC)"]
        lines.append("  node    MAC                  IP")
        for name, info in sorted(edge_nodes):
            mac = info.get("mac", "—")
            ip = info.get("ip", "—")
            lines.append(f"  {name:<7} {mac:<20} {ip}")
        lines.append("")
        return lines

    def success_next_steps(self, cfg: dict) -> list[str]:
        ag = cfg.get("alien_geeko", {})
        fleet_name = ag.get("fleet_name", "alien-geeko")
        target_labels = ag.get("target_labels", {"demo": "true", "edge-type": "x86-cluster"})
        selector = "  ".join(f"{k}={v}" for k, v in target_labels.items())
        return [
            "  rodeo ssh eib            # shell into the EIB VM (build Elemental OS images here)",
            "  rodeo ssh <host>/<vm>    # from laptop: hop via KVM/EC2 host",
            "  On the eib VM: fetch the eib-config Gitea repo to /home/eib-workspace/",
            "    → get the MachineRegistration URL and fill in elemental/elemental_config.yaml",
            "    → run EIB against one of the four definition files (base OS from Hauler: http://localhost:8080)",
            "  From the KVM host: rodeo pull-edge-image   # seed edge1/2/3 boot disks",
            "  rodeo start edge1 edge2 edge3              # boot edge nodes into Elemental",
            f"  In Rancher: Fleet → Git Repos → {fleet_name} is waiting for edge clusters",
            f"    → label your edge cluster: {selector}",
        ]


# Let's Encrypt via sslip.io — Rancher is accessed at rancher.<ext-ip>.sslip.io:443
# via Traefik ingress (no NodePort). Email is used for ACME registration.
# Override email in rodeo-plan.yaml under rancher_tls.email.
_RANCHER_TLS = {
    "source": "letsEncrypt",
    "email": "admin@example.com",
}

_ELEMENTAL = {
    # Number of MachineRegistration CRs to create in fleet-default.
    # Names are auto-generated: {registration_prefix}-reg-1 .. -N.
    "registrations": 1,
    # Prefix for generated MachineRegistration names. Defaults to the plan name
    # (set at init time in RancherPhase.__init__ from cfg["name"]).
    # Override here to use a fixed name regardless of the plan name.
    "registration_prefix": "",
}
