"""Click smoke: plan works; apply refuses honestly."""
from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from rodeo.cli import cli

FIXTURES = Path(__file__).parent / "fixtures" / "lever"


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


def test_cli_apply_deferred():
    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["lever", "apply", "--stack", str(FIXTURES / "minimal-bridge.stack.yaml")],
    )
    assert result.exit_code != 0
    assert "D7" in result.output or "Deferred" in result.output or "deferred" in result.output


def test_cli_refuses_virbr0():
    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["lever", "plan", "--stack", str(FIXTURES / "nat-refused.stack.yaml")],
    )
    assert result.exit_code != 0
    assert "virbr0" in result.output or "default" in result.output or "bridge-only" in result.output
