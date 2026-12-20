"""clean must delete every rodeo artifact type, and no non-rodeo VM disk.

Regression guard: OVMF var stores (*-ovmf-vars.fd) and cloud-init seed ISOs
(rancher/eib) used to leak because the delete patterns only matched
*_vars.bin and harvester-config-*.iso. This pins the coverage.
"""
from __future__ import annotations

import fnmatch
import inspect
import re

from rodeo.commands import clean as clean_mod


def _patterns():
    """Extract every quoted glob from clean_cmd's `patterns = [...]` literal."""
    src = inspect.getsource(clean_mod.clean_cmd.callback)
    start = src.index("patterns = [")
    body = src[start:src.index("]", start)]
    return re.findall(r'"([^"]+)"', body)


ARTIFACTS = [
    # disks, every node type
    "harvester1-vda.qcow2", "rancher-vda.qcow2", "eib-vda.qcow2", "edge3-vda.qcow2",
    # OVMF UEFI var stores (the leak this guards)
    "harvester2-ovmf-vars.fd", "rancher-ovmf-vars.fd", "eib-ovmf-vars.fd", "edge1-ovmf-vars.fd",
    # config + cloud-init seed ISOs (rancher/eib cloud-init were leaking)
    "harvester-config-node1.iso", "rancher-cloud-init.iso", "eib-cloud-init.iso",
    # base images
    "harvester-v1.8.1-amd64.iso", "Leap-16.0-Cloud.qcow2", "Leap-Micro-6.2.qcow2",
    "SL-Micro.x86_64-6.2-Default.raw",
    "openSUSE-Leap-Micro.x86_64-Default-SelfInstall.iso",
    "openSUSE-Leap-Micro.x86_64-Default.raw", "openSUSE-Leap-Micro.x86_64-Default.raw.xz",
    # interrupted-transfer temp files from a failed run
    "Leap-16.0-Cloud.qcow2.downloading", "rancher-vda.qcow2.building",
]

# A non-rodeo VM sharing the libvirt pool must survive a clean.
NON_RODEO = ["my-personal-vm.qcow2", "ubuntu-server-vda.qcow2", "fedora-workstation.qcow2"]


def test_all_rodeo_artifacts_covered():
    pats = _patterns()
    for name in ARTIFACTS:
        assert any(fnmatch.fnmatch(name, p) for p in pats), f"clean would leak {name}"


def test_non_rodeo_disks_untouched():
    pats = _patterns()
    for name in NON_RODEO:
        assert not any(fnmatch.fnmatch(name, p) for p in pats), f"clean would wrongly delete {name}"


# --- #474 review: libvirt connects but cannot be read -> clean stops, removes nothing ---

class _LibvirtError(Exception):
    """Stand-in for libvirt.libvirtError, with its error code."""

    def __init__(self, code):
        super().__init__(f"libvirt error {code}")
        self.code = code

    def get_error_code(self):
        return self.code


def _broken_host(monkeypatch, tmp_path, *, list_fails=False, lookup_code=None):
    import subprocess

    from rodeo.engine import libvirt as libvirt_mod

    calls: list = []

    class Dom:
        def __init__(self, n):
            self.n = n

        def name(self):
            return self.n

        def XMLDesc(self, *a):
            return "<domain><description>rodeo:plan=lab1</description></domain>"

    class Conn:
        def listAllDomains(self, *a):
            if list_fails:
                raise _LibvirtError(1)  # VIR_ERR_INTERNAL_ERROR
            return [Dom("rancher")]

        def lookupByName(self, n):
            if lookup_code is not None:
                raise _LibvirtError(lookup_code)
            return Dom(n)

    class Lv:
        conn = Conn()

        def __init__(self, uri="qemu:///system"):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def list_all_domain_names(self):
            return []  # the old swallowing path: would look like an empty host

        def domain_xml(self, name):
            return ""

        def __getattr__(self, attr):
            return lambda *a, **k: calls.append((attr, a))

    def fake_run(cmd, *a, **k):
        calls.append(("run", tuple(cmd) if isinstance(cmd, (list, tuple)) else cmd))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(clean_mod, "LibvirtDriver", Lv)
    monkeypatch.setattr(libvirt_mod, "LibvirtDriver", Lv)
    monkeypatch.setattr(clean_mod.subprocess, "run", fake_run)
    monkeypatch.setattr(clean_mod, "is_root", lambda: True)
    monkeypatch.setattr(clean_mod, "_protected_objects", lambda *a, **k: [])
    monkeypatch.setattr(clean_mod, "_destroy_lever_stacks",
                        lambda *a, **k: calls.append(("lever", a)) or False)
    monkeypatch.setattr(clean_mod, "reset_from", lambda *a: calls.append(("reset", a)))
    images = tmp_path / "images"
    images.mkdir()
    disk = images / "rancher-vda.qcow2"
    disk.write_text("x")
    lab = tmp_path / "lab1"
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text(
        f"name: lab1\ntype: rancher\nstorage:\n  image_dir: {images}\nvms:\n  rancher: {{}}\n")
    return lab, disk, calls


def _assert_nothing_removed(result, disk, calls):
    assert result.exit_code == 1, result.output
    assert "nothing removed" in " ".join(result.output.split())
    assert disk.exists()
    assert calls == [], calls


def test_clean_all_stops_when_listing_domains_fails(monkeypatch, tmp_path):
    from click.testing import CliRunner

    lab, disk, calls = _broken_host(monkeypatch, tmp_path, list_fails=True)
    result = CliRunner().invoke(clean_mod.clean_cmd, ["--all", "--yes", "--hard", "--config-dir", str(lab)])
    _assert_nothing_removed(result, disk, calls)


def test_clean_all_stops_when_a_lookup_fails_for_another_reason(monkeypatch, tmp_path):
    from click.testing import CliRunner

    lab, disk, calls = _broken_host(monkeypatch, tmp_path, lookup_code=1)
    result = CliRunner().invoke(clean_mod.clean_cmd, ["--all", "--yes", "--hard", "--config-dir", str(lab)])
    _assert_nothing_removed(result, disk, calls)


def test_lab_clean_stops_when_a_lookup_fails_for_another_reason(monkeypatch, tmp_path):
    from click.testing import CliRunner

    lab, disk, calls = _broken_host(monkeypatch, tmp_path, lookup_code=1)
    result = CliRunner().invoke(clean_mod.clean_cmd, ["--yes", "--hard", "--config-dir", str(lab)])
    _assert_nothing_removed(result, disk, calls)


def test_a_domain_gone_since_the_listing_is_just_not_defined(monkeypatch, tmp_path):
    from click.testing import CliRunner

    from rodeo.engine import libvirt as libvirt_mod

    lab, disk, calls = _broken_host(monkeypatch, tmp_path, lookup_code=libvirt_mod._VIR_ERR_NO_DOMAIN)
    result = CliRunner().invoke(clean_mod.clean_cmd, ["--all", "--yes", "--hard", "--config-dir", str(lab)])
    assert result.exit_code == 0, result.output
    assert "No VMs to remove." in result.output
    assert not any(c[0] == "destroy" for c in calls)
