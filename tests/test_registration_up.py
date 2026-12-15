"""Registration in rodeo up and the rodeo registration command (issue #417)."""
import inspect

import pytest
from click.testing import CliRunner

from rodeo import registration as reg
from rodeo.config import ConfigError

SECRET = "SECRET-REGCODE-123"


class FakeRun:
    def __init__(self, status="[]", fail=None):
        self.calls, self.status, self.fail = [], status, fail or {}

    def __call__(self, argv, stdin=None):
        self.calls.append((list(argv), stdin))
        if argv[:2] == ["suseconnect", "--status"]:
            return 0, self.status
        out = self.fail.get(" ".join(argv[:2]))
        return (1, out) if out is not None else (0, "")


def _cfg(**extra):
    return {"registration": {"regcode": SECRET, **extra}}


def test_host_step_registers_but_leaves_packages_for_later(tmp_path):
    run = FakeRun()
    assert reg.host_step(_cfg(packages=["tuned"], patterns=["kvm_server"]), tmp_path, run) == "registered"
    assert not any(argv[0] == "zypper" for argv, _ in run.calls)

    run = FakeRun()
    assert reg.extras_step(_cfg(packages=["tuned"], patterns=["kvm_server"]), run) is True
    assert run.calls == [(["zypper", "-n", "--gpg-auto-import-keys", "install",
                           "pattern:kvm_server", "tuned"], None)]


def test_extras_step_without_block_or_items_runs_nothing():
    run = FakeRun()
    assert reg.extras_step({}, run) is False
    assert reg.extras_step(_cfg(), run) is False
    assert run.calls == []


def test_failure_names_the_reason_without_the_regcode(tmp_path):
    run = FakeRun(fail={"suseconnect -r": f"\nError: invalid code {SECRET}\n\n"})
    with pytest.raises(ConfigError) as exc:
        reg.host_step(_cfg(), tmp_path, run)
    text = str(exc.value)
    assert "suseconnect -r" in text and "exit 1" in text and "invalid code" in text
    assert SECRET not in text
    assert not (tmp_path / reg.MARK).exists()


def test_failed_extras_raise_with_reason():
    run = FakeRun(fail={"zypper -n": "No provider of 'nope' found."})
    with pytest.raises(ConfigError, match="No provider"):
        reg.extras_step(_cfg(packages=["nope"]), run)


def test_force_deregister_without_mark(tmp_path):
    run = FakeRun()
    assert reg.deregister_step(tmp_path, run, force=True) is True
    assert run.calls == [(["suseconnect", "-d"], None)]


def test_regcode_placeholder_is_never_generated(tmp_path):
    from rodeo.secretgen import ensure_plan_secrets

    plan = {"registration": {"regcode": "??scc_regcode"}, "credentials": {"pw": "??lab_pw"}}
    generated, missing = ensure_plan_secrets(plan, path=tmp_path / "secrets.yaml",
                                             lab_path=tmp_path / "lab" / ".rodeo-secrets.yaml")
    assert missing == ["scc_regcode"]
    assert generated == ["lab_pw"]


def test_plan_has_registration(tmp_path):
    from rodeo.commands.up_cmd import _plan_has_registration

    assert _plan_has_registration(None) is False
    assert _plan_has_registration(tmp_path) is False
    (tmp_path / "rodeo-plan.yaml").write_text("type: kvm-hosts\n")
    assert _plan_has_registration(tmp_path) is False
    (tmp_path / "rodeo-plan.yaml").write_text("type: kvm-hosts\nregistration:\n  regcode: ??scc_regcode\n")
    assert _plan_has_registration(tmp_path) is True


def test_up_installs_extras_after_install_deps():
    from rodeo.commands import up_cmd

    src = inspect.getsource(up_cmd._register_host)
    assert src.index("host_step") < src.index("_ensure_host_ready") < src.index("extras_step")


def test_cli_status_shows_table_and_mark(tmp_path, monkeypatch):
    from rodeo.commands import registration_cmd as cmd

    reg.host_step(_cfg(server="https://rmt.example.com"), tmp_path, FakeRun())
    monkeypatch.setattr(reg, "sudo_run", FakeRun(
        status='[{"identifier":"SLES","version":"16.0","status":"Registered"}]'))
    res = CliRunner().invoke(cmd.registration_cmd, ["status", "--dir", str(tmp_path)])
    assert res.exit_code == 0, res.output
    assert "SLES" in res.output and "Registered" in res.output
    assert "Registered by rodeo" in res.output and "rmt.example.com" in res.output


def test_cli_deregister_without_mark_does_nothing(tmp_path, monkeypatch):
    from rodeo.commands import registration_cmd as cmd

    run = FakeRun()
    monkeypatch.setattr(reg, "sudo_run", run)
    res = CliRunner().invoke(cmd.registration_cmd, ["deregister", "--dir", str(tmp_path)])
    assert res.exit_code == 0, res.output
    assert run.calls == []


def test_cli_deregister_failure_exits_nonzero_and_keeps_mark(tmp_path, monkeypatch):
    from rodeo.commands import registration_cmd as cmd

    reg.host_step(_cfg(), tmp_path, FakeRun())
    monkeypatch.setattr(reg, "sudo_run", FakeRun(fail={"suseconnect -d": "boom"}))
    res = CliRunner().invoke(cmd.registration_cmd, ["deregister", "--dir", str(tmp_path)])
    assert res.exit_code == 1
    assert (tmp_path / reg.MARK).exists()
