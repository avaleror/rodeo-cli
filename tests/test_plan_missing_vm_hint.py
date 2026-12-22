"""#479: on the ansible provisioner, deploy does not recreate a missing VM, so the plan says so."""
from __future__ import annotations

import json
import re

from click.testing import CliRunner

from rodeo import state

from rodeo.commands import plan_cmd as plan_cmd_mod
from rodeo.commands.plan_cmd import plan_cmd

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
HINT = "not recreated by deploy"
CMD = "rodeo deploy --from vms"


def _flat(output: str) -> str:
    return " ".join(_ANSI.sub("", output).split())


def _host_without_vms(monkeypatch, vms_done=True):
    if vms_done:
        state.mark_phase_done("vms", "suse-virt-rodeo")
    monkeypatch.setattr(plan_cmd_mod, "_inspect_host", lambda cfg: {"vms": {}, "net_active": True})


def _plan(tmp_path, *extra):
    return CliRunner().invoke(plan_cmd, ["--config", str(tmp_path / "none.yaml"), *extra])


def test_text_plan_says_deploy_will_not_recreate_a_missing_vm(tmp_path, monkeypatch):
    _host_without_vms(monkeypatch)
    result = _plan(tmp_path)
    out = _flat(result.output)
    assert result.exit_code == 0, result.output
    assert "harvester1" in out
    assert HINT in out
    assert CMD in out


def test_diff_says_deploy_will_not_recreate_a_missing_vm(tmp_path, monkeypatch):
    _host_without_vms(monkeypatch)
    result = _plan(tmp_path, "--diff")
    out = _flat(result.output)
    assert result.exit_code == 0, result.output
    assert "harvester1" in out
    assert HINT in out
    assert CMD in out


def test_json_create_row_carries_the_hint(tmp_path, monkeypatch):
    _host_without_vms(monkeypatch)
    result = _plan(tmp_path, "--output", "json")
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["schema"] == 1
    rows = [r for r in data["creates"] if r["name"] == "harvester1"]
    assert rows, data["creates"]
    assert HINT in rows[0]["note"]
    assert CMD in rows[0]["note"]


def test_no_hint_when_libvirt_is_not_reachable(tmp_path):
    result = _plan(tmp_path, "--diff")
    assert result.exit_code == 0, result.output
    assert HINT not in _flat(result.output)


def test_no_hint_on_the_first_deploy_of_a_lab(tmp_path, monkeypatch):
    _host_without_vms(monkeypatch, vms_done=False)
    for extra in ((), ("--diff",), ("--output", "json")):
        result = _plan(tmp_path, *extra)
        assert result.exit_code == 0, result.output
        assert HINT not in _flat(result.output), extra
    assert "+ create" in _flat(_plan(tmp_path).output)
