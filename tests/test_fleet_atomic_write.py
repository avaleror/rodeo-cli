"""#389: workshop.yaml and the job file are written whole or not at all."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import yaml

from rodeo.fleet.yamlfile import save_yaml

ROOT = Path(__file__).resolve().parents[1]


def test_save_yaml_writes_and_reads_back(tmp_path):
    p = tmp_path / "workshop.yaml"
    save_yaml(p, {"name": "w", "hosts": [{"id": "s1"}]})
    assert yaml.safe_load(p.read_text()) == {"name": "w", "hosts": [{"id": "s1"}]}
    assert [f.name for f in tmp_path.iterdir()] == ["workshop.yaml"]


def test_a_failed_dump_leaves_the_old_file_and_no_temp(tmp_path):
    p = tmp_path / "workshop.yaml"
    p.write_text("name: old\n")
    with pytest.raises(Exception):
        save_yaml(p, {"name": "new", "bad": object()})  # safe_dump refuses an object
    assert p.read_text() == "name: old\n"
    assert [f.name for f in tmp_path.iterdir()] == ["workshop.yaml"]


def test_the_mode_of_an_existing_file_is_kept(tmp_path):
    p = tmp_path / "workshop.yaml"
    p.write_text("a: 1\n")
    p.chmod(0o600)
    save_yaml(p, {"a": 2})
    assert p.stat().st_mode & 0o777 == 0o600


def test_no_writer_truncates_the_files_in_place():
    out = subprocess.run(
        ["grep", "-rnE", r"write_text\(\s*yaml\.(safe_)?dump",
         "rodeo/fleet", "rodeo/commands/fleet_up_cmd.py", "rodeo/builder/fleetwork.py"],
        cwd=ROOT, capture_output=True, text=True)
    assert out.stdout == "", out.stdout
