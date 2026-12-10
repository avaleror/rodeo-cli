"""provisioner: lever, the phase 4 hook. No profile has lever_vms yet, so the default
path (ansible) must behave as before and lever is refused everywhere."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
import yaml

from rodeo import lab_inventory
from rodeo.config import ConfigError, _validate_provisioner, provisioner
from rodeo.engine import runner as runner_mod
from rodeo.engine.runner import DeployComplete, DeployRunner, LogLine
from rodeo.profiles import _REGISTRY, get_profile
from rodeo.profiles.base import RodeoProfile
from tests.conftest import drain
from tests.test_lever_apply import STACK

SID = "7d2e3c41-5f60-4b82-8c93-b4d5e6f70819"


class LeverProfile(RodeoProfile):
    name = "lever-fake"
    phases = ["vms"]
    vm_names = ["web"]
    ansible_phases = frozenset(["vms"])
    lever_vms = True

    def lever_stack(self, cfg, stack_id):
        stack = copy.deepcopy(STACK)
        stack["id"] = stack_id
        return stack


@pytest.fixture
def lever_profile(monkeypatch):
    profile = LeverProfile()
    monkeypatch.setitem(_REGISTRY, "lever-fake", profile)
    return profile


def cfg(**extra):
    return {"type": "lever-fake", "name": "lv-plan", "ansible": {"inventory": "inv"}, **extra}


# ---- the flag -------------------------------------------------------------

def test_default_is_ansible():
    assert provisioner({}) == "ansible"
    assert provisioner({"provisioner": "lever"}) == "lever"


def test_unknown_value_is_refused():
    with pytest.raises(ConfigError, match="Invalid provisioner 'terraform'"):
        _validate_provisioner({"provisioner": "terraform"}, "baremetal")


def test_lever_is_refused_on_instruqt(lever_profile):
    with pytest.raises(ConfigError, match="instruqt"):
        _validate_provisioner(cfg(provisioner="lever"), "instruqt")


@pytest.mark.parametrize("type_name", ["rancher", "suse-virt", "suse-edge", "no-such-type"])
def test_lever_is_refused_on_profiles_without_a_lever_path(type_name):
    with pytest.raises(ConfigError, match="not available for type"):
        _validate_provisioner({"type": type_name, "provisioner": "lever"}, "baremetal")


def test_no_bundled_profile_has_lever_yet():
    for name in ("rancher", "suse-virt", "suse-edge", "suse-telco"):
        assert get_profile(name).lever_vms is False


def test_lever_is_accepted_on_a_profile_with_a_lever_path(lever_profile):
    _validate_provisioner(cfg(provisioner="lever"), "baremetal")
    _validate_provisioner(cfg(provisioner="lever"), "remote")


def test_ansible_is_accepted_everywhere():
    _validate_provisioner({"type": "rancher"}, "instruqt")
    _validate_provisioner({"type": "rancher", "provisioner": "ansible"}, "baremetal")


# ---- phase dispatch -------------------------------------------------------

def _dispatch(profile, conf, monkeypatch):
    calls = []

    def fake_ansible(self, tags, vars_file, extra_vars=None):
        calls.append(("ansible", tags, extra_vars))
        self._last_rc = 0
        return iter(())

    def fake_lever(self, prof, vars_file):
        calls.append(("lever", prof.name))
        self._last_rc = 0
        return iter(())

    monkeypatch.setattr(DeployRunner, "stream_ansible", fake_ansible)
    monkeypatch.setattr(DeployRunner, "stream_lever_vms", fake_lever)
    r = DeployRunner(conf, Path("."), install_collections=False, reconcile=False)
    drain(profile.run_phase("vms", r, Path("/dev/null")))
    return calls


def test_vms_goes_to_ansible_by_default(lever_profile, monkeypatch):
    assert _dispatch(lever_profile, cfg(), monkeypatch) == [("ansible", "vms", None)]


def test_vms_goes_to_lever_when_asked(lever_profile, monkeypatch):
    assert _dispatch(lever_profile, cfg(provisioner="lever"), monkeypatch) == [("lever", "lever-fake")]


def test_stream_ansible_passes_extra_vars_as_json(monkeypatch):
    seen = []
    monkeypatch.setattr(DeployRunner, "_stream_subprocess", lambda self, cmd: seen.append(cmd) or iter(()))
    r = DeployRunner(cfg(), Path("/r"), install_collections=False, reconcile=False)
    drain(r.stream_ansible("vms", Path("/v.yml"), {"lever_provisioned": True}))
    drain(r.stream_ansible("vms", Path("/v.yml")))
    assert seen[0][-2:] == ["-e", json.dumps({"lever_provisioned": True})]
    assert seen[1][-2:] == ["-e", "@/v.yml"]


# ---- the lever vms phase ----------------------------------------------------

@pytest.fixture
def lever_run(lever_profile, monkeypatch):
    """stream_lever_vms with Ansible, the state and libvirt replaced."""
    import rodeo.lever.apply as apply_mod

    log = {"ansible": [], "apply": []}

    def fake_ansible(self, tags, vars_file, extra_vars=None):
        log["ansible"].append(extra_vars)
        self._last_rc = log.get("ansible_rc", 0)
        return iter(())

    def fake_apply(stack, backend, writer, **kw):
        log["apply"].append(stack)
        if "apply_error" in log:
            raise log["apply_error"]
        return log.get("report", {"actions": [], "reboot_needed": [], "restart_needed": []})

    monkeypatch.setattr(DeployRunner, "stream_ansible", fake_ansible)
    monkeypatch.setattr(apply_mod, "apply", fake_apply)
    monkeypatch.setattr(lab_inventory, "stack_id", lambda plan: SID)

    def run():
        r = DeployRunner(cfg(provisioner="lever"), Path("."), install_collections=False, reconcile=False)
        events, _ = drain(r.stream_lever_vms(lever_profile, Path("/dev/null")))
        return r._last_rc, [e.line for e in events if isinstance(e, LogLine)]

    log["run"] = run
    return log


def test_lever_phase_runs_ansible_payload_then_apply(lever_run):
    lever_run["report"] = {
        "actions": [{"kind": "network", "name": "app-lab", "action": "create"},
                    {"kind": "domain", "name": "app-web", "action": "create"}],
        "reboot_needed": ["app-db"], "restart_needed": ["app-lab"],
    }
    rc, lines = lever_run["run"]()
    assert rc == 0
    assert lever_run["ansible"] == [{"lever_provisioned": True}]
    assert lever_run["apply"][0]["id"] == SID
    assert "  lever: create network app-lab" in lines
    assert "  lever: create domain app-web" in lines
    assert any("app-db" in line and "reboot" in line for line in lines)
    assert any("app-lab" in line and "restart" in line for line in lines)


def test_lever_phase_says_when_nothing_changes(lever_run):
    rc, lines = lever_run["run"]()
    assert rc == 0 and "  lever: nothing to change" in lines


def test_lever_phase_stops_when_ansible_fails(lever_run):
    lever_run["ansible_rc"] = 2
    rc, _ = lever_run["run"]()
    assert rc == 2 and lever_run["apply"] == []


def test_lever_phase_fails_on_apply_error(lever_run):
    from rodeo.lever.errors import LeverError

    lever_run["apply_error"] = LeverError("conflict, nothing changed: domain app-web is held by x")
    rc, lines = lever_run["run"]()
    assert rc == 1
    assert any("✗  lever apply: LeverError: conflict" in line for line in lines)


def test_lever_phase_checks_the_stack_before_apply(lever_run, lever_profile, monkeypatch):
    monkeypatch.setattr(LeverProfile, "lever_stack", lambda self, c, sid: {"v": "0.2"})
    rc, lines = lever_run["run"]()
    assert rc == 1 and lever_run["apply"] == []
    assert any("stack is invalid" in line for line in lines)


# ---- phase cache key --------------------------------------------------------

def test_lever_changes_the_vms_phase_key_only(lever_profile, monkeypatch):
    keys = {}
    monkeypatch.setattr(runner_mod, "is_phase_done", lambda phase, plan, key: keys.setdefault(phase, key) and False)
    monkeypatch.setattr(runner_mod, "mark_phase_done", lambda *a, **k: None)
    monkeypatch.setattr(DeployRunner, "_write_vars_file", lambda self: Path("/dev/null"))
    monkeypatch.setattr(DeployRunner, "_write_lab_inventory", lambda self: iter(()))
    monkeypatch.setattr(LeverProfile, "run_phase", lambda self, p, r, v: iter(()))

    for conf, want in ((cfg(), None), (cfg(provisioner="lever"), "lever")):
        keys.clear()
        events, _ = drain(DeployRunner(conf, Path("."), install_collections=False, reconcile=False).run())
        assert isinstance(events[-1], DeployComplete)
        assert keys["vms"] == want


# ---- rodeo up --provisioner and the Ansible role ------------------------------

def test_up_saves_provisioner_in_the_plan(tmp_path):
    from rodeo.commands.up_cmd import _save_provisioner

    plan = tmp_path / "rodeo-plan.yaml"
    plan.write_text(yaml.dump({"type": "rancher", "name": "lab"}))
    _save_provisioner(tmp_path, "lever")
    assert yaml.safe_load(plan.read_text())["provisioner"] == "lever"
    _save_provisioner(tmp_path, "ansible")
    assert yaml.safe_load(plan.read_text())["provisioner"] == "ansible"


def test_up_keeps_a_trusted_lab_trusted(tmp_path):
    from rodeo.commands.up_cmd import _save_provisioner
    from rodeo.config import is_lab_trusted, trust_lab

    (tmp_path / "rodeo-plan.yaml").write_text(yaml.dump({"type": "rancher", "name": "lab"}))
    trust_lab(tmp_path)
    _save_provisioner(tmp_path, "lever")
    assert is_lab_trusted(tmp_path)


def test_up_has_the_provisioner_option():
    from click.testing import CliRunner

    from rodeo.commands.up_cmd import up_cmd

    out = CliRunner().invoke(up_cmd, ["--help"]).output
    assert "--provisioner [ansible|lever]" in out


def test_vms_role_skips_infra_tasks_under_lever():
    main = Path(__file__).parent.parent / "rodeo/data/ansible/roles/vms/tasks/main.yml"
    tasks = yaml.safe_load(main.read_text())
    guard = "not (lever_provisioned | default(false) | bool)"
    by_file = {t["ansible.builtin.import_tasks"]: t.get("when") for t in tasks}
    assert by_file == {
        "storage_setup.yml": guard,
        "network_setup.yml": guard,
        "images.yml": None,
        "vm_setup.yml": guard,
        "dns.yml": None,
    }
