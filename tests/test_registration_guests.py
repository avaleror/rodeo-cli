"""rodeo registration register/deregister/status --vm/--ssh, end to end with a fake ssh."""
import shlex
import subprocess

from click.testing import CliRunner

import rodeo.commands.registration_cmd as cmd
import rodeo.registration as reg
import rodeo.ssh_targets as st

CODE = "GUEST-CODE-123"
CFG = {"registration": {"regcode": CODE, "products": ["PackageHub/16.0/x86_64"],
                        "packages": ["tree"]}}


class FakeSsh:
    """Stands in for subprocess.run: the last argv element is the remote command line."""

    def __init__(self, transactional=False, registered=False):
        self.tu, self.registered = transactional, registered
        self.argvs, self.remote = [], []

    def __call__(self, argv, **kw):
        self.argvs.append(argv)
        remote = shlex.split(argv[-1])
        assert remote[:2] == ["sudo", "-n"]
        remote = remote[2:]
        self.remote.append((remote, kw.get("input")))
        text = " ".join(remote)
        out, rc = "", 0
        if remote[:2] == ["uname", "-m"]:
            out = "x86_64\n"
        elif remote[:2] == ["suseconnect", "--status"]:
            state = "Registered" if self.registered else "Not Registered"
            out = '[{"identifier":"SLES","version":"16.0","status":"%s"}]' % state
        elif "command -v transactional-update" in text:
            rc = 0 if self.tu else 1
        elif "command -v" in text:
            rc = 1
        elif remote[:2] == ["suseconnect", "-r"]:
            self.registered = True
        return subprocess.CompletedProcess(argv, rc, out, "")


def _lab(tmp_path, monkeypatch, cfg=CFG):
    (tmp_path / "rodeo-plan.yaml").write_text("name: t\n")
    monkeypatch.setattr(cmd, "load_config", lambda *a, **k: cfg)
    monkeypatch.setattr(st, "ensure_rodeo_ssh_key", lambda: "/k/id_ed25519")
    return tmp_path


def test_register_over_ssh_keeps_the_regcode_on_stdin(tmp_path, monkeypatch):
    lab = _lab(tmp_path, monkeypatch)
    fake = FakeSsh()
    monkeypatch.setattr(reg.subprocess, "run", fake)
    res = CliRunner().invoke(cmd.registration_cmd, ["register", "--dir", str(lab),
                                                    "--ssh", "root@10.0.0.5"])
    assert res.exit_code == 0, res.output
    assert "registered" in res.output and "reboot" not in res.output
    assert all(CODE not in a for argv in fake.argvs for a in argv)
    assert (["suseconnect", "-r", "-"], CODE + "\n") in fake.remote
    assert fake.argvs[0][-2] == "root@10.0.0.5" and "BatchMode=yes" in fake.argvs[0]
    assert (lab / ".rodeo-registration-root_10.0.0.5.json").is_file()
    assert CODE not in res.output


def test_register_on_a_transactional_guest_says_reboot(tmp_path, monkeypatch):
    lab = _lab(tmp_path, monkeypatch)
    monkeypatch.setattr(reg.subprocess, "run", FakeSsh(transactional=True))
    res = CliRunner().invoke(cmd.registration_cmd, ["register", "--dir", str(lab),
                                                    "--ssh", "root@10.0.0.5"])
    assert res.exit_code == 0, res.output
    assert "reboot" in res.output


def test_register_without_a_guest_points_to_rodeo_up(tmp_path, monkeypatch):
    lab = _lab(tmp_path, monkeypatch)
    res = CliRunner().invoke(cmd.registration_cmd, ["register", "--dir", str(lab)])
    assert res.exit_code == 2 and "rodeo up" in res.output


def test_register_rejects_an_option_as_destination(tmp_path, monkeypatch):
    lab = _lab(tmp_path, monkeypatch)
    res = CliRunner().invoke(cmd.registration_cmd, ["register", "--dir", str(lab),
                                                    "--ssh", "-oProxyCommand=x"])
    assert res.exit_code != 0


def test_vm_goes_through_ssh_argv_for_with_a_jump(tmp_path, monkeypatch):
    lab = _lab(tmp_path, monkeypatch)
    target = st.SshTarget(user="sles", host="192.168.122.10", identity_file="/k",
                          jump_user="ec2-user", jump_host="1.2.3.4")
    monkeypatch.setattr(st, "build_ssh_target", lambda name, **kw: target)
    seen = []

    def fake(argv, **kw):
        seen.append((argv, kw.get("input")))
        out = "x86_64\n" if "uname" in argv[-1] else ""
        return subprocess.CompletedProcess(argv, 0 if "command -v" not in argv[-1] else 1, out, "")

    monkeypatch.setattr(reg.subprocess, "run", fake)
    res = CliRunner().invoke(cmd.registration_cmd, ["register", "--dir", str(lab), "--vm", "web"])
    assert res.exit_code == 0, res.output
    argv, stdin = next((a, s) for a, s in seen if s)
    assert "ec2-user@1.2.3.4" in argv and "BatchMode=yes" in argv
    assert stdin == CODE + "\n" and all(CODE not in a for a in argv)
    # the jump's shell unquotes once, the VM's shell gets `sudo -n suseconnect -r -`
    inner = shlex.split(argv[-1])
    assert shlex.split(inner[0]) == ["sudo", "-n", "suseconnect", "-r", "-"]
    assert (lab / ".rodeo-registration-web.json").is_file()


def test_deregister_and_status_over_ssh(tmp_path, monkeypatch):
    lab = _lab(tmp_path, monkeypatch)
    fake = FakeSsh()
    monkeypatch.setattr(reg.subprocess, "run", fake)
    r = CliRunner()
    args = ["--dir", str(lab), "--ssh", "root@10.0.0.5"]
    res = r.invoke(cmd.registration_cmd, ["deregister", *args])
    assert res.exit_code == 0 and "Nothing to do" in res.output
    assert fake.remote == []
    assert r.invoke(cmd.registration_cmd, ["register", *args]).exit_code == 0
    res = r.invoke(cmd.registration_cmd, ["status", *args])
    assert res.exit_code == 0 and "SLES" in res.output and "Registered by rodeo" in res.output
    res = r.invoke(cmd.registration_cmd, ["deregister", *args])
    assert res.exit_code == 0 and "deregistered" in res.output
    assert fake.remote[-1][0] == ["suseconnect", "-d"]
    assert not (lab / ".rodeo-registration-root_10.0.0.5.json").exists()


def test_extras_step_takes_an_explicit_transactional_flag(monkeypatch):
    monkeypatch.setattr(reg, "transactional", lambda: False)
    seen = []
    reg.extras_step(CFG, lambda argv, stdin=None: seen.append(argv) or (0, ""), transactional=True)
    assert seen[0][0] == "transactional-update"


def test_guest_step_without_a_block_is_absent(tmp_path):
    assert reg.guest_step({}, tmp_path, "web", lambda *a, **k: (0, "")) == "absent"


def test_ssh_steps_without_a_regcode_do_not_read_rodeos_stdin(monkeypatch):
    """ssh reads stdin unless told otherwise; a probe must not eat a `while read` loop's input."""
    calls = []

    def fake(argv, **kw):
        calls.append(kw)
        return subprocess.CompletedProcess(argv, 0, "x86_64\n", "")

    monkeypatch.setattr(reg.subprocess, "run", fake)
    run = reg.ssh_runner(["ssh", "root@guest"])
    run(["uname", "-m"])
    run(["SUSEConnect", "--regcode", "-"], stdin="CODE")
    assert calls[0].get("stdin") is subprocess.DEVNULL and "input" not in calls[0]
    assert calls[1].get("input") == "CODE" and "stdin" not in calls[1]
