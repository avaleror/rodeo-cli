"""#456: `rodeo up --name X --dir D` seeds a plan named X, not D's basename."""
from __future__ import annotations

import yaml
from click.testing import CliRunner

from rodeo.commands import up_cmd as up_mod
from tests.test_up_cmd import _ready_host


def test_name_is_kept_when_dir_is_given(tmp_path, monkeypatch):
    monkeypatch.setattr(up_mod, "detect_host", _ready_host)
    lab = tmp_path / "labs" / "lab"
    result = CliRunner().invoke(
        up_mod.up_cmd,
        ["--no-deploy", "--yes", "--profile", "test", "--name", "protect-cloud", "--dir", str(lab)],
    )
    assert result.exit_code == 0, result.output
    assert yaml.safe_load((lab / "rodeo-plan.yaml").read_text())["name"] == "protect-cloud"


def test_without_name_the_plan_takes_the_dir_name(tmp_path, monkeypatch):
    monkeypatch.setattr(up_mod, "detect_host", _ready_host)
    lab = tmp_path / "labs" / "demo"
    result = CliRunner().invoke(up_mod.up_cmd, ["--no-deploy", "--yes", "--profile", "test", "--dir", str(lab)])
    assert result.exit_code == 0, result.output
    assert yaml.safe_load((lab / "rodeo-plan.yaml").read_text())["name"] == "demo"
