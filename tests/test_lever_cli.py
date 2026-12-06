"""Click smoke for rodeo lever (fake backend via monkeypatch)."""
from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from rodeo.cli import cli
from rodeo.lever.inventory_out import planned_vm_rows
from rodeo.lever.markers import lever_marker

FIXTURES = Path(__file__).parent / "fixtures" / "lever"


class _Fake:
    name = "fake"

    def __init__(self) -> None:
        self.xml: dict[str, str] = {}

    def ensure_live(self) -> None:
        return None

    def observe_domain_xml(self, vm_name: str) -> str:
        return self.xml.get(vm_name, "")

    def domain_absent(self, vm_name: str) -> bool:
        return vm_name not in self.xml

    def start_vm(self, vm_name: str) -> None:
        return None

    def stop_vm(self, vm_name: str) -> None:
        return None

    def destroy_vm(self, vm_name: str) -> None:
        self.xml.pop(vm_name, None)

    def apply_define(self, stack, *, seeds):
        rows = planned_vm_rows(stack)
        for row in rows:
            self.xml[row["name"]] = (
                f"<domain><description>{lever_marker(stack['name'])}</description></domain>"
            )
        return rows


def test_cli_plan(tmp_path):
    runner = CliRunner()
    out = tmp_path / "plan.json"
    result = runner.invoke(
        cli,
        ["lever", "plan", "--stack", str(FIXTURES / "minimal-bridge.stack.yaml"), "--out", str(out)],
    )
    assert result.exit_code == 0, result.output
    doc = json.loads(out.read_text())
    assert doc["stack"] == "demo-prod"


def test_cli_apply_with_fake(monkeypatch, tmp_path):
    fake = _Fake()
    monkeypatch.setattr("rodeo.lever.api.LibvirtDirectBackend", lambda *a, **k: fake)
    inv = tmp_path / "inventory.json"
    runner = CliRunner()
    result = runner.invoke(
        cli,
        [
            "lever",
            "apply",
            "--stack",
            str(FIXTURES / "minimal-bridge.stack.yaml"),
            "--inventory",
            str(inv),
        ],
    )
    assert result.exit_code == 0, result.output
    assert inv.is_file()
    data = json.loads(inv.read_text())
    assert data["v"] == "0.1"
    assert len(data["vms"]) == 2


def test_cli_refuses_virbr0():
    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["lever", "plan", "--stack", str(FIXTURES / "nat-refused.stack.yaml")],
    )
    assert result.exit_code != 0
    assert "virbr0" in result.output or "default" in result.output or "bridge-only" in result.output
