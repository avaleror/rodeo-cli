"""Contract: registering VMs (lab guests, SVMM guests) over SSH with the lab's registration block."""
import json
import os
import shlex
import subprocess

from click.testing import CliRunner

import rodeo.registration as reg
from rodeo.commands.registration_cmd import registration_cmd

CODE = "GUEST-CODE-123"
ARM = "ARM-CODE-456"
CFG = {"registration": {
    "regcode": {"x86_64": CODE, "aarch64": ARM},
    "products": ["PackageHub/16.0/x86_64"],
    "packages": ["tree"],
}}
TU = ["transactional-update", "--non-interactive"]
TUC = TU + ["--continue"]


class Guest:
    """A fake guest behind the runner: answers the probes, records the commands."""

    def __init__(self, arch="x86_64", transactional=False, registered=False, cloud=False):
        self.arch, self.tu, self.registered, self.cloud = arch, transactional, registered, cloud
        self.calls = []

    def __call__(self, argv, stdin=None):
        argv = list(argv)
        self.calls.append((argv, stdin))
        text = " ".join(argv)
        if argv[:2] == ["uname", "-m"]:
            return 0, self.arch + "\n"
        if argv[:2] == ["suseconnect", "--status"]:
            state = "Registered" if self.registered else "Not Registered"
            return 0, '[{"identifier":"SLES","status":"%s"}]' % state
        if "transactional-update" in text and "command -v" in text:
            return (0 if self.tu else 1), ""
        if "registercloudguest" in text and "command -v" in text:
            return (0 if self.cloud else 1), ""
        return 0, ""

    def commands(self):
        """The calls that change something (probes and status left out)."""
        out = []
        for argv, stdin in self.calls:
            text = " ".join(argv)
            if argv[:2] in (["uname", "-m"], ["suseconnect", "--status"]) or "command -v" in text:
                continue
            out.append((argv, stdin))
        return out


def _clean(calls, *codes):
    for argv, _ in calls:
        for c in codes:
            assert all(c not in a for a in argv), argv


def test_ssh_runner_wraps_in_sudo_and_keeps_stdin(monkeypatch):
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"], seen["kw"] = argv, kw
        return subprocess.CompletedProcess(argv, 0, "ok", "")

    monkeypatch.setattr(reg.subprocess, "run", fake_run)
    run = reg.ssh_runner(["ssh", "-i", "/k", "root@10.0.0.5"])
    rc, out = run(["suseconnect", "-r", "-"], stdin=CODE + "\n")
    assert (rc, out) == (0, "ok")
    argv = seen["argv"]
    assert argv[:4] == ["ssh", "-i", "/k", "root@10.0.0.5"]
    remote = " ".join(argv[4:])
    assert shlex.split(remote)[:2] == ["sudo", "-n"] and "suseconnect -r -" in remote
    assert seen["kw"].get("input") == CODE + "\n"
    assert all(CODE not in a for a in argv)


def test_remote_probes():
    assert reg.remote_transactional(Guest(transactional=True)) is True
    assert reg.remote_transactional(Guest(transactional=False)) is False
    assert reg.remote_arch(Guest(arch="arm64")) == "aarch64"


def test_ensure_takes_an_explicit_transactional_flag(monkeypatch):
    monkeypatch.setattr(reg, "transactional", lambda: True)  # the laptop is immutable, the guest is not
    g = Guest()
    reg.ensure(reg.parse(CFG, arch="x86_64"), g, transactional=False)
    assert g.commands()[0][0][0] == "suseconnect"


def test_guest_step_registers_with_the_guests_arch_and_writes_a_mark(tmp_path, monkeypatch):
    monkeypatch.setattr(reg, "transactional", lambda: False)
    g = Guest(arch="aarch64")
    assert reg.guest_step(CFG, tmp_path, "web-1", g) == "registered"
    cmds = g.commands()
    assert cmds[0] == (["suseconnect", "-r", "-"], ARM + "\n")
    assert (["suseconnect", "-p", "PackageHub/16.0/x86_64"], None) in cmds
    assert cmds[-1][0] == ["zypper", "-n", "--gpg-auto-import-keys", "install", "tree"]
    _clean(g.calls, CODE, ARM)
    mark = tmp_path / ".rodeo-registration-web-1.json"
    assert mark.is_file() and oct(mark.stat().st_mode & 0o777) == "0o600"
    text = mark.read_text()
    assert CODE not in text and ARM not in text and json.loads(text)["registered_by"] == "rodeo"
    assert not (tmp_path / reg.MARK).exists()  # the host mark is not touched


def test_guest_step_on_a_transactional_guest(tmp_path, monkeypatch):
    monkeypatch.setattr(reg, "transactional", lambda: False)  # the laptop is not
    g = Guest(transactional=True)
    reg.guest_step(CFG, tmp_path, "micro-1", g)
    cmds = g.commands()
    assert cmds[0] == (TU + ["register", "-r", "-"], CODE + "\n")
    assert (TUC + ["register", "-p", "PackageHub/16.0/x86_64"], None) in cmds
    assert cmds[-1][0] == TUC + ["pkg", "install", "tree"]


def test_guest_already_registered_is_left_alone(tmp_path):
    g = Guest(registered=True)
    assert reg.guest_step(CFG, tmp_path, "web-1", g) == "skipped"
    assert not any(argv[:2] == ["suseconnect", "-r"] for argv, _ in g.commands())
    assert not (tmp_path / ".rodeo-registration-web-1.json").exists()


def test_guest_label_is_safe_for_a_file_name(tmp_path):
    reg.guest_step(CFG, tmp_path, "root@10.0.0.5", Guest())
    names = [p.name for p in tmp_path.iterdir()]
    assert len(names) == 1 and "/" not in names[0] and names[0].startswith(".rodeo-registration-")


def test_guest_deregister_only_with_a_mark(tmp_path):
    g = Guest()
    assert reg.guest_deregister(tmp_path, "web-1", g) is False
    assert g.commands() == []
    reg.guest_step(CFG, tmp_path, "web-1", Guest())
    g = Guest(registered=True)
    assert reg.guest_deregister(tmp_path, "web-1", g) is True
    assert g.commands()[-1][0] == ["suseconnect", "-d"]
    assert not (tmp_path / ".rodeo-registration-web-1.json").exists()


def test_guest_deregister_on_transactional_and_cloud_guests(tmp_path):
    reg.guest_step(CFG, tmp_path, "a", Guest())
    g = Guest(transactional=True)
    assert reg.guest_deregister(tmp_path, "a", g) is True
    assert g.commands()[-1][0] == TU + ["register", "-d"]
    reg.guest_step(CFG, tmp_path, "b", Guest())
    g = Guest(cloud=True)
    reg.guest_deregister(tmp_path, "b", g)
    assert g.commands()[-1][0][0] == "registercloudguest"


def test_guest_deregister_never_raises(tmp_path):
    reg.guest_step(CFG, tmp_path, "web-1", Guest())

    def broken(argv, stdin=None):
        raise OSError("ssh: connect to host 10.0.0.5 port 22: No route to host")

    reasons = []
    assert reg.guest_deregister(tmp_path, "web-1", broken, reason=reasons) is False
    assert (tmp_path / ".rodeo-registration-web-1.json").exists()


def test_cli_has_the_guest_options():
    r = CliRunner()
    for sub in ("register", "deregister", "status"):
        res = r.invoke(registration_cmd, [sub, "--help"])
        assert res.exit_code == 0, (sub, res.output)
        assert "--vm" in res.output and "--ssh" in res.output, sub


def test_cli_vm_and_ssh_are_exclusive(tmp_path):
    (tmp_path / "rodeo-plan.yaml").write_text("name: t\nregistration:\n  regcode: X\n")
    res = CliRunner().invoke(registration_cmd, ["register", "--dir", str(tmp_path),
                                                "--vm", "a", "--ssh", "root@10.0.0.5"])
    assert res.exit_code != 0


def test_host_path_is_unchanged(monkeypatch):
    monkeypatch.setattr(reg, "transactional", lambda: False)
    g = Guest()
    reg.ensure(reg.parse({"registration": {"regcode": CODE}}, arch="x86_64"), g)
    assert g.commands()[0] == (["suseconnect", "-r", "-"], CODE + "\n")
    assert os.path.basename(reg.MARK) == ".rodeo-registration.json"
