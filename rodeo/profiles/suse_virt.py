"""SUSE Virtualization Rodeo profile — Harvester HCI + Rancher on KVM.

Topology and versions come from the declarative definition file
(rodeo/data/platforms/suse-virt/definition.yaml); inventory.py renders it,
generating MACs etc. when not explicit. The class attributes below are only a
fallback for dev/test runs without the packaged definition.
"""
from __future__ import annotations

from pathlib import Path

from .base import BASE_VERSIONS, RodeoProfile, artifact_row


class SuseVirtProfile(RodeoProfile):
    name = "suse-virt"
    builder = {"title": "SUSE Virtualization", "base": "harvester",
               "provides": ["harvester", "kubevirt", "longhorn", "rancher", "fleet"],
               "note": "3-node Harvester HCI cluster with Rancher Prime on nested KVM."}
    phases = ["kvm_host", "vms", "pxe_server", "cluster", "rancher", "apply", "finalise", "custom_scripts"]
    vm_names = ["harvester1", "harvester2", "harvester3", "rancher"]
    ansible_phases = frozenset(["kvm_host", "vms", "pxe_server"])
    guarded_phases = frozenset(["finalise", "custom_scripts"])
    no_cache_phases = frozenset(["apply", "custom_scripts"])

    # Versions are authoritative in definition.yaml; these are only hit without
    # the packaged data. Changing the definition drives idempotent upgrades on
    # re-run (helm upgrade --install for Rancher/cert-manager; K3s installer).
    versions_from_definition = True
    # Overrides both harvester and rancher from BASE_VERSIONS (2026-09-16 bump
    # to Harvester 1.8.2 / Rancher 2.14.5) — deliberately NOT changed in
    # BASE_VERSIONS itself, since RancherProfile and SuseEdgeProfile also
    # extend that dict and SUSE Edge stays on Rancher 2.14.1 for now.
    versions = {**BASE_VERSIONS, "harvester": "1.8.2", "rancher": "2.14.5"}

    resources = {
        "harvester": {"memory_mib": 16384, "vcpu": 8, "disk_gb": 320},
        "rancher":   {"memory_mib": 8192,  "vcpu": 4, "disk_gb": 60},
    }

    static_vms = {
        "harvester1": {"ip": "192.168.122.11", "user": "rancher"},
        "harvester2": {"ip": "192.168.122.12", "user": "rancher"},
        "harvester3": {"ip": "192.168.122.13", "user": "rancher"},
        "rancher":    {"ip": "192.168.122.9",  "user": "root"},
    }

    # `provisioner: lever` off Instruqt: lever_stack() describes the VMs and the PXE
    # network; Ansible still builds the images, config ISOs and PXE files.
    lever_vms = True

    def lever_stack(self, cfg: dict, stack_id: str) -> dict:
        """Harvester nodes boot the ISO and their config ISO; rancher its own image and seed."""
        from pathlib import Path

        from ..lab_stack import lab_stack

        images = Path(cfg["storage"]["image_dir"])
        return lab_stack(cfg, stack_id, images / "rancher-vda.qcow2",
                         lambda vm: images / "rancher-cloud-init.iso")

    def plan_artifacts(self, cfg: dict) -> list[dict]:
        """The Harvester ISO and each VM's root disk, plus the files the pxe_server phase serves."""
        images = Path(cfg["storage"]["image_dir"])
        version = cfg.get("versions", {}).get("harvester", "?")
        pxe = Path("/srv/harvester-pxe/harvester")
        rows = [artifact_row(f"harvester-v{version}-amd64.iso", images, action="download")]
        rows += super().plan_artifacts(cfg)
        rows.append(artifact_row("ipxe.efi", Path("/var/lib/libvirt/dnsmasq"), "provision", "pxe"))
        rows += [artifact_row(f"harvester-v{version}-{part}", pxe, "provision", "pxe")
                 for part in ("vmlinuz-amd64", "initrd-amd64", "rootfs-amd64.squashfs")]
        return rows

    def _default_user(self, node: dict) -> str:
        return "rancher" if node.get("flavor") == "harvester" else "root"
