"""#476: a host belongs to one rodeo; numbered copies of it (`instance: N`) share the host."""
from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest
import yaml
from click.testing import CliRunner

from rodeo import host_lock
from rodeo.cli import cli
from rodeo.commands import clean as clean_mod
from rodeo.config import ConfigError
from rodeo.providers import remote_host, remote_up

ANA, BOB = "ana@suse.com", "bob@suse.com"


def _copy(n, rodeo="smlm-workshop", **extra):
    name = f"{rodeo}-{n}" if n else rodeo
    return {"name": name, "type": "lab-in-a-box", "instance": n, **extra}


def _deploy(cfg):
    with host_lock.hold_for_deploy(cfg):
        pass


def _refused(cfg):
    with pytest.raises(host_lock.HostBusy) as err:
        _deploy(cfg)
    assert err.value.exit_code == 75
    return str(err.value)


@pytest.fixture(autouse=True)
def ana(monkeypatch):
    monkeypatch.setenv("RODEO_OWNER", ANA)


def test_numbered_copies_of_one_rodeo_share_the_host():
    for n in (1, 2, 0, 3):
        _deploy(_copy(n))
    text = host_lock.describe(host_lock.read_record())
    assert all(f"smlm-workshop-{n}" in text for n in (1, 2, 3)) and ANA in text


def test_another_rodeo_is_refused_beside_the_copies():
    _deploy(_copy(1))
    assert "smlm-workshop" in _refused(_copy(1, rodeo="other-lab"))
    _refused({"name": "lab1", "type": "rancher"})


def test_a_stranger_cannot_add_a_copy_but_a_co_owner_can(monkeypatch):
    _deploy(_copy(1, lab={"co_owners": ["carl@suse.com"]}))
    monkeypatch.setenv("RODEO_OWNER", BOB)
    assert ANA in _refused(_copy(2))
    monkeypatch.setenv("RODEO_OWNER", "carl@suse.com")
    _deploy(_copy(2))


def test_instance_shares_the_host_only_for_lab_in_a_box():
    """No other lab type has copies, so `instance:` must not be a way around the lock."""
    _deploy({"name": "lab-1", "type": "rancher", "instance": 1})
    _refused({"name": "lab-2", "type": "rancher", "instance": 2})


def test_a_copy_must_carry_its_number_in_its_name():
    _deploy(_copy(1))
    _refused({"name": "something-else", "type": "lab-in-a-box", "instance": 2})


def test_two_copies_may_deploy_at_once_but_not_the_same_copy():
    with host_lock.hold_for_deploy(_copy(1)):
        with host_lock.hold_for_deploy(_copy(2)):
            _refused(_copy(1))
            _refused(_copy(2))
        _refused(_copy(1))  # the end of copy 2 does not end copy 1
        _deploy(_copy(2))


def test_copies_started_together_are_all_recorded():
    gate, errors = threading.Barrier(4), []

    def go(n):
        gate.wait()
        try:
            _deploy(_copy(n))
        except Exception as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    threads = [threading.Thread(target=go, args=(n,)) for n in (1, 2, 3, 4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    text = host_lock.describe(host_lock.read_record())
    assert all(f"smlm-workshop-{n}" in text for n in (1, 2, 3, 4))


# --- clean ---------------------------------------------------------------------------------

@pytest.fixture
def clean(tmp_path, monkeypatch):
    """Run `rodeo clean` for a cfg, with libvirt faked: .unmarked are VMs clean skips."""
    fake = SimpleNamespace(unmarked=[])
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(clean_mod, "is_root", lambda: True)
    monkeypatch.setattr(clean_mod, "_select_vms", lambda *a, **k: (
        [], [f"{vm}: no rodeo mark" for vm in fake.unmarked], set()))
    monkeypatch.setattr(clean_mod, "_protected_objects", lambda *a, **k: [])
    monkeypatch.setattr(clean_mod, "_destroy_lever_stacks", lambda *a, **k: False)
    monkeypatch.setattr(clean_mod, "_destroy_labinabox_lab", lambda cfg: True)
    monkeypatch.setattr(clean_mod, "LibvirtDriver", lambda *a: (_ for _ in ()).throw(RuntimeError("no libvirt")))
    monkeypatch.setattr(clean_mod.subprocess, "run",
                        lambda *a, **k: SimpleNamespace(returncode=0, stdout="", stderr=""))

    def run(cfg, *args):
        full = {"config_dir": str(tmp_path), "storage": {"image_dir": str(tmp_path / "img")},
                "libvirt": {"uri": "qemu:///system"}, **cfg}
        monkeypatch.setattr(clean_mod, "load_config", lambda *a, **k: full)
        return CliRunner().invoke(cli, ["clean", "--yes", "--hard", *args])

    fake.run = run
    return fake


def test_the_host_is_free_only_after_the_last_copy_is_cleaned(clean):
    _deploy(_copy(1))
    _deploy(_copy(2))
    assert clean.run(_copy(1)).exit_code == 0
    text = host_lock.describe(host_lock.read_record())
    assert "smlm-workshop-2" in text and "smlm-workshop-1" not in text
    _refused(_copy(1, rodeo="other-lab"))
    assert clean.run(_copy(2)).exit_code == 0
    assert host_lock.read_record() is None


def test_cleaning_one_copy_does_not_wait_for_another_that_deploys(clean):
    _deploy(_copy(1))
    with host_lock.hold_for_deploy(_copy(2)):
        assert clean.run(_copy(1)).exit_code == 0
        assert clean.run(_copy(2)).exit_code == 75
        assert clean.run(_copy(1), "--all").exit_code == 75  # --all removes every copy
    assert "smlm-workshop-2" in host_lock.describe(host_lock.read_record())


@pytest.mark.parametrize("here", [{"name": "default"}, {"name": "lab2", "type": "rancher"}])
def test_clean_all_keeps_the_host_of_a_lab_in_a_box_lab_it_did_not_destroy(clean, here):
    _deploy(_copy(0))
    clean.unmarked = ["mlm.rodeo.lab"]
    res = clean.run(here, "--all")
    assert host_lock.read_record() is not None, res.output
    assert "smlm-workshop" in res.output and "rodeo clean" in res.output


def test_clean_all_ignores_foreign_vms_of_other_lab_types(clean):
    _deploy({"name": "lab1", "type": "rancher"})
    clean.unmarked = ["someone-elses-vm"]
    assert clean.run({"name": "lab1", "type": "rancher"}, "--all").exit_code == 0
    assert host_lock.read_record() is None


# --- rodeo up --target remote ----------------------------------------------------------------

@pytest.fixture
def kvm_host(tmp_path, monkeypatch):
    """A fake KVM host: .record is its host record, .rc what `rodeo up` there exits with."""
    fake = SimpleNamespace(record=None, rc=0, shipped=False, commands=[])

    def run_remote(_inv, _host, argv, *, stdin=None, **_kw):
        text = " ".join(argv)
        fake.commands.append(text)
        if stdin is not None or "rodeo up" in text:
            fake.shipped = fake.shipped or stdin is not None
            return SimpleNamespace(rc=fake.rc, ok=fake.rc == 0, stdout="", stderr="")
        if "uname" in text:
            return SimpleNamespace(rc=0, ok=True, stdout="x86_64\n", stderr="")
        out = yaml.safe_dump(fake.record) if fake.record else ""
        return SimpleNamespace(rc=0, ok=True, stdout=out, stderr="")

    monkeypatch.setattr(remote_up, "run_remote", run_remote)
    lab = tmp_path / "lab"
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text("name: lab1\ntype: rancher\n")
    cfg = {"name": "lab1", "type": "rancher", "deployment_target": "remote", "remote_host": {"host": "kvm-01"}}
    fake.up = lambda: remote_host.execute_remote_up(cfg, plan_dir=lab)
    return fake


def _record_of(cfg, owner, monkeypatch):
    monkeypatch.setenv("RODEO_OWNER", owner)
    _deploy(cfg)
    record = host_lock.read_record()
    host_lock.record_path().unlink()
    monkeypatch.setenv("RODEO_OWNER", ANA)
    return json.loads(json.dumps(record, default=str))


def test_a_remote_deploy_sends_who_asks(kvm_host):
    kvm_host.up()
    up = next(c for c in kvm_host.commands if "rodeo up" in c)
    assert f"--owner={ANA}" in up or f"--owner {ANA}" in up


def test_a_remote_deploy_needs_an_owner_before_it_connects(kvm_host, monkeypatch):
    monkeypatch.delenv("RODEO_OWNER")
    with pytest.raises(ConfigError, match="owner"):
        kvm_host.up()
    assert not kvm_host.commands


@pytest.mark.parametrize("lab, owner", [("lab2", ANA), ("lab1", BOB)])
def test_a_busy_remote_host_is_refused_before_anything_is_sent(kvm_host, monkeypatch, lab, owner):
    kvm_host.record = _record_of({"name": lab, "type": "rancher"}, owner, monkeypatch)
    with pytest.raises(host_lock.HostBusy) as err:
        kvm_host.up()
    assert err.value.exit_code == 75 and lab in str(err.value) and owner in str(err.value)
    assert not kvm_host.shipped


def test_a_refusal_by_the_remote_host_itself_exits_75(kvm_host):
    kvm_host.rc = 75
    with pytest.raises(host_lock.HostBusy) as err:
        kvm_host.up()
    assert err.value.exit_code == 75 and "sudo" not in str(err.value)


def test_the_cloud_script_carries_no_owner():
    script = remote_up.remote_up_script(lab_dir="/root/rodeo-lab", profile=None, target="aws")
    assert "--owner" not in script
