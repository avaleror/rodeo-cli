"""Acceptance test for slow task lever-apply-safety (review #378, T4 and T5, plus T1 pinned).

T4: a volume that exists with another size than the stack's size_gib is an error that
names the VM, the disk and both sizes. lever never resizes and never ignores it.
T5: an unmarked domain on a name the stack wants tells the operator to clean that lab.
T1: a mark that fails right after a define leaves an object that is still ours (the
rendered XML carries the mark), so the next apply finishes it. Pinned, no rollback.
"""
from __future__ import annotations

import copy

import pytest

from rodeo.lever.apply import apply
from rodeo.lever.errors import LeverError
from rodeo.lever.identity import short_id
from rodeo.lever.plan import plan
from tests.test_lever_apply import STACK, FakeHost, fetch_ok, paths  # noqa: F401

GIB = 1024 ** 3


class SizedHost(FakeHost):
    """FakeHost that keeps volume capacities, like libvirt's storage pool does."""

    def __init__(self):
        super().__init__()
        self.capacity: dict[str, int] = {}
        self.created: list[str] = []

    def create_volume(self, pool, name, size_gib, backing=None, backing_format="qcow2"):
        super().create_volume(pool, name, size_gib, backing, backing_format)
        self.capacity[name] = size_gib * GIB
        self.created.append(name)

    def volume_capacity(self, pool, name):
        return self.capacity[name]


def no_image(stack):
    s = copy.deepcopy(stack)
    for vm in s["vms"]:
        for d in vm["disks"]:
            d.pop("image", None)
    return s


def run(stack, host, paths):  # noqa: F811
    return apply(stack, host, host, paths=paths, fetch=fetch_ok, wait_s=0)


def test_same_size_skips_create_and_missing_creates(paths):  # noqa: F811
    host, s = SizedHost(), no_image(STACK)
    run(s, host, paths)
    first = list(host.created)
    assert len(first) == 3
    run(s, host, paths)
    assert host.created == first


def test_other_size_is_an_error_naming_vm_disk_and_sizes(paths):  # noqa: F811
    host, s = SizedHost(), no_image(STACK)
    run(s, host, paths)
    s2 = copy.deepcopy(s)
    db = next(vm for vm in s2["vms"] if vm["name"] == "db")
    db["disks"][1]["size_gib"] = 8
    before = list(host.created)
    defines = host.defines
    with pytest.raises(LeverError) as e:
        run(s2, host, paths)
    msg = str(e.value)
    assert "db" in msg and "data" in msg and "5" in msg and "8" in msg
    assert host.created == before
    vol = f"{short_id(s['id'])}-db-data.qcow2"
    assert host.capacity[vol] == 5 * GIB
    assert host.defines == defines, "the size error must come before any define"


def test_unmarked_domain_tells_the_operator_to_clean_that_lab(paths):  # noqa: F811
    host, s = SizedHost(), no_image(STACK)
    host.define_domain("<domain type='kvm'><name>app-web</name>"
                       "<uuid>11111111-2222-4333-8444-555555555555</uuid></domain>")
    defines = host.defines
    with pytest.raises(LeverError) as e:
        run(s, host, paths)
    msg = str(e.value)
    assert "app-web" in msg and "rodeo clean" in msg
    assert host.defines == defines


def test_other_stack_conflict_still_names_its_id(paths):  # noqa: F811
    host, s = SizedHost(), no_image(STACK)
    other = copy.deepcopy(s)
    other["id"] = "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d"
    run(other, host, paths)
    defines = host.defines
    with pytest.raises(LeverError) as e:
        run(s, host, paths)
    assert other["id"] in str(e.value)
    assert host.defines == defines


def test_failed_mark_after_define_is_finished_by_the_next_apply(paths):  # noqa: F811
    class MarkFails(SizedHost):
        def mark_domain(self, name, element):
            raise LeverError("setMetadata failed")

    host, s = MarkFails(), no_image(STACK)
    with pytest.raises(LeverError):
        run(s, host, paths)
    rows = {r["name"]: r["state"] for r in plan(s, host)["rows"]}
    assert "conflict" not in rows.values(), rows
    host.__class__ = SizedHost
    run(s, host, paths)
    assert set(r["state"] for r in plan(s, host)["rows"]) == {"ok"}


def test_libvirt_writer_reads_volume_capacity():
    from rodeo.lever.writer import LibvirtWriter

    assert callable(getattr(LibvirtWriter, "volume_capacity"))
