"""Contract for registration in rodeo up (issue #417). Copied in fresh by the sensor: do not edit."""
import json
import stat

from click.testing import CliRunner

from rodeo import registration as reg

SECRET = "SECRET-REGCODE-123"
MARK = ".rodeo-registration.json"


class FakeRun:
    def __init__(self, status="[]", fail=()):
        self.calls, self.status, self.fail = [], status, set(fail)

    def __call__(self, argv, stdin=None):
        self.calls.append((list(argv), stdin))
        if argv[:2] == ["suseconnect", "--status"]:
            return 0, self.status
        return (1 if " ".join(argv) in self.fail else 0), ""


def test_no_block_does_nothing(tmp_path):
    run = FakeRun()
    assert reg.host_step({}, tmp_path, run) == "absent"
    assert run.calls == []
    assert not (tmp_path / MARK).exists()


def test_register_writes_mark_without_secret(tmp_path):
    cfg = {"registration": {"regcode": SECRET, "server": "https://rmt.example.com"}}
    assert reg.host_step(cfg, tmp_path, FakeRun()) == "registered"
    mark = tmp_path / MARK
    text = mark.read_text()
    assert SECRET not in text
    data = json.loads(text)
    assert data["server"] == "https://rmt.example.com"
    assert data["registered_by"] == "rodeo"
    assert stat.S_IMODE(mark.stat().st_mode) == 0o600


def test_already_registered_leaves_no_mark(tmp_path):
    cfg = {"registration": {"regcode": SECRET}}
    run = FakeRun(status='[{"identifier":"SLES","status":"Registered"}]')
    assert reg.host_step(cfg, tmp_path, run) == "skipped"
    assert not (tmp_path / MARK).exists()


def test_deregister_only_with_mark(tmp_path):
    run = FakeRun()
    assert reg.deregister_step(tmp_path, run) is False
    assert run.calls == []


def test_deregister_removes_mark(tmp_path):
    reg.host_step({"registration": {"regcode": SECRET}}, tmp_path, FakeRun())
    run = FakeRun()
    assert reg.deregister_step(tmp_path, run) is True
    assert ["suseconnect", "-d"] in [c[0] for c in run.calls]
    assert not (tmp_path / MARK).exists()


def test_deregister_failure_keeps_mark_and_does_not_raise(tmp_path):
    reg.host_step({"registration": {"regcode": SECRET}}, tmp_path, FakeRun())
    assert reg.deregister_step(tmp_path, FakeRun(fail={"suseconnect -d"})) is False
    assert (tmp_path / MARK).exists()


def test_cli_registration_group_exists():
    from rodeo.cli import cli

    res = CliRunner().invoke(cli, ["registration", "--help"])
    assert res.exit_code == 0, res.output
    assert "status" in res.output and "deregister" in res.output


def test_up_calls_host_step_before_install_deps():
    import inspect

    from rodeo.commands import up_cmd

    src = inspect.getsource(up_cmd)
    assert "host_step" in src
    assert src.index("host_step") < src.index('"install-deps"')
