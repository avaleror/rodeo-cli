"""Checks for labs whose VMs lab-in-a-box creates on an existing Harvester cluster.

``type: lab-in-a-box`` with ``lab_in_a_box.cloud.cloudtype: harvester``. lab-in-a-box
drives ``kubectl`` and ``virtctl`` with the plan's kubeconfig. It creates neither the
network nor (for most images) the image, so a deploy that lacks one is stopped here,
before anything is made.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

Runner = Callable[..., subprocess.CompletedProcess]
# (name, ok, what to do about it, soft: a warning only), as rodeo/preflight.py prints them
Check = tuple[str, bool, str, bool]


def labinabox_harvester(cfg: dict) -> dict[str, Any] | None:
    """The lab-in-a-box cloud spec when this host creates the lab's VMs on Harvester, else None.

    None too for a lab-in-a-box that rodeo does not manage: that one has its own login.
    """
    if cfg.get("type") != "lab-in-a-box":
        return None
    from .labinabox_host import HARVESTER, cloud, effective_mode

    spec = cloud(cfg)
    if not spec or spec["cloudtype"] != HARVESTER or not spec["settings"]:
        return None
    return spec if effective_mode(cfg) == "managed" else None


def image_object_name(image: str) -> str:
    """The VirtualMachineImage lab-in-a-box looks for: SOURCE_IMAGE without its extension,
    as a Kubernetes name (HarvesterBackend._image_name)."""
    return re.sub(r"[^a-z0-9-]+", "-", Path(image or "").stem.lower()).strip("-") or "image"


def lab_images(cfg: dict) -> list[str]:
    """Every SOURCE_IMAGE the lab's VMs boot from."""
    from .labinabox import build_lab_json

    lab, _ = build_lab_json(cfg)
    default = lab["common"].get("SOURCE_IMAGE")
    return sorted({str(node.get("SOURCE_IMAGE") or default or "") for node in lab["nodes"].values()} - {""})


def preflight_checks(cfg: dict, run: Runner = subprocess.run) -> list[Check]:
    """What the deploy needs on this host and in the cluster; empty for any other lab."""
    spec = labinabox_harvester(cfg)
    if spec is None:
        return []
    from .labinabox_host import CLOUD_CLIS, HARVESTER

    settings = spec["settings"]
    kubeconfig = settings["HARVESTER_KUBECONFIG"]
    checks: list[Check] = [
        (tool, shutil.which(tool) is not None,
         f"{tool} not found in PATH: lab-in-a-box needs it for VMs on Harvester", False)
        for tool in CLOUD_CLIS[HARVESTER]
    ]
    readable = Path(kubeconfig).is_file() and os.access(kubeconfig, os.R_OK)
    checks.append(("Harvester kubeconfig", readable,
                   f"cannot read {kubeconfig} (lab_in_a_box.cloud.settings.HARVESTER_KUBECONFIG)", False))
    if not all(ok for _, ok, _, _ in checks):
        return checks

    namespace = settings.get("HARVESTER_NAMESPACE") or "default"

    def get(ns: str, kind: str, name: str) -> tuple[bool, str]:
        cmd = ["kubectl", "--kubeconfig", kubeconfig, "--request-timeout=15s", "-n", ns, "get", kind, name, "-o", "name"]
        try:
            r = run(cmd, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, str(exc)
        return r.returncode == 0, (r.stderr or r.stdout or "").strip()[-300:]

    net_ns, _, net = settings["HARVESTER_NETWORK"].rpartition("/")
    ok, detail = get(net_ns or namespace, "network-attachment-definitions.k8s.cni.cncf.io", net)
    checks.append(("Harvester network", ok, f"{settings['HARVESTER_NETWORK']}: {detail}", False))
    if not ok:
        return checks  # no login or no network: the images would only repeat it
    for image in lab_images(cfg):
        name = image_object_name(image)
        ok, detail = get(namespace, "virtualmachineimages.harvesterhci.io", name)
        checks.append((f"Harvester image {name}", ok,
                       f"{detail}. lab-in-a-box stops there, unless it knows where to download {image}", True))
    return checks
