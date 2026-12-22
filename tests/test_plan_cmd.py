"""rodeo plan — read-only diff output."""
from __future__ import annotations

import json
import re

import pytest
from click.testing import CliRunner

from rodeo import config, state
from rodeo.commands import plan_cmd as plan_cmd_mod
from rodeo.commands.plan_cmd import plan_cmd
from rodeo.engine.libvirt import VMInfo

# In the test environment libvirt-python is not installed, so the plan
# command degrades to desired-state-only mode — itself a code path worth
# covering (it's what users see on a laptop).

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _flat(output: str) -> str:
    """Collapse rich markup and line wrapping so substring asserts are reliable."""
    return " ".join(_ANSI.sub("", output).split())


def test_plan_shows_desired_state_without_libvirt(tmp_path):
    result = CliRunner().invoke(plan_cmd, ["--config", str(tmp_path / "none.yaml")])
    out = _flat(result.output)
    assert result.exit_code == 0, result.output
    assert "showing desired state only" in out
    assert "harvester1" in out
    assert "16384 MiB / 8 vcpu" in out
    assert "pending" in out
    assert "pxe_server" in out
    assert "ipxe.efi" in out
    assert "rodeo deploy" in out


def test_plan_reflects_param_override(tmp_path):
    result = CliRunner().invoke(
        plan_cmd,
        ["--config", str(tmp_path / "none.yaml"),
         "-P", "resources.harvester.memory_mib=20480"],
    )
    assert result.exit_code == 0, result.output
    assert "20480 MiB" in _flat(result.output)


def test_plan_shows_done_phases_and_instruqt_guard(tmp_path):
    state.mark_phase_done("kvm_host", "suse-virt-rodeo")
    result = CliRunner().invoke(
        plan_cmd,
        ["--config", str(tmp_path / "none.yaml"), "-P", "deployment_target=instruqt"],
    )
    assert result.exit_code == 0, result.output
    assert "done" in _flat(result.output)
    assert "guarded (instruqt)" in _flat(result.output)


def test_plan_flags_drift_on_a_phase_already_marked_done(tmp_path, monkeypatch):
    """A VM resource change the diff reports as '~ change' must not also read
    as a plain checkmark under Phases — that combination is the exact
    contradiction users hit after editing a plan post-deploy (state says
    done, the diff says otherwise)."""
    state.mark_phase_done("vms", "suse-virt-rodeo")
    monkeypatch.setattr(
        plan_cmd_mod, "_inspect_host",
        lambda cfg: {
            "vms": {"harvester1": VMInfo(name="harvester1", state="running",
                                         memory_mib=16384, vcpus=8)},
            "net_active": True,
        },
    )
    result = CliRunner().invoke(
        plan_cmd,
        ["--config", str(tmp_path / "none.yaml"),
         "-P", "resources.harvester.memory_mib=20480"],
    )
    out = _flat(result.output)
    assert result.exit_code == 0, result.output
    assert "memory 16384 → 20480 MiB" in out
    assert "drift detected" in out
    # The old, contradictory reading must be gone for this phase.
    assert "✓ vms done" not in out


def test_plan_suse_edge_uses_definition_flavors(tmp_path):
    """edge/eib VMs must not inherit harvester sizing in the plan diff."""
    plan = tmp_path / "rodeo-plan.yaml"
    plan.write_text("type: suse-edge\nname: suse-edge-test\nrancher_tls:\n  email: ops@rodeo.test\n")
    config.trust_lab(tmp_path)
    result = CliRunner().invoke(plan_cmd, ["--config", str(plan)])
    out = _flat(result.output)
    assert result.exit_code == 0, result.output
    assert "4096 MiB / 2 vcpu" in out
    assert "12288 MiB / 4 vcpu" in out
    assert "8192 MiB / 4 vcpu" in out  # rancher
    # edge1 would wrongly show harvester sizing (16384/8) before fix #4
    assert "edge1" in out
    edge_idx = out.index("edge1")
    assert "16384 MiB / 8 vcpu" not in out[edge_idx : edge_idx + 80]


def test_plan_suse_edge_drift_uses_edge_node_resources(tmp_path, monkeypatch):
    plan = tmp_path / "rodeo-plan.yaml"
    plan.write_text("type: suse-edge\nname: suse-edge-test\nrancher_tls:\n  email: ops@rodeo.test\n")
    config.trust_lab(tmp_path)
    state.mark_phase_done("vms", "suse-edge-test")
    monkeypatch.setattr(
        plan_cmd_mod, "_inspect_host",
        lambda cfg: {
            "vms": {
                "edge1": VMInfo(name="edge1", state="running", memory_mib=4096, vcpus=2),
            },
            "net_active": True,
        },
    )
    result = CliRunner().invoke(
        plan_cmd,
        ["--config", str(plan), "-P", "resources.edge-node.memory_mib=8192"],
    )
    out = _flat(result.output)
    assert result.exit_code == 0, result.output
    assert "memory 4096 → 8192 MiB" in out
    assert "drift detected" in out


def test_plan_warns_on_invalid_config_but_still_previews(tmp_path):
    plan = tmp_path / "rodeo-plan.yaml"
    plan.write_text("resources:\n  harvester:\n    memory_mib: -1\n")
    config.trust_lab(tmp_path)
    result = CliRunner().invoke(plan_cmd, ["--config", str(plan)])
    assert result.exit_code == 2, result.output  # deploy would refuse it
    assert "deploy will refuse" in _flat(result.output)
    assert "harvester1" in result.output  # diff still shown


def test_plan_refuses_an_invalid_param_value(tmp_path):
    result = CliRunner().invoke(
        plan_cmd,
        ["--config", str(tmp_path / "none.yaml"), "-P", "resources.harvester.memory_mib=-1"],
    )
    assert result.exit_code == 2, result.output
    assert "not a valid value" in _flat(result.output)


# ---------- secrets: plan is a read path ----------


class _EnvSpy(dict):
    """os.environ stand-in that records reads of watched names."""

    def __init__(self, base, watched):
        super().__init__(base)
        self.watched = watched
        self.read: list[str] = []

    def get(self, key, default=None):
        if key in self.watched:
            self.read.append(key)
        return super().get(key, default)

    def __getitem__(self, key):
        if key in self.watched:
            self.read.append(key)
        return super().__getitem__(key)


@pytest.mark.parametrize("hygiene", [True, False])
def test_plan_does_not_leak_env_through_param(tmp_path, monkeypatch, hygiene):
    """Attack: -P versions.harvester=??env:SOME_SECRET must not read or print the secret.
    The -P check refuses it (exit 2); without that check, plan still resolves nothing."""
    import os

    secret = "TopSecretValue987"
    spy = _EnvSpy({**os.environ, "SOME_SECRET": secret}, {"SOME_SECRET"})
    monkeypatch.setattr("rodeo.config.os.environ", spy)
    if not hygiene:
        monkeypatch.setattr("rodeo.config._reject_injected", lambda *a, **k: None)
    result = CliRunner().invoke(
        plan_cmd,
        ["--config", str(tmp_path / "none.yaml"), "-P", "versions.harvester=??env:SOME_SECRET"],
    )
    assert secret not in result.output
    assert spy.read == []
    if hygiene:
        assert result.exit_code == 2, result.output
        assert "may not contain" in _flat(result.output)


def _gated_plan(tmp_path, marker):
    spec = f"??cmd:touch {marker} && echo ok"
    plan = tmp_path / "rodeo-plan.yaml"
    plan.write_text(f'registry:\n  token: "{spec}"\n')
    return plan


def test_plan_exits_2_for_untrusted_lab(tmp_path):
    """plan shows the diff, runs nothing, and exits 2 with the trust message."""
    marker = tmp_path / "ran"
    plan = _gated_plan(tmp_path, marker)
    result = CliRunner().invoke(plan_cmd, ["--config", str(plan)])
    assert result.exit_code == 2, result.output
    assert "rodeo trust" in _flat(result.output)
    assert "harvester1" in result.output  # diff still printed
    assert not marker.exists()


def test_plan_exits_0_for_trusted_lab_without_running_anything(tmp_path):
    marker = tmp_path / "ran"
    plan = _gated_plan(tmp_path, marker)
    config.trust_lab(tmp_path)
    result = CliRunner().invoke(plan_cmd, ["--config", str(plan)])
    assert result.exit_code == 0, result.output
    assert not marker.exists()


# ---------- --output json ----------


def _plan_json(result) -> dict:
    import json

    return json.loads(result.output)


def test_plan_json_is_one_object_with_the_diff(tmp_path):
    result = CliRunner().invoke(plan_cmd, ["--config", str(tmp_path / "none.yaml"), "--output", "json"])
    assert result.exit_code == 0, result.output
    data = _plan_json(result)
    assert data["schema"] == plan_cmd_mod.PLAN_JSON_SCHEMA
    assert data["host_reachable"] is False
    assert data["creates"] == []
    assert any(v["name"] == "harvester1" and v["state"] == "desired" for v in data["unchanged"])
    assert data["network"]["state"] == "desired"
    assert any(d["artifact"] == "ipxe.efi" for d in data["storage"]["downloads"])
    assert "pxe_server" in data["phases_pending"]
    assert data["summary"]["phases_pending"] == len(data["phases_pending"])
    assert data["config_error"] is None


def test_plan_json_reports_creates_and_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(
        plan_cmd_mod, "_inspect_host",
        lambda cfg: {
            "vms": {"harvester1": VMInfo(name="harvester1", state="running",
                                         memory_mib=16384, vcpus=8)},
            "net_active": True,
        },
    )
    result = CliRunner().invoke(
        plan_cmd,
        ["--config", str(tmp_path / "none.yaml"), "--output", "json",
         "-P", "resources.harvester.memory_mib=20480"],
    )
    assert result.exit_code == 0, result.output
    data = _plan_json(result)
    change = next(c for c in data["changes"] if c["name"] == "harvester1")
    assert (change["kind"], change["from"], change["to"]) == ("memory", 16384, 20480)
    assert data["creates"]  # the other planned VMs are missing on the host
    assert data["network"]["state"] == "active"


def test_plan_json_holds_no_plan_password(tmp_path):
    password = "S3cretPlanPassw0rd"  # gitleaks:allow
    plan = tmp_path / "rodeo-plan.yaml"
    plan.write_text(
        "credentials:\n"
        f"  harvester_password: \"{password}\"\n"
        "storage:\n"
        f"  image_dir: /srv/{password}\n"
        "registry:\n"
        f"  token: {password}x\n"
    )
    config.trust_lab(tmp_path)
    result = CliRunner().invoke(plan_cmd, ["--config", str(plan), "--output", "json"])
    assert password not in result.output
    _plan_json(result)


def test_plan_json_masks_url_credentials(tmp_path):
    plan = tmp_path / "rodeo-plan.yaml"
    plan.write_text("storage:\n  image_dir: https://bob:hunter22@example.com/iso\n")
    config.trust_lab(tmp_path)
    result = CliRunner().invoke(plan_cmd, ["--config", str(plan), "--output", "json"])
    assert "hunter22" not in result.output
    assert "bob" not in result.output


@pytest.mark.parametrize("trusted", [True, False])
def test_plan_json_never_resolves_env_in_versions(tmp_path, monkeypatch, trusted):
    """??env: in versions.harvester (from the plan file: -P refuses it) is never
    read: the JSON holds the literal placeholder, not the value."""
    import os

    secret = "EnvValueNeverPrinted42"
    spy = _EnvSpy({**os.environ, "SOME_SECRET": secret}, {"SOME_SECRET"})
    monkeypatch.setattr("rodeo.config.os.environ", spy)
    plan = tmp_path / "rodeo-plan.yaml"
    plan.write_text('versions:\n  harvester: "??env:SOME_SECRET"\n')
    if trusted:
        config.trust_lab(tmp_path)
    result = CliRunner().invoke(plan_cmd, ["--config", str(plan), "--output", "json"])
    assert secret not in result.output
    assert spy.read == []
    _plan_json(result)


def test_plan_json_does_not_read_secrets_files(tmp_path):
    from rodeo.config import LAB_SECRETS_FILE

    home_secret = "GlobalSecretsValue77"
    lab_secret = "LabSecretsValue88"
    (tmp_path / LAB_SECRETS_FILE).write_text(f"rancher_pw: {lab_secret}\n")
    gl = config._resolve_secrets_path()
    gl.parent.mkdir(parents=True, exist_ok=True)
    gl.write_text(f"rancher_pw: {home_secret}\n")
    plan = tmp_path / "rodeo-plan.yaml"
    plan.write_text('credentials:\n  rancher_password: "??rancher_pw"\nversions:\n  harvester: "??rancher_pw"\n')
    config.trust_lab(tmp_path)
    result = CliRunner().invoke(plan_cmd, ["--config", str(plan), "--output", "json"])
    assert home_secret not in result.output
    assert lab_secret not in result.output
    _plan_json(result)


def test_plan_json_untrusted_lab_exits_2_without_running(tmp_path):
    marker = tmp_path / "ran"
    plan = _gated_plan(tmp_path, marker)
    result = CliRunner().invoke(plan_cmd, ["--config", str(plan), "--output", "json"])
    assert result.exit_code == 2, result.output
    data = _plan_json(result)
    assert "rodeo trust" in data["config_error"]
    assert data["unchanged"]  # diff still there
    assert not marker.exists()


def test_plan_json_trusted_deferred_source_exits_0(tmp_path):
    marker = tmp_path / "ran"
    plan = _gated_plan(tmp_path, marker)
    config.trust_lab(tmp_path)
    result = CliRunner().invoke(plan_cmd, ["--config", str(plan), "--output", "json"])
    assert result.exit_code == 0, result.output
    assert _plan_json(result)["config_error"] is None
    assert not marker.exists()


def test_plan_json_load_error_is_json_and_exits_2(tmp_path):
    result = CliRunner().invoke(
        plan_cmd,
        ["--config", str(tmp_path / "none.yaml"), "--output", "json",
         "-P", "versions.harvester=??env:SOME_SECRET"],
    )
    assert result.exit_code == 2
    assert "may not contain" in _plan_json(result)["error"]


def test_plan_json_invalid_config_exits_2_with_json(tmp_path):
    plan = tmp_path / "rodeo-plan.yaml"
    plan.write_text("resources:\n  harvester:\n    memory_mib: -1\n")
    config.trust_lab(tmp_path)
    result = CliRunner().invoke(plan_cmd, ["--config", str(plan), "--output", "json"])
    assert result.exit_code == 2, result.output
    assert _plan_json(result)["config_error"]


# --- #478: each profile lists its own disks and base images -----------------

def _plan_artifacts(tmp_path, body: str) -> dict[str, str]:
    import json

    plan = tmp_path / "rodeo-plan.yaml"
    plan.write_text(body)
    config.trust_lab(tmp_path)
    result = CliRunner().invoke(plan_cmd, ["--config", str(plan), "--output", "json"])
    return {r["artifact"]: r["action"] for r in json.loads(result.output)["storage"]["downloads"]}


def test_rancher_plan_lists_the_leap_cloud_image_as_a_download(tmp_path):
    rows = _plan_artifacts(tmp_path, "type: rancher-test\nname: rt\nrancher_tls:\n  email: ops@rodeo.test\n")
    assert rows["Leap-16.0-Cloud.qcow2"] == "download"
    assert rows["downstream-base.qcow2"] == "create"


@pytest.mark.parametrize("prov", ["ansible", "lever"])
def test_edge_plan_lists_rancher_and_eib_disks_and_their_images_only(tmp_path, prov):
    rows = _plan_artifacts(tmp_path, f"type: suse-edge\nname: e\nprovisioner: {prov}\n")
    assert rows == {"Leap-16.0-Cloud.qcow2": "download", "rancher-vda.qcow2": "create",
                    "Leap-Micro-6.2.qcow2": "download", "eib-vda.qcow2": "create"}


def test_telco_plan_lists_the_sl_micro_base_image(tmp_path):
    rows = _plan_artifacts(tmp_path, "type: suse-telco\nname: t\n")
    assert rows["SL-Micro.x86_64-6.2-Base-GM.raw.xz"] == "download"
    assert rows["SL-Micro.x86_64-6.2-Base-GM.raw"] == "create"
    assert rows["mgmt-vda.qcow2"] == "create"


def test_telco_lever_plan_lists_no_vm_disks(tmp_path):
    rows = _plan_artifacts(tmp_path, "type: suse-telco\nname: t\nprovisioner: lever\n")
    assert not any(a.endswith("-vda.qcow2") for a in rows)
    assert "SL-Micro.x86_64-6.2-Base-GM.raw.xz" in rows


def _rancher_lab(tmp_path, prov: str, flavors: dict[str, str]) -> dict[str, str]:
    """Plan rows of a rancher-test lab whose definition has these VMs (name: template)."""
    import copy
    from pathlib import Path

    import yaml

    source = Path(config.__file__).parent / "data/examples/rancher-test/definition.yaml"
    data = yaml.safe_load(source.read_text())
    d = data["definition"]
    template = d["nodes"][0]
    d["nodes"] = [
        {**copy.deepcopy(template), "name": name, "hostname": name, "template": flavor, "index": i,
         "ip": f"192.168.122.{60 + i}", "uuid": f"77994fd6-7ebb-4ad3-baf4-55575b0ce2{60 + i}",
         "mgmt_mac": f"02:00:00:0D:62:{60 + i}",
         "interfaces": [{"role": "mgmt", "mac": f"02:00:00:0D:62:{60 + i}"}]}
        for i, (name, flavor) in enumerate(flavors.items())
    ]
    d["start_order"] = list(flavors)
    d["downstream_clusters"] = [
        {"name": n, "distro": f.removesuffix("-node"), "nodes": [n]}
        for n, f in flavors.items() if f != "rancher"
    ]
    d["components"] = []
    (tmp_path / "definition.yaml").write_text(yaml.safe_dump(data))
    images = tmp_path / "images"
    return _plan_artifacts(tmp_path, f"type: rancher-test\nname: rt\nprovisioner: {prov}\n"
                                     f"storage:\n  image_dir: {images}\n"
                                     "rancher_tls:\n  email: ops@rodeo.test\n")


@pytest.mark.parametrize("flavors", [
    {"rancher": "rancher"},
    {"rancher": "rancher", "second": "rancher"},  # by flavor, not by VM name
])
def test_rancher_lever_plan_without_downstream_nodes_uses_the_rancher_image(tmp_path, flavors):
    assert _rancher_lab(tmp_path, "lever", flavors) == {
        "Leap-16.0-Cloud.qcow2": "download", "rancher-vda.qcow2": "create"}


@pytest.mark.parametrize("flavor", ["k3s-node", "rke2-node"])
def test_rancher_lever_plan_with_downstream_nodes_uses_the_downstream_base(tmp_path, flavor):
    assert _rancher_lab(tmp_path, "lever", {"rancher": "rancher", "node1": flavor}) == {
        "Leap-16.0-Cloud.qcow2": "download", "downstream-base.qcow2": "create"}


def test_rancher_ansible_plan_without_downstream_nodes_has_no_downstream_base(tmp_path):
    rows = _rancher_lab(tmp_path, "ansible", {"rancher": "rancher"})
    assert "rancher-vda.qcow2" in rows and "downstream-base.qcow2" not in rows


def test_lab_in_a_box_plan_lists_no_vm_disks(tmp_path):
    """lab-in-a-box makes its own disks: a rodeo row would stay "+ create" after a deploy."""
    assert _plan_artifacts(tmp_path, "type: lab-in-a-box\nname: lb\n") == {}


def test_plan_reports_an_unknown_telco_edition_instead_of_crashing(tmp_path):
    import json

    plan = tmp_path / "rodeo-plan.yaml"
    plan.write_text("type: suse-telco\nname: t\nedition: bogus\n")
    config.trust_lab(tmp_path)
    text = CliRunner().invoke(plan_cmd, ["--config", str(plan)])
    assert text.exit_code == 2, text.output
    assert "Config issue" in _flat(text.output)
    virt = json.loads(CliRunner().invoke(
        plan_cmd, ["--config", str(tmp_path / "none.yaml"), "--output", "json"]).output)
    res = CliRunner().invoke(plan_cmd, ["--config", str(plan), "--output", "json"])
    assert res.exit_code == 2, res.output
    data = json.loads(res.output)
    assert set(data) == set(virt) and data["config_error"]


# --- #479: a missing VM is not recreated by a plain deploy (ansible) --------

def _no_vms(monkeypatch, **extra):
    monkeypatch.setattr(plan_cmd_mod, "_inspect_host",
                        lambda cfg: {"vms": {}, "net_active": True, **extra})


def _typed_plan(tmp_path, body: str, *args) -> str:
    plan = tmp_path / "rodeo-plan.yaml"
    plan.write_text(body)
    config.trust_lab(tmp_path)
    result = CliRunner().invoke(plan_cmd, ["--config", str(plan), *args])
    assert result.exit_code == 0, result.output
    return _flat(result.output)


def test_plan_closing_advice_for_missing_vms_after_a_deploy(tmp_path, monkeypatch):
    _no_vms(monkeypatch)
    state.mark_phase_done("vms", "suse-virt-rodeo")
    out = _flat(CliRunner().invoke(plan_cmd, ["--config", str(tmp_path / "none.yaml")]).output)
    assert "4 missing" in out and "to create" not in out
    assert out.count("+ missing") == 4
    assert "Run rodeo deploy --from vms to recreate the missing VMs" in out


def test_plan_does_not_say_plain_deploy_when_only_vms_are_missing(tmp_path, monkeypatch):
    """A fully deployed lab whose VMs are gone: only --from vms brings them back."""
    from rodeo.profiles import get_profile

    _no_vms(monkeypatch)
    profile = get_profile("suse-virt")
    for phase in profile.phases:
        if phase not in profile.no_cache_phases:
            state.mark_phase_done(phase, "suse-virt-rodeo")
    out = _flat(CliRunner().invoke(plan_cmd, ["--config", str(tmp_path / "none.yaml")]).output)
    assert "Run rodeo deploy --from vms" in out
    assert "Run rodeo deploy to apply" not in out


def test_plan_closing_advice_for_a_first_deploy_stays_plain(tmp_path, monkeypatch):
    _no_vms(monkeypatch)
    out = _flat(CliRunner().invoke(plan_cmd, ["--config", str(tmp_path / "none.yaml")]).output)
    assert "4 to create" in out
    assert "+ missing" not in out
    assert "not recreated by deploy" not in out
    assert "Run rodeo deploy to apply" in out
    assert "Run rodeo deploy --from vms" not in out


@pytest.mark.parametrize("body", [
    "provisioner: lever\n",               # lever recreates missing domains itself
    "type: suse-telco\nname: t\n",        # never caches vms: every deploy runs it
    "type: lab-in-a-box\nname: lb\n",     # no vms phase, so --from vms is refused
])
def test_plan_has_no_missing_vm_note_where_it_would_be_false(tmp_path, monkeypatch, body):
    _no_vms(monkeypatch)
    for args in ([], ["--output", "json"]):
        assert "not recreated by deploy" not in _typed_plan(tmp_path, body, *args)


def test_plan_has_no_missing_vm_note_when_other_drift_already_reruns_vms(tmp_path, monkeypatch):
    state.mark_phase_done("vms", "suse-virt-rodeo")
    monkeypatch.setattr(
        plan_cmd_mod, "_inspect_host",
        lambda cfg: {"vms": {"harvester1": VMInfo(name="harvester1", state="running",
                                                  memory_mib=1024, vcpus=8)},
                     "net_active": True},
    )
    out = _flat(CliRunner().invoke(plan_cmd, ["--config", str(tmp_path / "none.yaml")]).output)
    assert "+ create" in out
    assert "not recreated by deploy" not in out


# --- #480: phases that run on every deploy are not pending ------------------

def _phase_states(tmp_path, *args) -> tuple[dict[str, str], list[str]]:
    result = CliRunner().invoke(
        plan_cmd, ["--config", str(tmp_path / "none.yaml"), "--output", "json", *args])
    data = _plan_json(result)
    return {p["name"]: p["state"] for p in data["phases"]}, data["phases_pending"]


def test_plan_keeps_a_guarded_phase_guarded_on_instruqt(tmp_path):
    """The guard skips custom_scripts there, so it does not run every time."""
    states, pending = _phase_states(tmp_path, "-P", "deployment_target=instruqt")
    assert states["custom_scripts"] == "guarded"
    assert states["apply"] == "always"
    assert not {"apply", "custom_scripts"} & set(pending)


def test_plan_old_error_on_an_every_time_phase_does_not_stay_pending(tmp_path):
    """A later success is not recorded for these phases, so the error would never go away."""
    state.mark_phase_failed("apply", "apply exited 1", "suse-virt-rodeo")
    state.mark_phase_failed("cluster", "cluster exited 1", "suse-virt-rodeo")
    states, pending = _phase_states(tmp_path)
    assert states["apply"] == "always" and "apply" not in pending
    assert states["cluster"] == "failed" and "cluster" in pending


def _rancher_test_lab_all_cached_done(tmp_path, monkeypatch):
    from rodeo.profiles import get_profile
    plan = tmp_path / "rodeo-plan.yaml"
    plan.write_text("type: rancher-test\nname: rt\nprovisioner: ansible\n"
                    "rancher_tls:\n  email: ops@rodeo.test\n")
    config.trust_lab(tmp_path)
    cfg = config.load_config(str(plan))
    profile = get_profile("rancher-test")
    for phase in profile.phases:
        if phase not in profile.no_cache_phases:
            state.mark_phase_done(phase, "rt", profile.phase_key(phase, cfg))
    monkeypatch.setattr(plan_cmd_mod, "_print_vms", lambda report, *_: (0, 0, 3))
    monkeypatch.setattr(plan_cmd_mod, "_print_network", lambda *a, **k: None)
    monkeypatch.setattr(plan_cmd_mod, "_storage_rows", lambda cfg, profile: ("/images", []))
    return plan


def test_plan_shows_the_last_error_of_an_every_time_phase(tmp_path, monkeypatch):
    plan = _rancher_test_lab_all_cached_done(tmp_path, monkeypatch)
    state.mark_phase_failed("custom_scripts", "custom_scripts exited 1", "rt")
    out = _flat(CliRunner().invoke(plan_cmd, ["--config", str(plan)]).output)
    assert "runs every time (last recorded error: custom_scripts exited 1)" in out
    data = json.loads(CliRunner().invoke(plan_cmd, ["--config", str(plan), "--output", "json"]).output)
    row = next(p for p in data["phases"] if p["name"] == "custom_scripts")
    assert row["state"] == "always" and row["last_error"] == "custom_scripts exited 1"


def test_plan_does_not_claim_a_match_when_libvirt_is_unreachable(tmp_path, monkeypatch):
    plan = _rancher_test_lab_all_cached_done(tmp_path, monkeypatch)
    monkeypatch.setattr(plan_cmd_mod, "_inspect_host", lambda cfg: None)
    out = _flat(CliRunner().invoke(plan_cmd, ["--config", str(plan)]).output)
    assert "deployment matches the plan" not in out
    assert "the VMs were not compared" in out
