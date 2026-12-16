"""Contract: registration on transactional (immutable) SLES, SL Micro and Leap Micro hosts."""
import os

import rodeo.registration as reg

CFG = {"registration": {
    "regcode": "ABC-123",
    "products": ["sle-module-x/16.1/aarch64"],
    "patterns": ["sap_server"],
    "packages": ["tree"],
}}
TU = ["transactional-update", "--non-interactive"]
# Every call after the base registration chains onto the pending snapshot, so
# products and extras all survive the one reboot.
TUC = TU + ["--continue"]


class Rec:
    def __init__(self, registered=False):
        self.calls = []
        self.status = '[{"identifier":"SLES","status":"%s"}]' % ("Registered" if registered else "Not Registered")

    def __call__(self, argv, stdin=None):
        self.calls.append((list(argv), stdin))
        if list(argv[:2]) == ["suseconnect", "--status"]:
            return 0, self.status
        return 0, ""


def _no_regcode_in_argv(calls):
    for argv, _ in calls:
        assert all("ABC-123" not in a for a in argv), argv


def test_detects_transactional_host(monkeypatch):
    class St:
        f_flag = os.ST_RDONLY
    monkeypatch.setattr(reg.shutil, "which", lambda name: "/usr/sbin/transactional-update" if name == "transactional-update" else None)
    monkeypatch.setattr(reg.os, "statvfs", lambda path: St())
    assert reg.transactional() is True
    St.f_flag = 0
    assert reg.transactional() is False
    monkeypatch.setattr(reg.shutil, "which", lambda name: None)
    St.f_flag = os.ST_RDONLY
    assert reg.transactional() is False


def test_transactional_register_and_products(monkeypatch, tmp_path):
    monkeypatch.setattr(reg, "transactional", lambda: True)
    run = Rec()
    assert reg.host_step(CFG, tmp_path, run) == "registered"
    assert (TU + ["register", "-r", "-"], "ABC-123\n") in run.calls
    assert (TUC + ["register", "-p", "sle-module-x/16.1/aarch64"], None) in run.calls
    assert not any(a[0] == "suseconnect" and a[1] != "--status" for a, _ in run.calls)
    _no_regcode_in_argv(run.calls)
    assert reg.read_mark(tmp_path) is not None


def test_transactional_skips_when_registered(monkeypatch, tmp_path):
    monkeypatch.setattr(reg, "transactional", lambda: True)
    run = Rec(registered=True)
    assert reg.host_step(CFG, tmp_path, run) == "skipped"
    assert not any("-r" in a for a, _ in run.calls)


def test_transactional_extras_use_pkg_install(monkeypatch):
    monkeypatch.setattr(reg, "transactional", lambda: True)
    run = Rec()
    assert reg.extras_step(CFG, run) is True
    assert run.calls == [(TUC + ["pkg", "install", "pattern:sap_server", "tree"], None)]


def test_non_transactional_unchanged(monkeypatch, tmp_path):
    monkeypatch.setattr(reg, "transactional", lambda: False)
    run = Rec()
    reg.host_step(CFG, tmp_path, run)
    assert (["suseconnect", "-r", "-"], "ABC-123\n") in run.calls
    run2 = Rec()
    reg.extras_step(CFG, run2)
    assert run2.calls[0][0][0] == "zypper"


def test_transactional_deregister(monkeypatch, tmp_path):
    monkeypatch.setattr(reg, "transactional", lambda: True)
    reg.host_step(CFG, tmp_path, Rec())
    monkeypatch.setattr(reg.shutil, "which", lambda name: None)
    run = Rec()
    assert reg.deregister_step(tmp_path, run) is True
    assert run.calls == [(TU + ["register", "-d"], None)]
    assert reg.read_mark(tmp_path) is None


def test_cloud_guest_wins_over_transactional(monkeypatch, tmp_path):
    monkeypatch.setattr(reg, "transactional", lambda: True)
    reg.host_step(CFG, tmp_path, Rec())
    monkeypatch.setattr(reg.shutil, "which", lambda name: "/usr/sbin/registercloudguest" if name == "registercloudguest" else None)
    run = Rec()
    assert reg.deregister_step(tmp_path, run) is True
    assert run.calls == [(["registercloudguest", "--clean"], None)]
