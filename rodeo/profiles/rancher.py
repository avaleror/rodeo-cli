"""Rancher profile: Rancher Prime on K3s plus downstream clusters, no Harvester.

Rancher on its own VM, plus three clusters Rancher provisions on lab VMs: a
single-node K3s, a single-node RKE2 and a 3-node RKE2 (etcd HA). Sized at the
minimum each distribution needs, for testing. Reuses the same engine; the
pipeline omits the Harvester phases (``pxe_server`` and ``cluster``),
RancherPhase runs in standalone mode, and the ``downstream`` phase creates the
clusters and registers their nodes.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..config import provisioner
from ..inventory import vm_flavor_map
from .base import LEAP16_CLOUD, BASE_VERSIONS, RodeoProfile, artifact_row, default_success_next_steps

# Latest Rancher Prime and the newest Kubernetes it supports for K3s/RKE2
# (Rancher 2.15.2 release notes and KDM release-v2.15: v1.36.4 is the top).
RANCHER_VERSIONS: dict = {
    **BASE_VERSIONS,
    "rancher":         "2.15.2",
    "k3s":             "v1.36.4+k3s1",
    "cert_manager":    "v1.21.2",
    "downstream_k3s":  "v1.36.4+k3s1",
    "downstream_rke2": "v1.36.4+rke2r1",
}

# Minimum sizing per node: K3s server 2 vCPU / 2 GiB, RKE2 server 2 vCPU / 4 GiB.
DOWNSTREAM_RESOURCES: dict = {
    "k3s-node":  {"memory_mib": 2048, "vcpu": 2, "disk_gb": 20},
    "rke2-node": {"memory_mib": 4096, "vcpu": 2, "disk_gb": 30},
}


class RancherProfile(RodeoProfile):
    name = "rancher"
    builder = {"title": "Rancher Prime", "base": "rancher", "provides": ["rancher", "fleet"],
               "note": "Rancher Prime on K3s plus K3s and RKE2 clusters it provisions."}
    # 'boot' starts the network + VMs (no Harvester cluster, so no pxe_server/cluster).
    phases = ["kvm_host", "vms", "boot", "rancher", "downstream", "apply", "finalise", "custom_scripts"]
    vm_names = ["rancher", "k3s", "rke2", "rke2-ha1", "rke2-ha2", "rke2-ha3"]
    ansible_phases = frozenset(["kvm_host", "vms"])
    guarded_phases = frozenset(["finalise", "custom_scripts"])
    no_cache_phases = frozenset(["apply", "custom_scripts"])

    static_vms = {
        "rancher":  {"ip": "192.168.122.9",  "user": "root"},
        "k3s":      {"ip": "192.168.122.41", "user": "root"},
        "rke2":     {"ip": "192.168.122.42", "user": "root"},
        "rke2-ha1": {"ip": "192.168.122.51", "user": "root"},
        "rke2-ha2": {"ip": "192.168.122.52", "user": "root"},
        "rke2-ha3": {"ip": "192.168.122.53", "user": "root"},
    }
    resources = {
        "rancher": {"memory_mib": 8192, "vcpu": 4, "disk_gb": 60},
        **DOWNSTREAM_RESOURCES,
    }
    versions = RANCHER_VERSIONS

    # `provisioner: lever` off Instruqt (rancher and rancher-test): lever defines the
    # network, disks and VMs; Ansible still builds the images and the seeds.
    lever_vms = True

    def lever_stack(self, cfg: dict, stack_id: str) -> dict:
        """Every VM boots the Ansible-built downstream-base.qcow2 with its own seed."""
        from pathlib import Path

        from ..lab_stack import lab_stack

        images = Path(cfg["storage"]["image_dir"])
        return lab_stack(cfg, stack_id, images / "downstream-base.qcow2",
                         lambda vm: images / f"{vm}-cloud-init.iso")

    def plan_artifacts(self, cfg: dict) -> list[dict]:
        """The Leap 16 Cloud image, the base built from it, and on Ansible the VM disks
        (on lever they are lever's own). Picked by node flavor like the vms role's
        rancher_image.yml: downstream-base.qcow2 with k3s-node/rke2-node VMs; without
        them lever's base is rancher-vda.qcow2."""
        images = Path(cfg["storage"]["image_dir"])
        flavors = vm_flavor_map(cfg).values()
        downstream = any(f in DOWNSTREAM_RESOURCES for f in flavors)
        rows = [artifact_row(LEAP16_CLOUD, images, action="download")] if flavors else []
        if downstream:
            rows.append(artifact_row("downstream-base.qcow2", images))
        if provisioner(cfg) != "lever":
            return rows + super().plan_artifacts(cfg)
        if not downstream and "rancher" in flavors:
            rows.append(artifact_row("rancher-vda.qcow2", images))
        return rows

    def phase_key(self, phase: str, cfg: dict) -> str | None:
        """downstream runs again when downstream_clusters changes: a cluster added,
        removed or renamed, its distro changed or a node moved. An empty list has a key
        too: removing the last cluster must run the phase again so it prunes."""
        if phase != "downstream":
            return None
        clusters = cfg.get("downstream_clusters") or []
        shape = sorted(
            (
                {"name": c.get("name", ""), "distro": c.get("distro", ""),
                 "nodes": sorted(c.get("nodes") or [])}
                for c in clusters
            ),
            key=lambda c: c["name"],
        )
        return hashlib.sha256(json.dumps(shape, sort_keys=True).encode()).hexdigest()[:16]

    def success_next_steps(self, cfg: dict) -> list[str]:
        lines = default_success_next_steps(cfg)
        clusters = [c.get("name", "") for c in cfg.get("downstream_clusters") or []]
        if clusters:
            lines.append(f"  In Rancher: Cluster Management lists {', '.join(clusters)}")
        return lines
