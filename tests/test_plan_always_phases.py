"""#480: phases that run on every deploy are not counted as pending."""
from __future__ import annotations

import json
import re

from click.testing import CliRunner

from rodeo import config, state
from rodeo.commands import plan_cmd as plan_cmd_mod
from rodeo.commands.plan_cmd import plan_cmd
from rodeo.profiles import get_profile

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
PLAN = "type: rancher-test\nname: rt\nprovisioner: ansible\nrancher_tls:\n  email: ops@rodeo.test\n"


def _flat(output: str) -> str:
    return " ".join(_ANSI.sub("", output).split())


def _lab_with_cached_phases_done(tmp_path):
    plan = tmp_path / "rodeo-plan.yaml"
    plan.write_text(PLAN)
    config.trust_lab(tmp_path)
    cfg = config.load_config(str(plan))
    profile = get_profile(cfg["type"])
    always = profile.no_cache_phases
    assert always, "rancher-test has phases that run every time"
    for phase in profile.phases:
        if phase not in always:
            state.mark_phase_done(phase, "rt", profile.phase_key(phase, cfg))
    return plan, always


def test_json_marks_every_time_phases_always_and_not_pending(tmp_path):
    plan, always = _lab_with_cached_phases_done(tmp_path)
    data = json.loads(CliRunner().invoke(plan_cmd, ["--config", str(plan), "--output", "json"]).output)
    states = {p["name"]: p["state"] for p in data["phases"]}
    assert all(states[p] == "always" for p in always), states
    assert data["phases_pending"] == []
    assert data["summary"]["phases_pending"] == 0


def test_text_says_runs_every_time_and_the_lab_matches(tmp_path, monkeypatch):
    plan, always = _lab_with_cached_phases_done(tmp_path)
    monkeypatch.setattr(plan_cmd_mod, "_print_vms", lambda report, *_: (0, 0, 3))
    monkeypatch.setattr(plan_cmd_mod, "_print_network", lambda *a, **k: None)
    monkeypatch.setattr(plan_cmd_mod, "_storage_rows", lambda cfg, profile: ("/images", []))
    result = CliRunner().invoke(plan_cmd, ["--config", str(plan)])
    out = _flat(result.output)
    assert result.exit_code == 0, result.output
    for phase in always:
        assert re.search(rf"{phase}\s+(\S+\s+)?runs every time", out), out
    assert "Nothing to do" in out


def test_a_cached_phase_not_done_is_still_pending(tmp_path):
    plan, _ = _lab_with_cached_phases_done(tmp_path)
    state.reset_from("vms", "rt", get_profile("rancher-test").phases)
    data = json.loads(CliRunner().invoke(plan_cmd, ["--config", str(plan), "--output", "json"]).output)
    assert "vms" in data["phases_pending"]
