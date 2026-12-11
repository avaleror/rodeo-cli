"""lever-seed-repro extras: without lever the rendered xorriso command matches
today's byte for byte, whitespace included (the acceptance test squashes it)."""
from __future__ import annotations

from pathlib import Path

import jinja2
import yaml

ROLE = Path(__file__).resolve().parent.parent / "rodeo/data/ansible/roles/vms/tasks"
SEEDS = {
    "rancher_image.yml": (
        "Build Rancher cloud-init seed ISO",
        "xorriso -as mkisofs -V cidata -J -r -o '/img/rancher-cloud-init.iso' "
        "/tmp/rancher-cloud-init/meta-data /tmp/rancher-cloud-init/user-data "
        "/tmp/rancher-cloud-init/network-config\n",
    ),
    "downstream_image.yml": (
        "Build downstream cloud-init seed ISOs",
        "xorriso -as mkisofs -V cidata -J -r -o '/img/k3s-1-cloud-init.iso' "
        "/tmp/k3s-1-cloud-init/meta-data /tmp/k3s-1-cloud-init/user-data "
        "/tmp/k3s-1-cloud-init/network-config\n",
    ),
}


def test_without_lever_the_raw_command_is_exact():
    env = jinja2.Environment(undefined=jinja2.StrictUndefined, keep_trailing_newline=True)
    env.filters["bool"] = lambda v: str(v).lower() in ("1", "true", "yes", "on")
    for fname, (name, want) in SEEDS.items():
        task = next(t for t in yaml.safe_load((ROLE / fname).read_text()) if t["name"] == name)
        got = env.from_string(task["ansible.builtin.command"]).render(
            image_dir="/img", item={"name": "k3s-1"}
        )
        assert got == want, fname
