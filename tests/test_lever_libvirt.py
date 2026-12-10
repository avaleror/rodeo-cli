"""Real-libvirt false-drift check for lever plan, on the test driver (test:///default).

Defines the rendered XML of a small stack with a read-write connection, stamps the
mark's generation and spec-hash through setMetadata the way apply will, starts the
domains, then runs plan through LibvirtBackend (read-only) and expects only `ok` rows.

Adaptation for the test driver: it only knows domain type 'test', so `type='kvm'`
becomes `type='test'` before define. The spec-hash still comes from the rendered
bytes, and domain type is not a managed field. Everything else is defined as rendered.
"""
from __future__ import annotations

import copy

import pytest

libvirt = pytest.importorskip("libvirt")

from rodeo.lever.backend import LibvirtBackend  # noqa: E402
from rodeo.lever.marks import NS  # noqa: E402
from rodeo.lever.plan import plan  # noqa: E402
from rodeo.lever.render import render, spec_hash  # noqa: E402

URI = "test:///default"
STACK = {
    "v": "0.2", "id": "6c1d2b30-4e5f-4a71-9b82-a3c4d5e6f708", "name": "lvt",
    "owner": "ci", "host": "test",
    "networks": [
        {"name": "lab", "kind": "nat", "cidr": "192.168.150.0/24"},
        {"name": "lan", "kind": "bridge", "bridge": "br0"},
    ],
    "vms": [
        {"name": "n1", "memory_mib": 2048, "vcpus": 2, "firmware": "efi",
         "disks": [{"name": "root", "size_gib": 10}],
         "nics": [{"name": "mgmt", "network": "lab", "ip": "192.168.150.10"},
                  {"name": "data", "network": "lan"}]},
        {"name": "n2", "memory_mib": 1024, "vcpus": 1, "firmware": "bios",
         "disks": [{"name": "root", "size_gib": 10}],
         "nics": [{"name": "mgmt", "network": "lab", "boot": 1}]},
    ],
}


def _stamp(data: bytes) -> str:
    """The <lever:stack> element apply writes: static fields plus generation and spec-hash."""
    fields = [(k, STACK[k]) for k in ("id", "name", "owner", "host")]
    fields += [("generation", 1), ("spec-hash", spec_hash(data))]
    # setMetadata takes the element without prefix or xmlns: libvirt adds both from
    # the key and uri arguments, and refuses an element that declares them itself.
    inner = "".join(f"<{k}>{v}</{k}>" for k, v in fields)
    return f"<stack>{inner}</stack>"


@pytest.fixture
def host():
    conn = libvirt.open(URI)  # test:///default state is shared by connections in one process
    made = []
    for path, data in render(STACK).items():
        xml = data.decode()
        if "/domain-" in path:
            dom = conn.defineXML(xml.replace("<domain type='kvm'>", "<domain type='test'>", 1))
            dom.setMetadata(libvirt.VIR_DOMAIN_METADATA_ELEMENT, _stamp(data), "lever", NS,
                            libvirt.VIR_DOMAIN_AFFECT_CONFIG)
            dom.create()
        else:
            dom = conn.networkDefineXML(xml)
            dom.setMetadata(libvirt.VIR_NETWORK_METADATA_ELEMENT, _stamp(data), "lever", NS,
                            libvirt.VIR_NETWORK_UPDATE_AFFECT_CONFIG)
        made.append(dom)
    yield conn
    for obj in made:
        if obj.isActive():
            obj.destroy()
        obj.undefine()
    conn.close()


def test_plan_on_test_driver_is_all_ok(host):
    doc = plan(STACK, LibvirtBackend(URI))
    rows = {(r["kind"], r["name"]): r for r in doc["rows"]}
    assert set(rows) == {("domain", "lvt-n1"), ("domain", "lvt-n2"), ("network", "lvt-lab")}
    bad = {k: (r["state"], r["diff"]) for k, r in rows.items() if r["state"] != "ok"}
    assert not bad, bad
    assert not any(r.get("reboot_needed") for r in rows.values())



APPLY_STACK = {
    "v": "0.2", "id": "8e3f4d52-6071-4c93-9da4-c5e6f708192a", "name": "lva",
    "owner": "ci", "host": "test",
    "networks": [{"name": "lab", "kind": "nat", "cidr": "192.168.151.0/24"}],
    "vms": [
        {"name": "a1", "memory_mib": 1024, "vcpus": 1, "autostart": True,
         "disks": [{"name": "root", "size_gib": 2}],
         "nics": [{"name": "mgmt", "network": "lab", "ip": "192.168.151.10"}]},
        {"name": "a2", "memory_mib": 1024, "vcpus": 1, "firmware": "efi",
         "disks": [{"name": "root", "size_gib": 2}],
         "nics": [{"name": "mgmt", "network": "lab", "boot": 1}]},
    ],
}


APPLY_STACK_V3 = copy.deepcopy(APPLY_STACK)
APPLY_STACK_V3["v"] = "0.3"
APPLY_STACK_V3["vms"][0]["description"] = "rodeo:plan=lva & <ci>"
APPLY_STACK_V3["vms"][1].update(clock="plain", iothread=False)
APPLY_STACK_V3["vms"][1]["disks"][0].update(cache="writeback", io="threads")
APPLY_STACK_V3["networks"][0].update(domain="rodeo.lab", dns_hosts=[
    {"ip": "192.168.151.20", "hostname": "virtualization.rodeo.lab"}])


@pytest.mark.parametrize("stack", [APPLY_STACK, APPLY_STACK_V3], ids=["v0.2", "v0.3"])
def test_apply_and_destroy_on_test_driver(tmp_path, stack):
    """apply, plan all ok, second apply does nothing, destroy leaves nothing of ours."""
    from rodeo.lever.apply import Paths, apply, destroy
    from rodeo.lever.writer import LibvirtWriter

    class TestDriverWriter(LibvirtWriter):
        def prepare_domain_xml(self, xml):
            return xml.replace("<domain type='kvm'>", "<domain type='test'>", 1)

    paths = Paths(images=tmp_path / "images", seeds=tmp_path / "seeds", pool=str(tmp_path / "pool"))
    backend, writer = LibvirtBackend(URI), TestDriverWriter(URI)
    try:
        out = apply(stack, backend, writer, paths=paths, wait_s=10)
        assert {a["name"] for a in out["actions"] if a["action"] == "create"} >= {
            "lva-a1", "lva-a2", "lva-lab"}
        rows = plan(stack, backend)["rows"]
        bad = {r["name"]: (r["state"], r["diff"]) for r in rows if r["state"] != "ok"}
        assert not bad, bad
        again = apply(stack, backend, writer, paths=paths, wait_s=10)
        assert again["actions"] == [], again["actions"]
        assert {v["name"]: v["readiness"] for v in again["inventory"]["vms"]} == {
            "a1": "powered_on", "a2": "powered_on"}
    finally:
        gone = destroy(stack, backend, writer, paths=paths)
    assert {a["name"] for a in gone["actions"] if a["kind"] != "volume"} == {
        "lva-a1", "lva-a2", "lva-lab"}
    assert not [n for n in backend.domain_names() if n.startswith("lva-")]
    assert not [n for n in backend.network_names() if n.startswith("lva-")]


def test_stack_on_the_default_range_is_a_conflict():
    """test:///default ships an active `default` network on 192.168.122.0/24."""
    stack = {"v": "0.2", "id": "9f4a5e63-7182-4da4-8eb3-d6f708192a3b", "name": "lvo",
             "owner": "ci", "host": "test", "vms": [],
             "networks": [{"name": "lab", "kind": "nat", "cidr": "192.168.122.0/24"}]}
    (row,) = plan(stack, LibvirtBackend(URI))["rows"]
    assert row["state"] == "conflict" and row["holder"] == "unmarked"
    assert any("network default" in line for line in row["diff"]), row["diff"]
