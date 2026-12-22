"""#478: rodeo plan lists only the artifacts and the network the lab's profile uses."""
from __future__ import annotations

import json
import re

from click.testing import CliRunner

from rodeo import config
from rodeo.commands.plan_cmd import plan_cmd

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _flat(output: str) -> str:
    return " ".join(_ANSI.sub("", output).split())


def _plan(tmp_path, body: str, *args: str):
    plan = tmp_path / "rodeo-plan.yaml"
    plan.write_text(body)
    config.trust_lab(tmp_path)
    return CliRunner().invoke(plan_cmd, ["--config", str(plan), *args])


RANCHER_LEVER = "type: rancher-test\nname: rt\nprovisioner: lever\nrancher_tls:\n  email: ops@rodeo.test\n"
RANCHER_ANSIBLE = "type: rancher-test\nname: rt\nprovisioner: ansible\nrancher_tls:\n  email: ops@rodeo.test\n"


def test_rancher_plan_has_no_harvester_iso_and_no_pxe_block(tmp_path):
    result = _plan(tmp_path, RANCHER_ANSIBLE)
    out = _flat(result.output)
    assert result.exit_code == 0, result.output
    assert "harvester-v" not in out
    assert "PXE boot" not in out and "ipxe.efi" not in out
    assert "rancher-vda.qcow2" in out


def test_lever_lab_network_row_is_the_labs_own_network(tmp_path):
    result = _plan(tmp_path, RANCHER_LEVER)
    out = _flat(result.output)
    assert result.exit_code == 0, result.output
    assert "default (virbr0)" not in out


def test_ansible_lab_still_shows_the_default_network(tmp_path):
    result = _plan(tmp_path, RANCHER_ANSIBLE)
    assert "default (virbr0)" in _flat(result.output)


def test_suse_virt_plan_keeps_its_harvester_and_pxe_rows(tmp_path):
    result = CliRunner().invoke(plan_cmd, ["--config", str(tmp_path / "none.yaml")])
    out = _flat(result.output)
    assert result.exit_code == 0, result.output
    assert "harvester-v" in out and "PXE boot" in out and "ipxe.efi" in out


def test_json_keeps_schema_and_keys(tmp_path):
    virt = json.loads(CliRunner().invoke(
        plan_cmd, ["--config", str(tmp_path / "none.yaml"), "--output", "json"]).output)
    result = _plan(tmp_path, RANCHER_ANSIBLE, "--output", "json")
    data = json.loads(result.output)
    assert data["schema"] == 1
    assert set(data) == set(virt)
    assert not any("harvester-v" in str(row) for row in data["storage"]["downloads"])
