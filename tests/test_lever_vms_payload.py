"""Acceptance test for slow task lever-vms-payload (lever phase 4c, part 2).

With provisioner: lever the Ansible vms role keeps the payload (base image, seeds,
DNS) and leaves the lab's disks and libvirt network to lever. The host layer stops
libvirt's own 'default' network, whose range lever's network reuses, and the boot
phase stops starting it. With provisioner: ansible nothing changes.
"""
from __future__ import annotations

import json
from pathlib import Path

import jinja2
import pytest
import yaml

from rodeo.engine.runner import DeployRunner, LogLine
from tests.conftest import drain

ROLE = Path(__file__).resolve().parent.parent / "rodeo/data/ansible/roles/vms/tasks"

RANCHER_TEST_NODES = [
    {"name": "rancher", "flavor": "rancher", "ip": "192.168.122.9"},
    {"name": "k3s", "flavor": "k3s-node", "ip": "192.168.122.41"},
    {"name": "rke2", "flavor": "rke2-node", "ip": "192.168.122.42"},
]

_env = jinja2.Environment()
_env.filters["bool"] = lambda v: v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")
_env.filters["from_json"] = json.loads


def runs(task: dict, **variables) -> bool:
    """Would Ansible run this task with these vars? Evaluates its `when` like Ansible:
    a list is an AND, checked in order, and stops at the first false item."""
    when = task.get("when")
    if when is None:
        return True
    conds = when if isinstance(when, list) else [when]
    return all(bool(_env.compile_expression(str(c))(**variables)) for c in conds)


def task(file: str, name: str) -> dict:
    for t in yaml.safe_load((ROLE / file).read_text()):
        if t.get("name") == name:
            return t
    raise AssertionError(f"{file}: no task named {name!r}")


def vars_(lever: bool) -> dict:
    v = {"vm_nodes": RANCHER_TEST_NODES, "downstream_nodes": RANCHER_TEST_NODES[1:],
         "network_mode": "nat", "deployment_target": "baremetal",
         "libvirt_flavors": {"rancher": {"disk_gb": 60}}}
    if not lever:
        # What "Get Rancher disk virtual size" registers on the ansible path: a 10 GiB image.
        v["rancher_disk_info"] = {"stdout": json.dumps({"virtual-size": 10 * 1073741824})}
    if lever:
        v["lever_provisioned"] = True
    return v


@pytest.mark.parametrize("lever", [False, True])
def test_payload_tasks_always_run(lever):
    v = vars_(lever)
    assert runs(task("images.yml", "Provision downstream cluster node disks + cloud-init"), **v)
    assert runs(task("images.yml", "Provision the Rancher VM image + cloud-init"), **v)
    assert runs(task("downstream_image.yml", "Build the downstream node base disk (enable cloud-init services)"), **v)
    assert runs(task("downstream_image.yml", "Build downstream cloud-init seed ISOs"), **v)
    assert runs(task("rancher_image.yml", "Build Rancher cloud-init seed ISO"), **v)
    assert runs(task("main.yml", "Include DNS / hosts tasks"), **v)


@pytest.mark.parametrize("file, name", [
    ("rancher_image.yml", "Build Rancher VM disk (enable cloud-init services)"),
    ("rancher_image.yml", "Get Rancher disk virtual size"),
    ("rancher_image.yml", "Resize Rancher VM disk to {{ libvirt_flavors.rancher.disk_gb }}G"),
    ("downstream_image.yml", "Create downstream node disks (overlay on the base, flavor size)"),
])
def test_per_vm_disks_are_left_to_lever(file, name):
    t = task(file, name)
    assert runs(t, **vars_(False))
    assert not runs(t, **vars_(True))


def _stop_default_tasks():
    out = []
    for f in sorted(ROLE.glob("*.yml")):
        for t in yaml.safe_load(f.read_text()) or []:
            mod = t.get("community.libvirt.virt_net")
            if isinstance(mod, dict) and mod.get("state") == "inactive":
                out.append(t)
    return out


def test_rancher_resize_task_is_unchanged_on_the_ansible_path():
    """Only the lever guard is added, first in a list, so the size check never runs on
    lever. The task itself (module, command, grow-only check) stays as it was."""
    t = task("rancher_image.yml", "Resize Rancher VM disk to {{ libvirt_flavors.rancher.disk_gb }}G")
    assert "ansible.builtin.command" in t and "qemu-img resize" in t["ansible.builtin.command"]
    assert isinstance(t["when"], list) and "lever_provisioned" in t["when"][0]
    assert "virtual-size" in " ".join(map(str, t["when"][1:]))
    big = vars_(False)
    big["rancher_disk_info"] = {"stdout": json.dumps({"virtual-size": 80 * 1073741824})}
    assert not runs(t, **big)


def test_stopping_default_refuses_when_its_vms_run():
    """Stopping 'default' would cut another lab's VMs off the network: a fail task under
    lever, before the stop, names the running domains attached to it."""
    tasks = yaml.safe_load((ROLE / "images.yml").read_text())
    stop = next(i for i, t in enumerate(tasks)
                if (t.get("community.libvirt.virt_net") or {}).get("state") == "inactive")
    fails = [t for t in tasks[:stop] if "ansible.builtin.fail" in t
             and "lever_provisioned" in " ".join(map(str, t.get("when") if isinstance(t.get("when"), list) else [t.get("when")]))]
    assert fails, "no fail task under lever before the stop"


def test_lever_hosts_stop_the_default_network():
    (t,) = _stop_default_tasks()
    # virt_net ignores autostart when it handles state, so autostart has its own task.
    off = task("images.yml", "Turn off autostart of libvirt's default network")
    assert "autostart" not in t["community.libvirt.virt_net"]
    assert off["community.libvirt.virt_net"].get("autostart") in (False, "no", "false")
    assert off["when"] == t["when"]
    nets = {"libvirt_network_name": "default", "libvirt_nets": {"list_nets": ["default"]}}
    for x in (t, off):
        assert x["community.libvirt.virt_net"]["name"] in ("default", "{{ libvirt_network_name }}")
        assert runs(x, **vars_(True), **nets)
        assert not runs(x, **vars_(False), **nets)
        # A host without a 'default' network is fine: nothing to stop. A failed stop fails.
        assert not runs(x, **vars_(True), libvirt_network_name="default", libvirt_nets={"list_nets": []})
        assert "failed_when" not in x


class FakeLv:
    def __init__(self, uri):
        self.log = FakeLv.log

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def net_start(self, name="default"):
        self.log.append(("net_start", name))

    def net_set_autostart(self, name="default", enabled=True):
        self.log.append(("net_autostart", name, enabled))

    def get_vm(self, name):
        return type("Info", (), {"state": "running"})()

    def start(self, name):
        self.log.append(("start", name))


@pytest.mark.parametrize("prov, starts_default", [("ansible", True), ("lever", False)])
def test_boot_starts_default_only_on_ansible(monkeypatch, prov, starts_default):
    import rodeo.engine.libvirt as lvmod

    FakeLv.log = []
    monkeypatch.setattr(lvmod, "LibvirtDriver", FakeLv)
    monkeypatch.setattr(DeployRunner, "_start_firewalld", lambda self: iter(()))
    cfg = {"type": "rancher-test", "name": "rt", "provisioner": prov,
           "vms": {"rancher": {}, "k3s": {}}, "ansible": {"inventory": "inv"}}
    r = DeployRunner(cfg, Path("."), install_collections=False, reconcile=False)
    events, _ = drain(r.stream_boot())
    assert r._last_rc == 0, [e.line for e in events if isinstance(e, LogLine)]
    started_default = ("net_start", "default") in FakeLv.log
    assert started_default is starts_default
