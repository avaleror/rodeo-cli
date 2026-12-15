"""Extra tests for rodeo/registration.py beyond the #417 contract."""
import json

import pytest

from rodeo import registration as reg
from rodeo.config import ConfigError

SECRET = "SECRET-REGCODE-456"


def _run(status="[]", fail_on=None):
    calls = []

    def run(argv, stdin=None):
        calls.append((list(argv), stdin))
        if argv[:2] == ["suseconnect", "--status"]:
            return 0, status
        return (3 if fail_on and argv[:len(fail_on)] == fail_on else 0), ""

    return run, calls


def test_repr_hides_regcode():
    r = reg.parse({"registration": {"regcode": SECRET}})
    assert SECRET not in repr(r)


@pytest.mark.parametrize("block", [
    {"regcode": SECRET, "server": "??rmt_url"},
    {"regcode": SECRET, "packages": ["--force"]},          # option injection
    {"regcode": SECRET, "patterns": ["sap server"]},
    {"regcode": SECRET, "email": "not-an-email"},
    {"regcode": "two words"},
    "not a mapping",
])
def test_more_bad_blocks(block):
    with pytest.raises(ConfigError):
        reg.parse({"registration": block})


def test_unresolved_regcode_error_has_no_value():
    with pytest.raises(ConfigError) as exc:
        reg.parse({"registration": {"regcode": "??scc_regcode"}})
    assert "scc_regcode" not in str(exc.value)


def test_nothing_to_install_means_no_zypper():
    r = reg.parse({"registration": {"regcode": SECRET}})
    run, calls = _run()
    assert reg.ensure(r, run) == "registered"
    assert not any(c[0][0] == "zypper" for c in calls)


def test_registered_host_still_adds_products_and_packages():
    r = reg.parse({"registration": {"regcode": SECRET, "products": ["sle-ha/16.0/x86_64"],
                                    "packages": ["tuned"]}})
    run, calls = _run(status=json.dumps([{"identifier": "SLES", "status": "Registered"}]))
    assert reg.ensure(r, run) == "skipped"
    argvs = [c[0] for c in calls]
    assert ["suseconnect", "-p", "sle-ha/16.0/x86_64"] in argvs
    assert argvs[-1] == ["zypper", "-n", "--gpg-auto-import-keys", "install", "tuned"]
    assert all(stdin is None for _, stdin in calls)


def test_failed_step_is_named():
    r = reg.parse({"registration": {"regcode": SECRET, "packages": ["tuned"]}})
    run, _ = _run(fail_on=["zypper"])
    with pytest.raises(ConfigError, match="zypper") as exc:
        reg.ensure(r, run)
    assert SECRET not in str(exc.value)


def test_status_failure_means_register():
    r = reg.parse({"registration": {"regcode": SECRET}})
    calls = []

    def run(argv, stdin=None):
        calls.append(argv)
        return (1, "") if argv[:2] == ["suseconnect", "--status"] else (0, "")

    assert reg.ensure(r, run) == "registered"
    assert calls[1][:3] == ["suseconnect", "-r", "-"]


def test_is_registered_non_list_json():
    assert reg.is_registered('{"status": "Registered"}') is False
