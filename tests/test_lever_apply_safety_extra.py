"""lever-apply-safety: what the acceptance test does not pin."""
from __future__ import annotations

import pytest

from rodeo.lever.apply import apply
from rodeo.lever.errors import LeverError
from rodeo.lever.identity import short_id
from tests.test_lever_apply import STACK, FakeHost, fetch_ok, paths  # noqa: F401


def test_libvirt_writer_volume_capacity_is_info_index_1(monkeypatch):
    from rodeo.lever import writer as w

    class Vol:
        def info(self):
            return [0, 5 << 30, 1 << 20]

    class Pool:
        def storageVolLookupByName(self, name):
            assert name == "v.qcow2"
            return Vol()

    class Conn:
        def storagePoolLookupByName(self, name):
            return Pool()

    class Libvirt:
        libvirtError = RuntimeError

    monkeypatch.setattr(w, "_libvirt", lambda: Libvirt)
    lw = w.LibvirtWriter("test:///default")
    lw._conn = Conn()
    assert lw.volume_capacity("lever", "v.qcow2") == 5 << 30


def test_image_backed_disk_of_another_size_is_refused_too(paths):  # noqa: F811
    host = FakeHost()
    apply(STACK, host, host, paths=paths, fetch=fetch_ok, wait_s=0)
    vol = f"{short_id(STACK['id'])}-web-root.qcow2"
    host.vol_capacity[vol] = 30 << 30
    defines = host.defines
    with pytest.raises(LeverError, match="web disk root.*30 GiB.*20 GiB"):
        apply(STACK, host, host, paths=paths, fetch=fetch_ok, wait_s=0)
    assert host.defines == defines and host.vol_capacity[vol] == 30 << 30


def test_unmarked_network_conflict_has_no_clean_hint(paths):  # noqa: F811
    host = FakeHost()
    host.define_network("<network><name>app-lab</name></network>")
    with pytest.raises(LeverError) as e:
        apply(STACK, host, host, paths=paths, fetch=fetch_ok, wait_s=0)
    assert "app-lab is held by unmarked" in str(e.value)
    assert "rodeo clean" not in str(e.value)
