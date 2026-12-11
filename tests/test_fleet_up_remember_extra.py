"""fleet-up-remember-flags: what the acceptance test does not pin."""
from __future__ import annotations

import pytest
import yaml
from click.testing import CliRunner

from rodeo.commands import fleet_cmd
from rodeo.config import ConfigError
from rodeo.fleet.inventory import load_inventory
from tests.test_fleet_up_remember import SHA, _new, _resume, calls  # noqa: F401


def test_deploy_gets_ref_only_when_given_on_this_command_line(tmp_path, calls):  # noqa: F811
    path = _new(tmp_path, "--ref", "v0.45.0", "--track-ref", SHA)
    assert calls["fleet_deploy_cmd"]["ref"] == "v0.45.0"
    calls.clear()
    assert _resume(path).exit_code == 0
    assert calls["fleet_deploy_cmd"]["ref"] is None
    calls.clear()
    assert _resume(path, "--ref", "main").exit_code == 0
    assert calls["fleet_deploy_cmd"]["ref"] == "main"
    assert load_inventory(path).ref == "main"


def test_a_bad_track_ref_is_refused_before_the_file_is_written(tmp_path, calls):  # noqa: F811
    path = tmp_path / "w" / "workshop.yaml"
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--profile", "virt-rodeo",
                                                 "--count", "2", "--track-ref", "abc"])
    assert r.exit_code == 1 and "40 hex" in r.output
    assert not path.exists()


def test_a_bad_ref_on_resume_leaves_the_file_alone(tmp_path, calls):  # noqa: F811
    path = _new(tmp_path, "--track-ref", SHA)
    before = path.read_text()
    r = _resume(path, "--ref", "../x")
    assert r.exit_code == 1
    assert path.read_text() == before


@pytest.mark.parametrize("key,value", [("track_ref", "abc"), ("images_bucket", "")])
def test_loader_rejects_bad_kept_values(tmp_path, calls, key, value):  # noqa: F811
    path = _new(tmp_path, "--track-ref", SHA)
    data = yaml.safe_load(path.read_text())
    data["lab"][key] = value
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(ConfigError):
        load_inventory(path)


def test_resume_with_the_same_flags_does_not_rewrite_the_file(tmp_path, calls):  # noqa: F811
    path = _new(tmp_path, "--track-ref", SHA, "--images-bucket", "imgs")
    path.write_text(path.read_text() + "# kept by hand\n")
    assert _resume(path, "--track-ref", SHA).exit_code == 0
    assert path.read_text().endswith("# kept by hand\n")
