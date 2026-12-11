"""rancher-test profile: Rancher Prime on K3s plus two single-node clusters.

The smaller sibling of ``rancher``: Rancher provisions a single-node K3s and a
single-node RKE2 cluster on lab VMs. Same engine, phases and sizing per node.
"""
from __future__ import annotations

from .rancher import RancherProfile

_VM_NAMES = ["rancher", "k3s", "rke2"]


class RancherTestProfile(RancherProfile):
    name = "rancher-test"
    builder = None
    vm_names = _VM_NAMES
    static_vms = {name: RancherProfile.static_vms[name] for name in _VM_NAMES}
    # More vCPU than the minimum: Rancher's chart rollout and RKE2's first
    # start are CPU-bound, and this is the lab tuned for deploy wall-clock.
    resources = {
        **RancherProfile.resources,
        "rancher": {**RancherProfile.resources["rancher"], "vcpu": 8},
        "rke2-node": {**RancherProfile.resources["rke2-node"], "vcpu": 4},
    }
    # Only the small lab runs on lever for now; `rancher` stays on the Ansible path.
    lever_vms = True

    def lever_stack(self, cfg: dict, stack_id: str) -> dict:
        """Every VM boots the Ansible-built downstream-base.qcow2 with its own seed."""
        from pathlib import Path

        from ..lab_stack import lab_stack

        images = Path(cfg["storage"]["image_dir"])
        return lab_stack(cfg, stack_id, images / "downstream-base.qcow2",
                         lambda vm: images / f"{vm}-cloud-init.iso")
