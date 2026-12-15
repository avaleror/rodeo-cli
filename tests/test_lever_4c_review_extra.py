"""Cases around lever-4c-review the acceptance test does not pin."""
from __future__ import annotations

import pytest
from click.testing import CliRunner

from rodeo import lab_stack as ls
from rodeo.commands import clean as clean_mod
from rodeo.profiles import get_profile
from tests.test_clean_lever import SID, FakeLv, lab, lever_calls, with_stack_id  # noqa: F401
from tests.test_lever_4c_review import NetLv, netlv  # noqa: F401


def test_rancher_test_inherits_the_rancher_lever_stack():
    from rodeo.profiles.rancher import RancherProfile
    from rodeo.profiles.rancher_test import RancherTestProfile

    assert "lever_stack" in vars(RancherProfile)
    assert "lever_stack" not in vars(RancherTestProfile)
    assert get_profile("rancher").lever_vms is True


def _counting(monkeypatch):
    calls = []
    real = ls._sha256
    monkeypatch.setattr(ls, "_sha256", lambda p: calls.append(p) or real(p))
    return calls, real


def test_sidecar_format_and_reuse_across_calls(tmp_path, monkeypatch):
    img = tmp_path / "base.qcow2"
    img.write_bytes(b"abc")
    calls, real = _counting(monkeypatch)
    hexd = ls.image_sha256(img)
    st = img.stat()
    assert (tmp_path / "base.qcow2.sha256").read_text().split() == [
        str(st.st_size), str(st.st_mtime_ns), real(img)] == [str(st.st_size), str(st.st_mtime_ns), hexd]
    ls.image_sha256(img)
    assert len(calls) == 1


def test_same_size_new_mtime_rehashes(tmp_path, monkeypatch):
    import os

    img = tmp_path / "base.qcow2"
    img.write_bytes(b"aaaa")
    calls, real = _counting(monkeypatch)
    ls.image_sha256(img)
    img.write_bytes(b"bbbb")
    st = img.stat()
    os.utime(img, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
    assert ls.image_sha256(img) == real(img)
    assert len(calls) == 2


def test_garbled_or_unreadable_sidecar_rehashes(tmp_path, monkeypatch):
    img = tmp_path / "base.qcow2"
    img.write_bytes(b"abc")
    side = tmp_path / "base.qcow2.sha256"
    calls, real = _counting(monkeypatch)
    st = img.stat()
    for junk in ("", "garbage", f"{st.st_size} {st.st_mtime_ns} nothex", "1 2 3 4"):
        side.write_text(junk)
        assert ls.image_sha256(img) == real(img)
    assert len(calls) == 4
    side.unlink()
    side.mkdir()  # unreadable as a file, and unwritable: still no error
    assert ls.image_sha256(img) == real(img)


def test_lab_stack_uses_the_cache():
    import inspect

    assert "image_sha256(image)" in inspect.getsource(ls.lab_stack)


def test_restore_prints_one_line(tmp_path, netlv):  # noqa: F811
    d = lab(tmp_path, "lvbm", type="rancher-test", provisioner="lever")
    with_stack_id("lvbm", SID)
    result = CliRunner().invoke(clean_mod.clean_cmd, ["--yes", "--hard", "--config-dir", str(d)])
    assert result.exit_code == 0, result.output
    assert result.output.count("libvirt default network (stopped for lever") == 1


def test_already_active_default_is_left_alone(tmp_path, netlv):  # noqa: F811
    NetLv.nets = {"default": {"active": True, "autostart": False}}
    d = lab(tmp_path, "lvbm", type="rancher-test", provisioner="lever")
    with_stack_id("lvbm", SID)
    CliRunner().invoke(clean_mod.clean_cmd, ["--yes", "--hard", "--config-dir", str(d)])
    assert not [c for c in FakeLv.calls if c[0].startswith("net_")]


def test_no_restore_without_a_stack_id(tmp_path, netlv):  # noqa: F811
    d = lab(tmp_path, "lvbm", type="rancher-test", provisioner="lever")
    CliRunner().invoke(clean_mod.clean_cmd, ["--yes", "--hard", "--config-dir", str(d)])
    assert not [c for c in FakeLv.calls if c[0].startswith("net_")]


def test_missing_jsonschema_is_a_lever_error_with_the_fix(monkeypatch):
    import sys

    from rodeo.lever import schema
    from rodeo.lever.errors import LeverError

    monkeypatch.setitem(sys.modules, "jsonschema", None)
    monkeypatch.setattr(schema, "_validators", {})
    with pytest.raises(LeverError, match=r"rodeo-cli\[lever\]"):
        schema.validate("stack", {})


def test_installer_gives_kvm_hosts_the_lever_extra():
    from pathlib import Path

    text = (Path(__file__).resolve().parent.parent / "install.sh").read_text()
    assert 'EXTRAS="[lever]"' in text and 'EXTRAS="[dev,lever]"' in text
