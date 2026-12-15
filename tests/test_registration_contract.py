"""Contract for rodeo/registration.py (issue #417). Copied in fresh by the sensor: do not edit."""
import json

import pytest

from rodeo import registration as reg
from rodeo.config import ConfigError

SECRET = "SECRET-REGCODE-123"


class FakeRun:
    """run(argv, stdin) -> (returncode, stdout). Records every call."""

    def __init__(self, status="[]", fail=()):
        self.calls = []
        self.status = status
        self.fail = set(fail)

    def __call__(self, argv, stdin=None):
        self.calls.append((list(argv), stdin))
        if argv[:2] == ["suseconnect", "--status"]:
            return 0, self.status
        return (1 if argv[0] in self.fail or " ".join(argv) in self.fail else 0), ""


def test_absent_block_is_none():
    assert reg.parse({}) is None
    assert reg.parse({"registration": None}) is None


def test_minimal_block_defaults_to_scc():
    r = reg.parse({"registration": {"regcode": SECRET}})
    assert r.server == "scc"
    assert r.regcode == SECRET
    assert r.email == ""
    assert r.products == [] and r.packages == [] and r.patterns == []


def test_rmt_url_is_kept():
    r = reg.parse({"registration": {"regcode": SECRET, "server": "https://rmt.example.com"}})
    assert r.server == "https://rmt.example.com"


@pytest.mark.parametrize("block", [
    {},                                                   # no regcode
    {"regcode": ""},
    {"regcode": "??scc_regcode"},                         # unresolved secret placeholder
    {"regcode": SECRET, "server": "http://rmt.example.com"},  # not https
    {"regcode": SECRET, "server": "rmt"},
    {"regcode": SECRET, "products": "sle-module-x/16.0/x86_64"},  # not a list
    {"regcode": SECRET, "products": ["sle-module-x"]},    # not name/version/arch
    {"regcode": SECRET, "packages": [1]},
    {"regcode": SECRET, "colour": "blue"},                # unknown key
])
def test_bad_blocks_are_refused(block):
    with pytest.raises(ConfigError):
        reg.parse({"registration": block})


def test_secret_never_in_error_text():
    with pytest.raises(ConfigError) as exc:
        reg.parse({"registration": {"regcode": SECRET, "server": "ftp://x"}})
    assert SECRET not in str(exc.value)


def test_register_reads_regcode_from_stdin_never_argv():
    r = reg.parse({"registration": {"regcode": SECRET, "server": "https://rmt.example.com",
                                    "email": "ops@example.com",
                                    "products": ["sle-module-x/16.0/x86_64"]}})
    cmds = reg.register_commands(r)
    for argv, _stdin in cmds:
        assert SECRET not in " ".join(argv)
    argv, stdin = cmds[0]
    assert argv[:3] == ["suseconnect", "-r", "-"]
    assert "--url" in argv and argv[argv.index("--url") + 1] == "https://rmt.example.com"
    assert "-e" in argv and argv[argv.index("-e") + 1] == "ops@example.com"
    assert stdin == SECRET + "\n"
    assert (["suseconnect", "-p", "sle-module-x/16.0/x86_64"], None) in cmds


def test_scc_has_no_url_flag():
    r = reg.parse({"registration": {"regcode": SECRET}})
    argv, _ = reg.register_commands(r)[0]
    assert "--url" not in argv


@pytest.mark.parametrize("status,expected", [
    ('[{"identifier":"SLES","version":"16.0","arch":"x86_64","status":"Registered"}]', True),
    ('[{"identifier":"SLES","version":"16.0","arch":"x86_64","status":"Not Registered"}]', False),
    ("[]", False),
    ("not json", False),
])
def test_is_registered(status, expected):
    assert reg.is_registered(status) is expected


def test_ensure_registers_then_installs():
    r = reg.parse({"registration": {"regcode": SECRET, "patterns": ["sap_server"],
                                    "packages": ["tuned", "sapconf"]}})
    run = FakeRun()
    assert reg.ensure(r, run) == "registered"
    argvs = [c[0] for c in run.calls]
    assert argvs[0] == ["suseconnect", "--status"]
    assert argvs[1][:3] == ["suseconnect", "-r", "-"]
    zyp = [a for a in argvs if a[0] == "zypper"]
    assert zyp, "packages and patterns are installed with zypper"
    flat = " ".join(" ".join(a) for a in zyp)
    assert "-n" in flat and "pattern:sap_server" in flat and "tuned" in flat and "sapconf" in flat
    for argv, _ in run.calls:
        assert SECRET not in " ".join(argv)


def test_ensure_skips_registration_when_registered():
    r = reg.parse({"registration": {"regcode": SECRET}})
    run = FakeRun(status=json.dumps([{"identifier": "SLES", "status": "Registered"}]))
    assert reg.ensure(r, run) == "skipped"
    assert not any(c[0][:2] == ["suseconnect", "-r"] for c in run.calls)


def test_ensure_failure_raises_without_secret():
    r = reg.parse({"registration": {"regcode": SECRET}})
    run = FakeRun(fail={"suseconnect"})  # every suseconnect call but --status fails
    with pytest.raises(ConfigError) as exc:
        reg.ensure(r, run)
    assert SECRET not in str(exc.value)


def test_deregister_commands():
    assert reg.deregister_commands() == [["suseconnect", "-d"]]
