"""Extra checks: the ansible path keeps its tasks unchanged, collectors survive skipped
jobs, and the fixed ISO dates only render under lever."""
from __future__ import annotations

from pathlib import Path

import jinja2
import yaml

from rodeo.engine import cluster as cluster_mod
from rodeo.engine.cluster import ClusterPhase

ROLES = Path(__file__).resolve().parents[1] / "rodeo/data/ansible/roles"
IMAGES = ROLES / "vms/tasks/images.yml"


def _task(path: Path, name: str) -> dict:
    return next(t for t in yaml.safe_load(path.read_text()) if t.get("name") == name)


def _render(expr: str, **vars_) -> bool:
    return jinja2.Environment().from_string("{{ " + expr + " }}").render(**vars_) == "True"


def test_disk_and_ovmf_tasks_run_on_the_ansible_path_and_skip_under_lever():
    for name in ("Create Harvester node qcow2 disk images (async)",
                 "Copy OVMF variable store for each Harvester node (async)"):
        when = _task(IMAGES, name)["when"].replace("| bool", "")
        assert _render(when)
        assert _render(when, lever_provisioned=False)
        assert not _render(when, lever_provisioned=True)


def test_collectors_tolerate_skipped_jobs():
    for name in ("Wait for disk images", "Wait for OVMF copies"):
        assert "selectattr('ansible_job_id', 'defined')" in _task(IMAGES, name)["loop"]


def test_iso_dates_are_fixed_only_under_lever():
    cmd = _task(IMAGES, "Build Harvester config seed ISOs (async)")["ansible.builtin.command"]
    env = jinja2.Environment()
    env.filters["bool"] = bool
    item = {"config_iso_name": "n1"}
    plain = env.from_string(cmd).render(image_dir="/i", config_dir="/c", item=item)
    lever = env.from_string(cmd).render(image_dir="/i", config_dir="/c", item=item,
                                        lever_provisioned=True)
    assert "--modification-date" not in plain
    assert "--modification-date=1970010100000100 --set_all_file_dates 1970010100000100" in lever


def test_pxe_network_runs_on_the_ansible_path_only():
    when = _task(ROLES / "pxe_server/tasks/main.yml", "Include PXE network tasks")["when"]
    assert _render(when)
    assert _render(when, provisioner="ansible")
    assert not _render(when, provisioner="lever")


def test_other_pxe_tasks_have_no_lever_guard():
    for t in yaml.safe_load((ROLES / "pxe_server/tasks/main.yml").read_text()):
        if t["name"] != "Include PXE network tasks":
            assert "when" not in t, t["name"]


class _Lv:
    def __init__(self):
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def net_start(self, name="default"):
        self.calls.append(name)

    def net_set_autostart(self, name="default", enabled=True):
        self.calls.append(name)

    def get_vm(self, name):
        raise RuntimeError("stop here")


def test_lever_logs_one_line_about_the_lab_network(monkeypatch):
    monkeypatch.setattr(cluster_mod, "LibvirtDriver", lambda uri: _Lv())
    p = ClusterPhase({"provisioner": "lever", "network": {"vip": "10.0.0.10"},
                      "vms": {"vm1": {"ip": "10.0.0.1", "user": "root"}}})
    p.start_order = ["vm1"]
    lines = [e.line for e in p.stream() if hasattr(e, "line")]
    assert sum("lever owns the lab network" in x.lower() for x in lines) == 1


def test_a_harvester_lab_on_lever_still_builds_the_rancher_base_image():
    """lever backs the rancher VM's disk with rancher-vda.qcow2 in a Harvester lab, which
    has no downstream-base.qcow2 (found on the bare-metal run of virt-workshop-2n)."""
    import yaml as _yaml
    from pathlib import Path as _P

    path = _P(__file__).resolve().parents[1] / "rodeo/data/ansible/roles/vms/tasks/rancher_image.yml"
    task = next(t for t in _yaml.safe_load(path.read_text())
                if t.get("name") == "Build Rancher VM disk (enable cloud-init services)")
    when = str(task["when"])
    assert "lever_provisioned" in when and "k3s-node" in when and "rke2-node" in when
