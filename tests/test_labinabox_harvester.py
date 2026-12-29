"""lab-in-a-box labs whose VMs are created on an existing Harvester cluster."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
import yaml

from rodeo import harvestercli
from rodeo import labinabox_host as host
from rodeo.config import ConfigError, load_config
from rodeo.labinabox import build_lab_json, unknown_fields

SCHEMA = json.loads((Path(__file__).parent / "fixtures" / "labinabox_schema" / "schema.json").read_text())
SETTINGS = {"HARVESTER_KUBECONFIG": "/etc/lab-harvester/kubeconfig", "HARVESTER_NAMESPACE": "rodeo",
            "HARVESTER_NETWORK": "default/vlan40"}
DEFINITION = {
    "network": {"name": "lan", "cidr": "192.0.2.0/24", "gateway": "192.0.2.1", "domain": "abc.rodeo.example"},
    "nodes": [{"name": "manager", "ip": "192.0.2.10", "flavor": "manager"},
              {"name": "ops", "ip": "192.0.2.11", "flavor": "ops"}],
    "exposed_services": [{"name": "rancher", "target": "manager", "guest_port": 443, "host_port": 443}],
}


def _cfg(tmp_path, monkeypatch, *, cloud=None, **plan):
    monkeypatch.setenv("HOME", str(tmp_path))
    lab = tmp_path / "harvlab"
    lab.mkdir()
    (lab / "definition.yaml").write_text(yaml.safe_dump(DEFINITION))
    (lab / "rodeo-plan.yaml").write_text(yaml.safe_dump({
        "type": "lab-in-a-box", "name": "harvlab",
        "resources": {"manager": {"memory_mib": 8192, "vcpu": 2, "disk_gb": 50},
                      "ops": {"memory_mib": 32768, "vcpu": 8, "disk_gb": 100}},
        "lab_in_a_box": {
            "iso_image": "Rancher-2.15.qcow2",
            "nodes": {"ops": {"SOURCE_IMAGE": "observability-2-10"}},
            "sections": {"common": {"mydns": "192.0.2.53"}},
            "cloud": cloud or {"cloudtype": "harvester", "settings": dict(SETTINGS)},
        },
        **plan,
    }))
    return load_config(lab / "rodeo-plan.yaml")


def test_vms_keep_the_definitions_addresses(tmp_path, monkeypatch):
    lab, _ = build_lab_json(_cfg(tmp_path, monkeypatch))
    manager = lab["nodes"]["manager.abc.rodeo.example"]
    assert manager["myip"] == "192.0.2.10" and "BRIDGE" not in manager
    assert (manager["VM_CPU"], manager["VM_MEM"], manager["VM_DSK"]) == ("2", "8192", "50")
    common = lab["common"]
    assert (common["mygw"], common["mymask"], common["mydns"]) == ("192.0.2.1", "24", "192.0.2.53")
    assert common["backend"] == "harvester" and "cloud_account" not in common
    assert common["config_method"] == "cloud-init"
    assert "/etc/lab-harvester" not in json.dumps(lab)
    assert unknown_fields(lab, SCHEMA) == []


@pytest.mark.parametrize("change, message", [
    ({"HARVESTER_NETWORK": None}, "needs HARVESTER_NETWORK"),
    ({"HARVESTER_NETWORK": None, "HARVESTER_KUBECONFIG": None}, "HARVESTER_KUBECONFIG and HARVESTER_NETWORK"),
    ({"HARVESTER_KUBECONFIG": "~/.kube/config"}, "absolute path"),
])
def test_settings_that_cannot_work_are_refused(change, message):
    settings = {k: v for k, v in {**SETTINGS, **change}.items() if v}
    with pytest.raises(ConfigError, match=message):
        host.cloud({"lab_in_a_box": {"cloud": {"cloudtype": "harvester", "settings": settings}}})


def test_an_existing_lab_in_a_box_needs_no_settings():
    spec = host.cloud({"lab_in_a_box": {"cloud": {"cloudtype": "harvester"}}})
    assert spec == {"cloudtype": "harvester", "account": "", "settings": {}}


def test_an_instance_is_refused(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, monkeypatch)
    cfg["instance"] = 1
    with pytest.raises(ConfigError, match="another subnet"):
        build_lab_json(cfg)


def test_a_node_without_an_address_is_refused():
    from rodeo.labinabox import _require_fixed_addresses

    with pytest.raises(ConfigError, match="missing for b.lab"):
        _require_fixed_addresses({}, {"a.lab": {"myip": "192.0.2.10"}, "b.lab": {}})


def test_power_states_are_lower_case(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path, monkeypatch)
    out = json.dumps({"manager.abc.rodeo.example": "Stopped", "ops.abc.rodeo.example": "Running"})
    monkeypatch.setattr(host.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, out, ""))
    assert host.cloud_power(cfg, "status", ["manager", "ops"]) == {"manager": "stopped", "ops": "running"}


def test_virtctls_own_output_is_not_part_of_the_answer(tmp_path, monkeypatch):
    # As seen on a real Harvester.
    answer = {"manager.abc.rodeo.example": "Stopped", "ops.abc.rodeo.example": "Running (DNS not updated: )"}
    out = "VM manager.abc.rodeo.example was scheduled to stop\n" + json.dumps(answer, indent=1) + "\n"
    monkeypatch.setattr(host.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, out, ""))
    assert host.cloud_power(_cfg(tmp_path, monkeypatch), "stop", ["manager", "ops"]) == {
        "manager": "stopped", "ops": "running (DNS not updated: )"}


def test_no_warning_about_disks_that_are_not_on_this_host(tmp_path, monkeypatch):
    from rodeo.host_context import _apply_baremetal

    cfg = _cfg(tmp_path, monkeypatch)
    assert _apply_baremetal(cfg, {"disk_free_gib": 10}) == []
    del cfg["lab_in_a_box"]["cloud"]
    assert "~150 GiB" in _apply_baremetal(cfg, {"disk_free_gib": 10})[0]


# ── lab_creation.cfg: one Harvester per host ─────────────────────────────────

class _Runner:
    def __init__(self, cfg):
        self.cfg, self._last_rc = cfg, None

    def _stream_subprocess(self, cmd, env=None):
        self._last_rc = 0
        yield from ()


@pytest.fixture
def liab_host(tmp_path, monkeypatch):
    """This host's files under tmp_path; returns a function that runs the host phase."""
    from rodeo.engine import labinabox_phase as phase

    checkout = tmp_path / "liab"
    checkout.mkdir()
    (checkout / "install_automation_node_scripts.sh").write_text("")
    key = tmp_path / "id_rsa"
    key.write_text("k")
    key.with_suffix(".pub").write_text("ssh-rsa AAAA root@host\n")
    monkeypatch.setenv("RODEO_LABINABOX_PATH", str(checkout))
    monkeypatch.setattr(host, "LAB_CREATION_CFG", tmp_path / "lab_creation.cfg")
    monkeypatch.setattr(host, "NAMED_ZONE_DIR", tmp_path / "named")
    monkeypatch.setattr(host, "CREDENTIALS_DIR", tmp_path / "credentials")
    monkeypatch.setattr(phase, "_ROOT_KEY", key)
    monkeypatch.setattr(phase, "_AUTHORIZED_KEYS", tmp_path / "authorized_keys")
    monkeypatch.setattr(phase.shutil, "which", lambda tool: f"/usr/bin/{tool}")

    def run(cfg):
        runner = _Runner(cfg)
        lines = [e.line for e in phase._stream_managed_host(runner, build_lab_json(cfg)[0])]
        return runner._last_rc, "\n".join(lines)
    return run


def _cloud(**settings):
    return {"cloudtype": "harvester", "settings": {**SETTINGS, **settings}}


def test_the_host_file_gets_the_settings_and_a_later_lab_keeps_them(tmp_path, monkeypatch, liab_host):
    cfg = _cfg(tmp_path, monkeypatch)
    rc, out = liab_host(cfg)
    assert rc == 0, out
    text = host.LAB_CREATION_CFG.read_text()
    assert host.harvester_settings(text) == SETTINGS
    assert "REMOTE_HOST=localhost" in text and "192.0.2.1" not in text      # the gateway is a router
    assert host.LAB_CREATION_CFG.stat().st_mode & 0o777 == 0o600
    assert not host.CREDENTIALS_DIR.exists()

    cfg["lab_in_a_box"]["cloud"] = {"cloudtype": "hetzner", "account": "h1", "settings": {"HCLOUD_TOKEN": "t"}}
    rc, out = liab_host(cfg)
    assert rc == 0, out
    assert host.harvester_settings(host.LAB_CREATION_CFG.read_text()) == SETTINGS


@pytest.mark.parametrize("change, allowed", [
    ({"HARVESTER_NETWORK": "default/vlan41"}, True),        # only used to create a VM
    ({"HARVESTER_NAMESPACE": "other"}, False),
    ({"HARVESTER_KUBECONFIG": "/etc/other"}, False),
])
def test_a_second_harvester_is_refused(tmp_path, monkeypatch, liab_host, change, allowed):
    cfg = _cfg(tmp_path, monkeypatch)
    liab_host(cfg)
    cfg["lab_in_a_box"]["cloud"] = _cloud(**change)
    rc, out = liab_host(cfg)
    assert (rc == 0) is allowed, out
    expected = {**SETTINGS, **change} if allowed else SETTINGS
    assert host.harvester_settings(host.LAB_CREATION_CFG.read_text()) == expected


def test_a_managed_host_needs_the_settings(tmp_path, monkeypatch, liab_host):
    rc, out = liab_host(_cfg(tmp_path, monkeypatch, cloud={"cloudtype": "harvester"}))
    assert rc == 1 and "needs its settings" in out and not host.LAB_CREATION_CFG.exists()


@pytest.mark.parametrize("namespace, destroyed", [("rodeo", True), ("other", False)])
def test_clean_destroys_only_on_the_labs_own_harvester(tmp_path, monkeypatch, namespace, destroyed):
    from rodeo.commands import clean

    cfg = _cfg(tmp_path, monkeypatch)
    monkeypatch.setattr(host, "LAB_CREATION_CFG", tmp_path / "lab_creation.cfg")
    monkeypatch.setattr(host, "LIAB_BIN", tmp_path)
    (tmp_path / "destroy_lab.py").write_text("")
    host.LAB_CREATION_CFG.write_text(
        host.render_lab_creation_cfg("localhost", "k", {**SETTINGS, "HARVESTER_NAMESPACE": namespace}))
    lab_json = host.local_lab_json(cfg)
    lab_json.parent.mkdir(parents=True)
    lab_json.write_text("{}")
    calls = []
    monkeypatch.setattr(clean.subprocess, "run",
                        lambda cmd, **_: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0))
    assert clean._destroy_labinabox_lab(cfg) is destroyed
    assert bool(calls) is destroyed and lab_json.exists() is not destroyed


# ── preflight ───────────────────────────────────────────────────────────────

class _Kubectl:
    """kubectl get <kind> <name>, for a cluster that has `objects`."""

    def __init__(self, *objects):
        self.objects, self.calls = objects, []

    def __call__(self, cmd, **_kw):
        self.calls.append(cmd)
        found = cmd[cmd.index("get") + 2] in self.objects
        return subprocess.CompletedProcess(cmd, 0 if found else 1, "", "" if found else "NotFound")


@pytest.fixture
def ready(tmp_path, monkeypatch):
    """A lab on a host that has the tools and the kubeconfig."""
    kubeconfig = tmp_path / "kubeconfig"
    kubeconfig.write_text("x")
    monkeypatch.setattr(harvestercli.shutil, "which", lambda tool: f"/usr/bin/{tool}")
    return _cfg(tmp_path, monkeypatch, cloud={
        "cloudtype": "harvester",
        "settings": {**SETTINGS, "HARVESTER_KUBECONFIG": str(kubeconfig)}})


def test_preflight_asks_the_cluster(ready):
    kubectl = _Kubectl("vlan40", "rancher-2-15")
    checks = {name: (ok, soft) for name, ok, _, soft in harvestercli.preflight_checks(ready, kubectl)}
    assert checks == {"kubectl": (True, False), "virtctl": (True, False), "Harvester kubeconfig": (True, False),
                      "Harvester network": (True, False), "Harvester image rancher-2-15": (True, True),
                      "Harvester image observability-2-10": (False, True)}
    # The network's namespace is its own; the images are in the lab's.
    assert [c[c.index("-n") + 1] for c in kubectl.calls] == ["default", "rodeo", "rodeo"]


def test_preflight_stops_at_a_cluster_it_cannot_use(ready):
    kubectl = _Kubectl()
    assert harvestercli.preflight_checks(ready, kubectl)[-1][:3] == (
        "Harvester network", False, "default/vlan40: NotFound")
    assert len(kubectl.calls) == 1


def test_preflight_without_tools_or_kubeconfig_asks_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(harvestercli.shutil, "which", lambda tool: None)
    kubectl = _Kubectl()
    checks = harvestercli.preflight_checks(_cfg(tmp_path, monkeypatch), kubectl)
    assert [name for name, ok, _, _ in checks if not ok] == ["kubectl", "virtctl", "Harvester kubeconfig"]
    assert kubectl.calls == []


@pytest.mark.parametrize("change", [
    {"type": "rancher"},
    {"lab_in_a_box": {"cloud": {"cloudtype": "hetzner", "account": "h", "settings": {"X": "y"}}}},
    {"lab_in_a_box": {"cloud": {"cloudtype": "harvester"}}},
    {"lab_in_a_box": {"target": {"host": "auto1"},
                      "cloud": {"cloudtype": "harvester", "settings": SETTINGS}}},
])
def test_preflight_leaves_other_labs_alone(change):
    assert harvestercli.preflight_checks({"type": "lab-in-a-box", **change}) == []


def test_run_preflight_shows_the_checks(ready, monkeypatch, capsys):
    from rodeo import preflight

    monkeypatch.setattr(harvestercli, "preflight_checks",
                        lambda cfg: [("Harvester network", False, "default/vlan40: NotFound", False)])
    assert preflight.run_preflight(ready, Path(ready["plan_dir"])) is False
    out = capsys.readouterr().out
    assert "Harvester network" in out and "/dev/kvm" not in out
