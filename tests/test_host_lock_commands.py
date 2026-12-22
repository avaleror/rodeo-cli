"""#476: the commands take, show and free the host record."""
from __future__ import annotations

import contextlib
import json

import pytest
import yaml
from click.testing import CliRunner

from rodeo import host_lock
from rodeo.cli import cli
from rodeo.commands import clean as clean_mod
from rodeo.commands import deploy as deploy_mod
from rodeo.commands import status as status_mod
from rodeo.commands import up_cmd as up_mod
from rodeo.config import ConfigError

OWNER = "ana@suse.com"


@pytest.fixture(autouse=True)
def host(tmp_path, monkeypatch, trusted_labs):
    monkeypatch.setenv("RODEO_OWNER", OWNER)
    monkeypatch.chdir(tmp_path)
    for mod in (deploy_mod, clean_mod, up_mod):
        monkeypatch.setattr(mod, "is_root", lambda: True)
    monkeypatch.setattr(up_mod, "run_preflight", lambda *a, **k: True)
    monkeypatch.setattr(deploy_mod, "run_preflight", lambda *a, **k: True)
    monkeypatch.setattr("rodeo.hostos.kvm_host_problem", lambda: "")
    monkeypatch.setattr(clean_mod, "_select_vms", lambda *a, **k: ([], [], set()))
    monkeypatch.setattr(clean_mod, "_protected_objects", lambda *a, **k: [])
    monkeypatch.setattr(clean_mod, "_destroy_lever_stacks", lambda *a, **k: False)
    monkeypatch.setattr(clean_mod, "LibvirtDriver", _NoLibvirt)
    monkeypatch.setattr(clean_mod.subprocess, "run", lambda *a, **k: _Done())
    return tmp_path


class _Done:
    returncode, stdout, stderr = 0, "", ""


class _NoLibvirt:
    def __init__(self, *_a):
        raise RuntimeError("no libvirt in tests")


def _lab(tmp_path, name="lab1", **extra):
    lab = tmp_path / name
    lab.mkdir(exist_ok=True)
    (lab / "rodeo-plan.yaml").write_text(yaml.safe_dump({
        "name": name, "type": "rancher", "deployment_target": "baremetal",
        "storage": {"image_dir": str(tmp_path / "images")},
        "credentials": {k: "Secret12345678" for k in (
            "rancher_admin_password", "harvester_os_password", "harvester_admin_password",
            "gitea_admin_password", "harvester_token")},
        **extra}))
    return lab


def _take(lab="lab1", owner=OWNER, co=()):
    with host_lock.acquire(lab, owner, co):
        pass


def _run(*args):
    return CliRunner().invoke(cli, [str(a) for a in args])


def _deploy(lab):
    return _run("deploy", "--no-tui", "--config-dir", lab)


def test_deploy_holds_the_host_and_records_the_plans_co_owners(host, monkeypatch):
    seen = {}
    monkeypatch.setattr(deploy_mod, "execute_deploy",
                        lambda *a, **k: seen.update(host_lock.read_record()) or 3)
    res = _deploy(_lab(host, lab={"co_owners": ["carl@suse.com"]}))
    assert res.exit_code == 3, res.output
    assert host_lock.running_pid(seen) and seen["log"].endswith("lab1.log")
    after = host_lock.read_record()  # a failed deploy keeps the host
    assert (after["lab"], after["owner"], after["co_owners"], after["pid"]) == (
        "lab1", OWNER, ["carl@suse.com"], None)


def test_deploy_of_another_lab_exits_75_before_preflight(host, monkeypatch):
    _take("lab2", "bob@suse.com")
    monkeypatch.setattr(deploy_mod, "run_preflight", lambda *a, **k: pytest.fail("preflight ran"))
    res = _deploy(_lab(host))
    assert res.exit_code == 75
    assert "lab2" in res.output and "bob@suse.com" in res.output


def test_deploy_without_an_owner_says_how_to_set_it(host, monkeypatch):
    monkeypatch.delenv("RODEO_OWNER")
    res = _deploy(_lab(host))
    assert res.exit_code == 1 and "config.yaml" in res.output.replace("\n", "")
    assert host_lock.read_record() is None


@pytest.mark.parametrize("target", ["baremetal", "aws"])
def test_a_cloud_host_takes_no_record_and_needs_no_owner(monkeypatch, target):
    monkeypatch.delenv("RODEO_OWNER")
    monkeypatch.setattr(host_lock, "on_cloud_machine", lambda: True)
    cfg = {"name": "lab1", "deployment_target": target}
    host_lock.check_deploy(cfg)
    with host_lock.hold_for_deploy(cfg):
        assert host_lock.read_record() is None


def test_a_cloud_target_in_the_plan_does_not_skip_the_lock_on_bare_metal():
    _take("lab2", "bob@suse.com")
    with pytest.raises(host_lock.HostBusy):
        host_lock.check_deploy({"name": "lab1", "deployment_target": "aws"})


def test_up_holds_the_host_until_content_and_player_are_done(host, monkeypatch):
    running = []
    monkeypatch.setattr(up_mod, "execute_deploy", lambda *a, **k: 0)
    monkeypatch.setattr(up_mod, "_ensure_aws_cli", lambda *a: None)
    monkeypatch.setattr(up_mod, "_apply_content", lambda *a: None)
    monkeypatch.setattr(up_mod, "_install_player",
                        lambda *a: running.append(host_lock.running_pid(host_lock.read_record())))
    with pytest.raises(SystemExit) as end:
        up_mod._deploy(_lab(host), assume_yes=True)
    assert end.value.code == 0 and running[0]
    assert host_lock.running_pid(host_lock.read_record()) is None


def test_clean_frees_the_host(host):
    _take()
    res = _run("clean", "--yes", "--hard", "--config-dir", _lab(host))
    assert res.exit_code == 0, res.output
    assert host_lock.read_record() is None


def test_clean_of_another_lab_keeps_the_record(host):
    _take("lab2")
    res = _run("clean", "--yes", "--hard", "--config-dir", _lab(host))
    assert res.exit_code == 0, res.output
    assert host_lock.read_record()["lab"] == "lab2"


@pytest.mark.parametrize("extra", [[], ["--all"]])
def test_clean_by_a_stranger_or_during_a_deploy_removes_nothing(host, monkeypatch, extra):
    monkeypatch.setattr(clean_mod, "_select_vms", lambda *a, **k: pytest.fail("clean went on"))
    lab = _lab(host)
    with host_lock.acquire("lab1", OWNER):
        assert _run("clean", "--yes", "--config-dir", lab, *extra).exit_code == 75
    monkeypatch.setenv("RODEO_OWNER", "bob@suse.com")
    res = _run("clean", "--yes", "--config-dir", lab, *extra)
    assert res.exit_code == 75 and OWNER in res.output
    assert host_lock.read_record()["lab"] == "lab1"


def test_clean_that_leaves_a_vm_keeps_the_host(host, monkeypatch):
    _take()
    monkeypatch.setattr(clean_mod, "_select_vms",
                        lambda *a, **k: ([("rancher", "rancher", "lab1")], [], set()))
    res = _run("clean", "--yes", "--hard", "--config-dir", _lab(host))
    assert "host not freed" in res.output
    assert host_lock.read_record() is not None


def test_clean_on_a_host_without_a_record_needs_no_owner(host, monkeypatch):
    monkeypatch.delenv("RODEO_OWNER")
    assert _run("clean", "--yes", "--hard", "--config-dir", _lab(host)).exit_code == 0


def test_status_shows_the_host_and_is_never_blocked(host, monkeypatch):
    monkeypatch.delenv("RODEO_OWNER")
    monkeypatch.setattr(status_mod, "status_report", lambda cfg: {"vip": "", "vms": []})
    _take("lab2", "bob@suse.com")
    lab = _lab(host)
    text = _run("status", "--config-dir", lab)
    assert text.exit_code == 0 and "lab2" in text.output and "bob@suse.com" in text.output
    out = json.loads(_run("status", "--output", "json", "--config-dir", lab).output)
    assert (out["host"]["lab"], out["host"]["owner"], out["host"]["pid"]) == ("lab2", "bob@suse.com", None)
    host_lock.record_path().write_text("]broken")
    assert _run("status", "--config-dir", lab).exit_code == 0


def test_a_damaged_record_never_counts_as_a_free_host():
    path = host_lock.record_path()
    path.parent.mkdir()
    path.write_text("")
    with pytest.raises(ConfigError, match="damaged"):
        with host_lock.acquire("lab1", OWNER):
            pass


def test_a_co_owner_cannot_change_the_co_owners():
    _take(co=["carl@suse.com"])
    _take(owner="carl@suse.com", co=["eve@suse.com"])
    assert host_lock.read_record()["co_owners"] == ["carl@suse.com"]
    _take(co=[])
    assert host_lock.read_record()["co_owners"] == []


def test_a_reused_pid_of_another_program_is_not_a_running_deploy():
    assert host_lock.running_pid({"pid": 1}) is None


def test_bad_co_owners_are_refused():
    with pytest.raises(ConfigError, match="co_owners"):
        host_lock.plan_co_owners({"lab": {"co_owners": "carl@suse.com"}})


def test_the_env_owner_survives_the_sudo_re_exec(host, monkeypatch):
    argv = []

    def relaunch(args):
        argv.extend(args)
        raise SystemExit(0)

    monkeypatch.setattr(deploy_mod, "is_root", lambda: False)
    monkeypatch.setattr(deploy_mod, "ensure_root", relaunch)
    _run("deploy")
    assert argv[-1] == f"--owner={OWNER}"
    monkeypatch.setenv("RODEO_OWNER", "someone-else")
    monkeypatch.setattr(deploy_mod, "is_root", lambda: True)
    monkeypatch.setattr(deploy_mod, "execute_deploy", lambda *a, **k: 0)
    res = _run("deploy", "--no-tui", "--config-dir", _lab(host), argv[-1])
    assert res.exit_code == 0, res.output
    assert host_lock.read_record()["owner"] == OWNER


def test_two_deploys_at_once_only_one_wins():
    import threading

    gate, results = threading.Barrier(4), []

    def go():
        gate.wait()
        try:
            cm = host_lock.acquire("lab1", OWNER)
            cm.__enter__()
            results.append(cm)
        except host_lock.HostBusy:
            results.append(None)

    threads = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    won = [cm for cm in results if cm]
    assert len(won) == 1 and len(results) == 4
    with contextlib.suppress(StopIteration):
        won[0].__exit__(None, None, None)


def test_a_deploy_that_starts_during_the_clean_prompt_stops_clean(host, monkeypatch):
    _take()
    deploys = []

    def answer(*_a, **_k):
        deploys.append(host_lock.acquire("lab1", OWNER))
        deploys[0].__enter__()

    monkeypatch.setattr(clean_mod.click, "confirm", answer)
    monkeypatch.setattr(clean_mod, "_destroy_lever_stacks", lambda *a, **k: pytest.fail("clean went on"))
    res = _run("clean", "--hard", "--config-dir", _lab(host))
    assert res.exit_code == 75 and "deploy" in res.output
    assert host_lock.running_pid(host_lock.read_record())  # the deploy still holds the host
    deploys[0].__exit__(None, None, None)


def test_a_deploy_that_starts_mid_clean_is_refused(host, monkeypatch):
    _take()
    refused = []

    def mid_clean(*_a, **_k):
        with pytest.raises(host_lock.HostBusy) as err:
            with host_lock.acquire("lab1", OWNER):
                pass
        refused.append(str(err.value))
        return False

    monkeypatch.setattr(clean_mod, "_destroy_lever_stacks", mid_clean)
    res = _run("clean", "--yes", "--hard", "--config-dir", _lab(host))
    assert res.exit_code == 0, res.output
    assert "a clean of lab 'lab1'" in refused[0]
    assert host_lock.read_record() is None


def test_a_clean_that_fails_lets_go_of_the_host_but_keeps_the_lab(host, monkeypatch):
    _take()

    def boom(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(clean_mod, "_destroy_lever_stacks", boom)
    assert _run("clean", "--yes", "--hard", "--config-dir", _lab(host)).exit_code == 1
    record = host_lock.read_record()
    assert record["lab"] == "lab1" and record["pid"] is None


@pytest.mark.parametrize("rc", [1, 0])
def test_a_failed_lab_in_a_box_destroy_keeps_the_host_and_lab_json(host, monkeypatch, rc):
    _take()
    lab = _lab(host)
    lab_json = lab / ".labinabox" / "lab.json"
    lab_json.parent.mkdir()
    lab_json.write_text(json.dumps({"nodes": {"a.rodeo.lab": {}}, "common": {}}))
    (host / "bin").mkdir()
    (host / "bin" / "destroy_lab.py").write_text("")
    monkeypatch.setattr("rodeo.labinabox_host.LIAB_BIN", host / "bin")
    monkeypatch.setattr("rodeo.labinabox_host.effective_mode", lambda cfg: "managed")
    monkeypatch.setattr("rodeo.labinabox_host.teardown_commands", lambda *a: [])
    monkeypatch.setattr("rodeo.inventory.build_inventory", lambda cfg: {})
    monkeypatch.setattr("rodeo.engine.labinabox_phase.ETC_HOSTS", host / "no-hosts")
    monkeypatch.setattr(clean_mod, "load_config", lambda *a, **k: {
        "name": "lab1", "type": "lab-in-a-box", "config_dir": str(lab),
        "storage": {"image_dir": str(host / "images")}, "libvirt": {"uri": "qemu:///system"}})

    def run(cmd, **_k):
        done = _Done()
        done.returncode = rc if "destroy_lab.py" in str(cmd[0]) else 0
        return done

    monkeypatch.setattr(clean_mod.subprocess, "run", run)
    res = _run("clean", "--yes", "--hard", "--config-dir", lab)
    assert res.exit_code == rc, res.output
    assert (host_lock.read_record() is not None) == bool(rc) == lab_json.exists()
    assert ("Clean complete" in res.output) == (rc == 0)


def test_the_env_owner_survives_the_tmux_re_exec(monkeypatch):
    argv = []

    def wrap(_session, args=None):
        argv.extend(args or [])
        raise SystemExit(0)

    monkeypatch.setattr(up_mod, "in_tmux", lambda: False)
    monkeypatch.setattr(up_mod, "tmux_available", lambda: True)
    monkeypatch.setattr(up_mod, "_detect_target", lambda: "baremetal")
    monkeypatch.setattr(up_mod, "ensure_tmux_session", wrap)
    _run("up")
    assert argv[-1] == f"--owner={OWNER}"
