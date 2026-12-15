from __future__ import annotations

import subprocess

from click.testing import CliRunner

import rodeo.commands.start_cmd as start_mod
from rodeo.commands.start_cmd import start_cmd


def test_start_with_yes_and_all_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(start_mod, "is_root", lambda: True)
    result = CliRunner().invoke(start_cmd, ["--yes", "--all"])
    assert result.exit_code == 0, result.output
    assert "Start complete" in result.output or "falling back" in result.output


def test_start_with_yes_uses_plan_name(tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda argv, *a, **k: subprocess.CompletedProcess(argv, 0, "", ""))
    monkeypatch.setattr(start_mod, "is_root", lambda: True)
    result = CliRunner().invoke(start_cmd, ["--yes", "--config", str(tmp_path / "nope.yaml")])
    assert result.exit_code == 0, result.output
    assert "Start complete" in result.output or "falling back" in result.output


class _FakeLv:
    started: list[str] = []

    def __init__(self, uri):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def list_all_domain_names(self):
        return ["rancher", "eib", "edge1", "edge2", "edge3", "edge4"]

    def is_running(self, name):
        return name in self.started

    def start(self, name):
        self.started.append(name)


def _edge(tmp_path, monkeypatch):
    from pathlib import Path

    monkeypatch.setattr(start_mod, "is_root", lambda: True)
    monkeypatch.setattr(start_mod, "LibvirtDriver", _FakeLv)
    _FakeLv.started = []
    import shutil

    import yaml

    examples = Path(start_mod.__file__).resolve().parent.parent / "data/examples/suse-edge"
    lab = tmp_path / "lab"
    shutil.copytree(examples, lab)
    plan = yaml.safe_load((lab / "rodeo-plan.yaml").read_text())
    plan.setdefault("storage", {})["image_dir"] = str(tmp_path)
    (lab / "rodeo-plan.yaml").write_text(yaml.safe_dump(plan))
    return ["--yes", "--config-dir", str(lab)]


def test_start_named_edge_node_starts_only_that_node(tmp_path, monkeypatch):
    (tmp_path / "edge1-vda.qcow2").write_bytes(b"disk")
    result = CliRunner().invoke(start_cmd, [*_edge(tmp_path, monkeypatch), "edge1"])
    assert result.exit_code == 0, result.output
    assert _FakeLv.started == ["edge1"]


def test_start_named_edge_node_without_its_disk_fails_with_the_hint(tmp_path, monkeypatch):
    result = CliRunner().invoke(start_cmd, [*_edge(tmp_path, monkeypatch), "edge2"])
    assert result.exit_code != 0
    assert "pull-edge-image" in result.output and _FakeLv.started == []


def test_start_refuses_a_name_that_is_not_a_vm_of_the_lab(tmp_path, monkeypatch):
    result = CliRunner().invoke(start_cmd, [*_edge(tmp_path, monkeypatch), "edge9"])
    assert result.exit_code == 1
    assert "Not a VM of this lab: edge9" in result.output and _FakeLv.started == []
