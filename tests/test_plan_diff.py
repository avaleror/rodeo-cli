"""rodeo plan --diff: one row per VM and network with + ~ - ! symbols."""
from __future__ import annotations

import copy
import json

from click.testing import CliRunner

from rodeo import state
from rodeo.commands import plan_cmd as plan_cmd_mod
from rodeo.commands.plan_cmd import plan_cmd
from tests.test_lever_plan import STACK, STACK_ID, Fake, _applied
from tests.test_plan_cmd import _flat


def test_default_output_has_no_diff_view(tmp_path):
    result = CliRunner().invoke(plan_cmd, ["--config", str(tmp_path / "none.yaml")])
    assert result.exit_code == 0, result.output
    assert "Phases" in result.output
    assert "to delete" not in _flat(result.output)


def test_ansible_lab_without_libvirt_shows_everything_as_create(tmp_path):
    result = CliRunner().invoke(plan_cmd, ["--config", str(tmp_path / "none.yaml"), "--diff"])
    out = _flat(result.output)
    assert result.exit_code == 0, result.output
    assert "libvirt not reachable" in out
    assert "+ domain harvester1" in out
    assert "+ network default" in out
    assert "to delete" in out
    # --diff is the diff only: no storage or phase sections
    assert "Phases" not in result.output


class _LeverProfile:
    """Stands in for the lab's profile: its lever stack is the lever plan test stack."""

    phases = ("vms",)
    guarded_phases = ()

    def lever_stack(self, cfg, stack_id):
        stack = copy.deepcopy(STACK)
        stack["id"] = stack_id
        return stack


def _lever(monkeypatch, backend):
    monkeypatch.setattr(plan_cmd_mod, "get_profile", lambda _t: _LeverProfile())
    import rodeo.lever.backend as lb
    monkeypatch.setattr(lb, "LibvirtBackend", lambda uri: backend)


def _run(tmp_path, *extra):
    plan = tmp_path / "rodeo-plan.yaml"
    plan.write_text("provisioner: lever\n")
    return CliRunner().invoke(plan_cmd, ["--config", str(plan), "--diff", *extra])


def _deployed(stack_id=STACK_ID):
    state.save_state({"lever": {"stack_id": stack_id}}, "suse-virt-rodeo")


def test_lever_lab_applied_host_is_unchanged(tmp_path, monkeypatch):
    _deployed()
    doms, nets = _applied()
    _lever(monkeypatch, Fake(doms, nets))
    out = _flat(_run(tmp_path).output)
    assert "0 to create, 0 to change, 0 to delete, 3 unchanged" in out


def test_lever_lab_shows_create_change_and_delete(tmp_path, monkeypatch):
    _deployed()
    doms, nets = _applied()
    # node2's memory edited on the host, node1 gone, a leftover of this stack still there
    inactive, live = doms["demo-node2"]
    edited = inactive.replace(">2097152<", ">4194304<")
    assert edited != inactive
    doms["demo-node2"] = (edited, live)
    doms["demo-old"] = doms.pop("demo-node1")
    _lever(monkeypatch, Fake(doms, nets))
    out = _flat(_run(tmp_path).output)
    assert "+ domain demo-node1" in out
    assert "~ domain demo-node2" in out
    assert "memory" in out
    assert "- domain demo-old" in out
    assert "1 to create, 1 to change, 1 to delete, 1 unchanged" in out


def test_lever_lab_never_deployed_flags_objects_it_does_not_own(tmp_path, monkeypatch):
    doms, nets = _applied()
    _lever(monkeypatch, Fake(doms, nets))
    out = _flat(_run(tmp_path).output)
    assert "not deployed yet" in out
    assert "! domain demo-node1" in out
    assert "held by another stack" in out
    assert "3 in conflict" in out


def test_plan_diff_is_read_only(tmp_path, monkeypatch):
    _lever(monkeypatch, Fake())
    _run(tmp_path)
    assert "lever" not in state.load_state("suse-virt-rodeo")


def test_lever_lab_json_rows_carry_op(tmp_path, monkeypatch):
    _deployed()
    _lever(monkeypatch, Fake())
    result = _run(tmp_path, "--output", "json")
    data = json.loads(result.output)
    assert data["provisioner"] == "lever"
    assert {r["op"] for r in data["rows"]} == {"+"}
    assert data["summary"]["create"] == 3


def test_lever_lab_unreachable_host_lists_planned_vms(tmp_path, monkeypatch):
    from rodeo.lever.errors import LeverError

    class Down(Fake):
        def domain_names(self):
            raise LeverError("cannot open qemu:///system: down")

    _deployed()
    _lever(monkeypatch, Down())
    out = _flat(_run(tmp_path).output)
    assert "libvirt not reachable" in out
    assert "+ domain node1" in out


def test_lever_lab_without_images_lists_planned_vms(tmp_path, monkeypatch):
    """Before the vms phase prepared images the stack cannot be built: say so, list the VMs."""
    monkeypatch.setattr(plan_cmd_mod, "get_profile", lambda _t: _NoImages())
    out = _flat(_run(tmp_path).output)
    assert "cannot build the lab's stack yet" in out
    assert "+ domain rancher" in out


class _NoImages(_LeverProfile):
    def lever_stack(self, cfg, stack_id):
        from rodeo.config import ConfigError
        raise ConfigError("lever stack: base image /x.qcow2 is missing")


def test_diff_json_keeps_manifest_rows_out(tmp_path):
    """#461: manifest rows are text only; --output json rows stay VMs and networks."""
    import json as _json

    from click.testing import CliRunner

    from rodeo.commands.plan_cmd import plan_cmd
    from tests.test_issue_461_plan_diff_manifests import _lab

    lab = _lab(tmp_path)
    result = CliRunner().invoke(plan_cmd, ["--config-dir", str(lab), "--diff", "--output", "json"])
    data = _json.loads(result.output)
    assert not [r for r in data["rows"] if r["kind"] == "manifest"]
