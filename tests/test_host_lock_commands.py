"""#476: the commands take, show and free the host record."""
from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
from types import SimpleNamespace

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
from rodeo.providers import remote_host, remote_up

OWNER = "ana@suse.com"
REAL_SELECT_VMS = clean_mod._select_vms  # the host fixture replaces it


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


def _entry(record, copy="lab1"):
    return record["copies"][copy]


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
    assert host_lock.running_pid(_entry(seen)) and _entry(seen)["log"].endswith("lab1.log")
    after = host_lock.read_record()  # a failed deploy keeps the host
    assert (after["lab"], after["owner"], after["co_owners"], _entry(after)["pid"]) == (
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
                        lambda *a: running.append(host_lock.running_pid(_entry(host_lock.read_record()))))
    with pytest.raises(SystemExit) as end:
        up_mod._deploy(_lab(host), assume_yes=True)
    assert end.value.code == 0 and running[0]
    assert host_lock.running_pid(_entry(host_lock.read_record())) is None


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
    assert (out["host"]["lab"], out["host"]["owner"]) == ("lab2", "bob@suse.com")
    assert _entry(out["host"], "lab2")["pid"] is None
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
    assert host_lock.running_pid(_entry(host_lock.read_record()))  # the deploy still holds the host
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
    assert record["lab"] == "lab1" and _entry(record)["pid"] is None


@pytest.mark.parametrize("rc", [1, 0])
def test_a_failed_lab_in_a_box_destroy_keeps_the_host_and_lab_json(host, monkeypatch, rc):
    _take(host_lock.Lab("lab1", "lab1", "lab-in-a-box"))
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


# --- numbered copies (second round) ---------------------------------------------------------

def _copy(n, lab_dir=None, rodeo="smlm-workshop"):
    cfg = {"name": f"{rodeo}-{n}" if n else rodeo, "type": "lab-in-a-box", "instance": n}
    return {**cfg, "config_dir": str(lab_dir)} if lab_dir else cfg


def _hold(cfg):
    with host_lock.hold_for_deploy(cfg):
        pass


def _lab_json(lab_dir):
    path = lab_dir / ".labinabox" / "lab.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"nodes": {}}))
    return path


@pytest.fixture
def clean_copy(host, monkeypatch):
    """Run clean for a lab-in-a-box cfg whose destroy succeeds, as on a host without its lab.json."""
    monkeypatch.setattr(clean_mod, "_destroy_labinabox_lab", lambda cfg: True)

    def run(cfg, *args):
        full = {"storage": {"image_dir": str(host / "images")},
                "libvirt": {"uri": "qemu:///system"}, **cfg}
        monkeypatch.setattr(clean_mod, "load_config", lambda *a, **k: full)
        return _run("clean", "--yes", "--hard", *args)

    return run


def test_the_record_keeps_each_copys_directory_and_log(host):
    _hold(_copy(1, host / "one"))
    _hold(_copy(2, host / "two"))
    copies = host_lock.read_record()["copies"]
    assert [c["dir"] for c in copies.values()] == [str(host / "one"), str(host / "two")]
    assert copies["smlm-workshop-2"]["log"].endswith("smlm-workshop-2.log")


def test_two_copies_cannot_share_a_directory(host):
    _hold(_copy(1, host / "one"))
    with pytest.raises(host_lock.HostBusy, match="own directory"):
        _hold(_copy(2, host / "one"))


def test_a_lab_of_another_type_with_the_same_name_is_another_rodeo():
    _hold(_copy(0))
    with pytest.raises(host_lock.HostBusy):
        _hold({"name": "smlm-workshop", "type": "rancher"})


def test_a_clean_from_another_directory_never_frees_the_copy(host, clean_copy):
    _lab_json(host / "one")
    _hold(_copy(1, host / "one"))
    with pytest.raises(host_lock.HostBusy, match="one"):
        _hold(_copy(1, host / "two"))
    for args in ([], ["--all"]):
        res = clean_copy(_copy(1, host / "two"), *args)
        assert str(host / "one") in res.output and host_lock.read_record() is not None
    assert clean_copy(_copy(1, host / "one"), "--all").exit_code == 0
    assert host_lock.read_record() is None


@pytest.fixture
def seeded(host, monkeypatch):
    """A real smlm-workshop-1 plan, deployed, with no lab.json; .vms is what libvirt lists."""
    from rodeo.labseed import seed_lab

    lab = host / "smlm-workshop-1"
    seed_lab("smlm-workshop", lab)
    plan = yaml.safe_load((lab / "rodeo-plan.yaml").read_text())
    plan["instance"] = 1
    (lab / "rodeo-plan.yaml").write_text(yaml.safe_dump(plan))
    cfg = clean_mod.load_config("rodeo-plan.yaml", config_dir=str(lab))
    fake = SimpleNamespace(vms=[], dir=lab, cfg=cfg)

    class Libvirt(contextlib.nullcontext):
        def __init__(self, _uri):
            if fake.vms is None:
                raise RuntimeError("libvirt is down")
            super().__init__(self)
            self.conn = SimpleNamespace(
                listAllDomains=lambda: [SimpleNamespace(name=lambda n=n: n) for n in fake.vms])

        def __getattr__(self, _name):  # networks: nothing to check here
            return lambda *a, **k: None

    monkeypatch.setattr(clean_mod, "LibvirtDriver", Libvirt)
    _hold(cfg)
    return fake


@pytest.mark.parametrize("args", [[], ["--all"]])
@pytest.mark.parametrize("old_dir", [None, "/nowhere/old"])
def test_clean_without_lab_json_never_frees_a_host_whose_vms_still_run(seeded, args, old_dir):
    from rodeo.labinabox import build_lab_json

    if old_dir:  # deployed from a directory that is gone
        record = host_lock.read_record()
        _entry(record, "smlm-workshop-1")["dir"] = old_dir
        host_lock.record_path().write_text(yaml.safe_dump(record))
    vm = next(iter(build_lab_json(seeded.cfg)[0]["nodes"]))
    for vms, said in (([vm, "someone-elses-vm"], vm), (None, "libvirt is down")):
        seeded.vms = vms
        res = _run("clean", "--yes", "--hard", "--config-dir", seeded.dir, *args)
        assert res.exit_code == 1, res.output
        if not (args and vms is None):  # --all stops earlier when libvirt cannot be read
            assert said in res.output.replace("\n", "") or said in res.output.replace("\n", " ")
        assert host_lock.read_record() is not None
    seeded.vms = ["someone-elses-vm"]  # a deploy that failed before it made any VM
    res = _run("clean", "--yes", "--hard", "--config-dir", seeded.dir, *args)
    assert res.exit_code == 0, res.output
    assert host_lock.read_record() is None


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every directory")
def test_a_lab_directory_the_user_cannot_read_counts_as_deployed_there(host):
    closed = host / "closed"
    _hold(_copy(1, closed / "lab"))
    closed.mkdir()
    closed.chmod(0)
    try:
        with pytest.raises(host_lock.HostBusy, match="closed"):
            host_lock.check_deploy(_copy(1, host / "mine"))
    finally:
        closed.chmod(0o700)


def test_clean_all_from_one_copy_keeps_the_host_for_the_others_and_says_where(host, clean_copy):
    _hold(_copy(1, host / "one"))
    _hold(_copy(2, host / "two"))
    res = clean_copy(_copy(1, host / "one"), "--all")
    assert list(host_lock.read_record()["copies"]) == ["smlm-workshop-2"]
    assert f"smlm-workshop-2: run `rodeo clean` in {host / 'two'}" in res.output


def test_a_copy_being_cleaned_cannot_deploy_but_another_can(host, monkeypatch, clean_copy):
    _hold(_copy(1))
    seen = []

    def destroy(cfg):
        for n in (1, 3):  # 3 is not in the record yet
            try:
                _hold(_copy(n))
                seen.append(n)
            except host_lock.HostBusy as exc:
                assert "a clean of lab" in str(exc)
        return True

    monkeypatch.setattr(clean_mod, "_destroy_labinabox_lab", destroy)
    assert clean_copy(_copy(1)).exit_code == 0 and seen == [3]
    seen.clear()
    clean_copy(_copy(3), "--all")
    assert seen == []


def test_a_clean_of_a_copy_the_record_does_not_know_holds_it_too(host, monkeypatch, clean_copy):
    _hold(_copy(1))

    def destroy(cfg):
        with pytest.raises(host_lock.HostBusy):
            _hold(_copy(2))
        return True

    monkeypatch.setattr(clean_mod, "_destroy_labinabox_lab", destroy)
    assert clean_copy(_copy(2)).exit_code == 0
    assert list(host_lock.read_record()["copies"]) == ["smlm-workshop-1"]


def test_cleaning_one_copy_keeps_the_default_network_for_the_others(host, clean_copy):
    _hold(_copy(0))
    _hold(_copy(1))
    assert "copy smlm-workshop)" in clean_copy(_copy(1)).output  # instance 0 uses that network
    assert "destroy  libvirt default network" in clean_copy(_copy(0)).output


def test_status_lists_the_copies(host, monkeypatch):
    monkeypatch.setattr(status_mod, "status_report", lambda cfg: {"vip": "", "vms": []})
    _hold(_copy(1))
    _hold(_copy(2))
    out = _run("status", "--config-dir", _lab(host)).output
    assert "smlm-workshop-1 deployed" in out and "smlm-workshop-2 deployed" in out


# --- the probe of a remote host ---------------------------------------------------------------

REMOTE = {"name": "lab1", "type": "rancher", "deployment_target": "remote",
          "remote_host": {"host": "kvm-01"}}


def _bash(*args):
    # Popen: the host fixture replaces subprocess.run.
    proc = subprocess.Popen(["bash", *args], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, err = proc.communicate(timeout=30)
    return proc.returncode, out, err


@pytest.fixture
def kvm_host(host, monkeypatch):
    """The probe script runs for real, in bash, against this test's own record and HOME."""
    fake = SimpleNamespace(sent=[], result=(0, "", ""), banner="Welcome to kvm-01\n")

    def run_remote(_inv, _host, argv, **_kw):
        if "rodeo up" in argv[-1]:
            fake.sent.append(argv[-1])
            rc, out, err = fake.result
            return SimpleNamespace(rc=rc, ok=rc == 0, stdout=out, stderr=err)
        rc, out, err = _bash("-c", argv[-1])
        return SimpleNamespace(rc=rc, ok=rc == 0, stdout=fake.banner + out, stderr=err)

    monkeypatch.setattr(remote_up, "run_remote", run_remote)
    monkeypatch.setattr(remote_up, "host_lab_record_path", host_lock.record_path)
    fake.up = lambda **kw: remote_host.execute_remote_up(REMOTE, **kw)
    return fake


@contextlib.contextmanager
def _rodeo_process():
    """A live process with rodeo in its command line."""
    proc = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()", "rodeo"],
                            stdin=subprocess.PIPE)
    try:
        yield proc.pid
    finally:
        proc.stdin.close()
        proc.wait()


def _set_pid(pid):
    record = host_lock.read_record()
    _entry(record)["pid"] = pid
    host_lock.record_path().write_text(yaml.safe_dump(record))


def test_the_probe_lets_a_free_host_and_a_redeploy_through(kvm_host):
    kvm_host.up()
    _take()
    _set_pid(2 ** 22 + 1)  # a crashed deploy
    kvm_host.up()
    assert len(kvm_host.sent) == 2


def test_the_probe_sees_a_deploy_started_on_the_host_itself(kvm_host):
    _take()
    with _rodeo_process() as pid:
        _set_pid(pid)
        with pytest.raises(host_lock.HostBusy, match=f"kvm-01: a deploy .*pid {pid}"):
            kvm_host.up()
    assert not kvm_host.sent


def test_the_probe_reports_a_running_remote_deploy_as_detach_does_today(kvm_host, host):
    logs = host / ".rodeo" / "logs"
    logs.mkdir(parents=True)
    with _rodeo_process() as pid:
        (logs / "remote-up.pid").write_text(f"{pid} 77\n")
        with pytest.raises(remote_up.AlreadyRunning) as err:
            kvm_host.up(detach=True)
        assert err.value.info == {"state": "already_running", "pid": pid, "host": "primary",
                                  "log": str(logs / "remote-up.log")}
        with pytest.raises(host_lock.HostBusy, match="already running"):
            kvm_host.up()
    assert not kvm_host.sent


@pytest.mark.parametrize("text", ["", "]broken", "lab: lab1\n"])
def test_an_unreadable_record_on_the_host_is_an_error(kvm_host, text):
    path = host_lock.record_path()
    path.parent.mkdir()
    path.write_text(text)
    with pytest.raises(ConfigError, match="host record"):
        kvm_host.up()
    path.unlink()
    path.symlink_to("nowhere")
    with pytest.raises(ConfigError, match="could not read the host record"):
        kvm_host.up()
    assert not kvm_host.sent


def test_the_hosts_own_refusal_is_passed_on(kvm_host):
    said = "this host already runs lab 'lab2' (owner bob@suse.com)"
    kvm_host.result = (75, f"some log\nError: {said}\nAWS_UP_EXIT:75\n", "Warning: ssh noise\n")
    with pytest.raises(host_lock.HostBusy) as err:
        kvm_host.up()
    assert str(err.value) == f"kvm-01: {said}"


def test_a_host_with_an_older_rodeo_says_to_update_it(kvm_host):
    kvm_host.result = (2, "Error: No such option: --owner\nAWS_UP_EXIT:2\n", "")
    with pytest.raises(ConfigError, match="self-update"):
        kvm_host.up()


@pytest.mark.parametrize("detach", [False, True])
def test_up_exits_75_when_the_remote_host_is_busy(host, monkeypatch, kvm_host, detach):
    _take("lab2", "bob@suse.com")
    lab = _lab(host, deployment_target="remote", remote_host={"host": "kvm-01"})
    res = _run("up", "--yes", "--no-tmux", "--dir", lab, *(["--detach"] if detach else []))
    assert res.exit_code == 75, res.output
    assert "kvm-01" in res.output and "bob@suse.com" in res.output and not kvm_host.sent


def test_the_owner_reaches_rodeo_up_inside_the_player_job():
    script = remote_up.remote_up_script(lab_dir="/l", profile=None, target="baremetal",
                                        owner="Ana O'Neil", player="rodeo player setup")
    assert _bash("-n", "-c", script)[0] == 0
    job = next(ln for ln in script.split("; ") if ln.startswith("sh -c "))
    seen = _bash("-c", "rodeo() { printf '<%s>' \"$@\"; }; export -f rodeo; "
                 + job.split(" </dev/null")[0].replace("sh -c", "bash -c", 1))[1]
    assert "<--owner=Ana O'Neil>" in seen and "<player>" in seen


# --- a VM the plan no longer lists, and a copy deployed from another directory ---------------

def _marked(monkeypatch, domains, real_select):
    """libvirt lists *domains* (name: the lab in rodeo's mark, or None); clean removes for real."""
    class Conn:
        def listAllDomains(self):
            return [SimpleNamespace(name=lambda n=n: n) for n in list(domains)]

        def lookupByName(self, name):
            return SimpleNamespace(XMLDesc=lambda: name)

    class Libvirt(contextlib.nullcontext):
        def __init__(self, _uri):
            super().__init__(self)
            self.conn = Conn()

        def undefine(self, name):
            domains.pop(name, None)

        def __getattr__(self, _name):
            return lambda *a, **k: None

    monkeypatch.setattr(clean_mod, "LibvirtDriver", Libvirt)
    monkeypatch.setattr("rodeo.engine.libvirt.plan_from_domain_xml", domains.get)
    monkeypatch.setattr(clean_mod, "_files_in_use", lambda _xml: set())
    monkeypatch.setattr(clean_mod, "_select_vms", real_select)


def test_clean_keeps_the_host_while_a_vm_dropped_from_the_plan_still_runs(host, monkeypatch):
    domains = {"rancher": "lab1", "extra": "lab1", "theirs": "lab9", "unmarked": None}
    _marked(monkeypatch, domains, REAL_SELECT_VMS)
    _take()
    lab = _lab(host, vms={"rancher": {}})
    res = _run("clean", "--yes", "--hard", "--config-dir", lab)
    said = " ".join(res.output.split())
    assert "host not freed" in said and "extra" in said and "rodeo clean --all" in said
    assert "rancher" not in domains and "extra" in domains
    assert host_lock.read_record() is not None
    del domains["extra"]  # other labs' and unmarked VMs do not keep the host
    res = _run("clean", "--yes", "--hard", "--config-dir", lab)
    assert res.exit_code == 0, res.output
    assert host_lock.read_record() is None


def test_nothing_is_sent_for_a_copy_deployed_from_another_directory(host, monkeypatch, kvm_host):
    old, new = host / "one", host / "two"
    lab_json = _lab_json(old)
    _hold(_copy(1, old))

    def up(lab_dir):
        remote = {"host": "kvm-01", "lab_dir": str(lab_dir)}
        remote_host.execute_remote_up(
            {**_copy(1), "deployment_target": "remote", "remote_host": remote})

    with pytest.raises(host_lock.HostBusy, match=f"kvm-01: .*from {old}"):
        up(new)
    assert not kvm_host.sent
    new.symlink_to(old)  # the same directory by another path is not another directory
    up(new)
    new.unlink()
    lab_json.unlink()  # already cleaned there: the copy may move
    up(new)
    assert len(kvm_host.sent) == 2


def test_a_plain_user_cannot_hold_the_lock_that_deploys_wait_for():
    import fcntl

    _take()
    folder = os.open(host_lock.record_path().parent, os.O_RDONLY)  # what any local user can open
    try:
        fcntl.flock(folder, fcntl.LOCK_EX)
        with host_lock._exclusive():
            readable = [p.name for p in host_lock.record_path().parent.iterdir()
                        if p.stat().st_mode & 0o077]
    finally:
        os.close(folder)
    assert readable == [host_lock.record_path().name]
