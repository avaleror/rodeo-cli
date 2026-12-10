"""lever phase 3: apply and destroy against an in-memory host that behaves like libvirt
where it matters (refuses name or UUID clashes, setMetadata only touches <metadata>)."""
from __future__ import annotations

import copy
import hashlib
import json
import re
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from rodeo.lever import __main__ as cli
from rodeo.lever.apply import Paths, apply, destroy, inventory
from rodeo.lever.errors import LeverError
from rodeo.lever.identity import short_id
from rodeo.lever.marks import NS, read_mark
from rodeo.lever.plan import plan
from rodeo.lever.schema import validate

IMG = b"QFI\xfb" + b"\0" * 20 + (5 * (1 << 30)).to_bytes(8, "big") + b"\0" * 64
IMG_SHA = hashlib.sha256(IMG).hexdigest()

STACK = {
    "v": "0.2", "id": "7d2e3c41-5f60-4b82-8c93-b4d5e6f70819", "name": "app",
    "owner": "ci", "host": "kvm01",
    "networks": [
        {"name": "lab", "kind": "nat", "cidr": "192.168.160.0/24"},
        {"name": "lan", "kind": "bridge", "bridge": "br0"},
    ],
    "vms": [
        {"name": "web", "memory_mib": 2048, "vcpus": 2, "firmware": "efi", "autostart": True,
         "disks": [{"name": "root", "size_gib": 20,
                    "image": {"url": "https://example.org/os.qcow2", "sha256": IMG_SHA}}],
         "nics": [{"name": "mgmt", "network": "lab", "ip": "192.168.160.10"},
                  {"name": "data", "network": "lan"}]},
        {"name": "db", "memory_mib": 1024, "vcpus": 1,
         "disks": [{"name": "root", "size_gib": 10}, {"name": "data", "size_gib": 5}],
         "nics": [{"name": "mgmt", "network": "lab", "boot": 1}]},
    ],
}


class FakeHost:
    """Backend and writer in one, keeping XML strings like libvirt does."""

    def __init__(self):
        self.objs = {"domain": {}, "network": {}}
        self.pools: dict[str, set[str]] = {}
        self.vol_backing: dict[str, str | None] = {}
        self.vol_capacity: dict[str, int] = {}
        self.defines = 0

    # backend
    def domain_names(self):
        return sorted(self.objs["domain"])

    def network_names(self):
        return sorted(self.objs["network"])

    def _xml(self, kind, name, inactive):
        o = self.objs[kind].get(name)
        if not o:
            return ""
        if kind == "domain" and o["active"] and not inactive:
            root = ET.fromstring(o["xml"])
            root.set("id", "7")
            return ET.tostring(root, encoding="unicode")
        return o["xml"]

    def domain_xml(self, name, inactive):
        return self._xml("domain", name, inactive)

    def network_xml(self, name, inactive):
        return self._xml("network", name, inactive)

    # writer
    def _define(self, kind, xml):
        root = ET.fromstring(xml)
        name = root.findtext("name")
        uid = root.findtext("uuid")
        if not uid:  # libvirt makes one up, so a redefine without it clashes
            uid = str(uuid.uuid4())
            ET.SubElement(root, "uuid").text = uid
            xml = ET.tostring(root, encoding="unicode")
        for other, o in self.objs[kind].items():
            ou = ET.fromstring(o["xml"]).findtext("uuid")
            if uid and other != name and ou == uid:
                raise LeverError(f"already defined with uuid {uid}")
        old = self.objs[kind].get(name)
        if old and uid and ET.fromstring(old["xml"]).findtext("uuid") not in (None, uid):
            raise LeverError(f"{name} already exists with another uuid")
        self.objs[kind][name] = {"xml": xml, "active": old["active"] if old else False,
                                 "autostart": old["autostart"] if old else False}
        self.defines += 1

    def define_domain(self, xml):
        self._define("domain", xml)

    def define_network(self, xml):
        self._define("network", xml)

    def _mark(self, kind, name, element):
        o = self.objs[kind][name]
        root = ET.fromstring(o["xml"])
        meta = root.find("metadata")
        if meta is None:
            meta = ET.SubElement(root, "metadata")
        for old in meta.findall(f"{{{NS}}}stack"):
            meta.remove(old)
        el = ET.fromstring(element)
        stack = ET.SubElement(meta, f"{{{NS}}}stack")
        for child in el:
            ET.SubElement(stack, f"{{{NS}}}{child.tag}").text = child.text
        o["xml"] = ET.tostring(root, encoding="unicode")

    def mark_domain(self, name, element):
        self._mark("domain", name, element)

    def mark_network(self, name, element):
        self._mark("network", name, element)

    def domain_active(self, name):
        return self.objs["domain"][name]["active"]

    def network_active(self, name):
        return self.objs["network"][name]["active"]

    def start_domain(self, name):
        self.objs["domain"][name]["active"] = True

    def start_network(self, name):
        self.objs["network"][name]["active"] = True
        self.objs["network"][name]["autostart"] = True

    def set_domain_autostart(self, name, on):
        self.objs["domain"][name]["autostart"] = on

    def remove_domain(self, name):
        del self.objs["domain"][name]

    def remove_network(self, name):
        del self.objs["network"][name]

    def ensure_pool(self, name, path):
        self.pools.setdefault(name, set())

    def volume_names(self, pool):
        if pool not in self.pools:
            raise LeverError(f"pool {pool}: no such pool")
        return sorted(self.pools[pool])

    def create_volume(self, pool, name, size_gib, backing=None, backing_format="qcow2"):
        assert name not in self.pools[pool]
        self.pools[pool].add(name)
        self.vol_backing[name] = backing
        self.vol_capacity[name] = size_gib << 30

    def volume_capacity(self, pool, name):
        return self.vol_capacity[name]

    def delete_volume(self, pool, name):
        self.pools[pool].remove(name)


def fetch_ok(url, dest: Path):
    dest.write_bytes(IMG)


@pytest.fixture
def paths(tmp_path):
    return Paths(images=tmp_path / "images", seeds=tmp_path / "seeds", pool=str(tmp_path / "pool"))


def run(stack, host, paths, **kw):
    return apply(stack, host, host, paths=paths, fetch=fetch_ok, wait_s=0, **kw)


def states(stack, host):
    return {(r["kind"], r["name"]): r["state"] for r in plan(stack, host)["rows"]}


def test_apply_on_empty_host_builds_everything(paths):
    host = FakeHost()
    out = run(STACK, host, paths)
    done = {(a["kind"], a["name"], a["action"]) for a in out["actions"]}
    assert ("network", "app-lab", "create") in done
    assert ("domain", "app-web", "create") in done and ("domain", "app-db", "start") in done
    sid = short_id(STACK["id"])
    assert host.pools["lever"] == {f"{sid}-web-root.qcow2", f"{sid}-db-root.qcow2",
                                   f"{sid}-db-data.qcow2"}
    assert host.vol_backing[f"{sid}-web-root.qcow2"] == str(paths.images / f"{IMG_SHA}.img")
    assert host.vol_backing[f"{sid}-db-root.qcow2"] is None
    assert host.objs["domain"]["app-web"]["autostart"] is True
    assert host.objs["domain"]["app-db"]["autostart"] is False
    assert set(states(STACK, host).values()) == {"ok"}
    mark = read_mark(host.domain_xml("app-web", True))
    assert mark["generation"] == 1 and mark["spec_hash"].startswith("sha256:")
    validate("inventory", out["inventory"])
    web = {v["name"]: v for v in out["inventory"]["vms"]}["web"]
    assert web["readiness"] == "powered_on"
    assert [n["name"] for n in web["nics"]] == ["mgmt", "data"]
    assert web["nics"][0]["ip"] == "192.168.160.10" and web["nics"][1]["network"] == "br0"


def test_second_apply_is_a_no_op(paths):
    host = FakeHost()
    run(STACK, host, paths)
    before = (host.defines, copy.deepcopy(host.objs), copy.deepcopy(host.pools))
    out = run(STACK, host, paths)
    assert out["actions"] == [] and not out["reboot_needed"] and not out["restart_needed"]
    assert (host.defines, host.objs, host.pools) == before


def test_changed_field_is_one_update_and_reports_reboot(paths):
    host = FakeHost()
    run(STACK, host, paths)
    changed = copy.deepcopy(STACK)
    changed["vms"][1]["memory_mib"] = 4096
    assert states(changed, host)[("domain", "app-db")] == "update"
    out = run(changed, host, paths)
    assert [a for a in out["actions"] if a["action"] == "update"] == [
        {"kind": "domain", "name": "app-db", "action": "update", "detail": "generation 2"}]
    assert out["reboot_needed"] == ["app-db"]
    assert set(states(changed, host).values()) == {"ok"}


def test_hand_edit_is_drift_and_apply_puts_it_back(paths):
    host = FakeHost()
    run(STACK, host, paths)
    o = host.objs["domain"]["app-web"]
    o["xml"] = re.sub(r"(<vcpu[^>]*>)2(</vcpu>)", r"\g<1>8\2", o["xml"])
    assert ">8</vcpu>" in o["xml"] and states(STACK, host)[("domain", "app-web")] == "drift"
    out = run(STACK, host, paths)
    assert {"kind": "domain", "name": "app-web", "action": "drift",
            "detail": "generation 2"} in out["actions"]
    assert states(STACK, host)[("domain", "app-web")] == "ok"


def test_network_change_on_running_network_is_not_restarted(paths):
    host = FakeHost()
    run(STACK, host, paths)
    changed = copy.deepcopy(STACK)
    changed["vms"][0]["nics"][0]["ip"] = "192.168.160.11"
    out = run(changed, host, paths)
    assert out["restart_needed"] == ["app-lab"]
    assert host.objs["network"]["app-lab"]["active"] is True


def test_conflict_touches_nothing(paths):
    host = FakeHost()
    host.objs["domain"]["app-db"] = {"xml": "<domain><name>app-db</name></domain>",
                                     "active": True, "autostart": False}
    before = copy.deepcopy(host.objs)
    with pytest.raises(LeverError, match="app-db is held by unmarked"):
        run(STACK, host, paths)
    assert host.objs == before and host.pools == {}


def test_removed_vm_is_deleted_with_its_volumes(paths):
    host = FakeHost()
    run(STACK, host, paths)
    smaller = copy.deepcopy(STACK)
    smaller["vms"] = smaller["vms"][:1]
    out = run(smaller, host, paths)
    sid = short_id(STACK["id"])
    assert {"kind": "domain", "name": "app-db", "action": "delete"} in out["actions"]
    assert "app-db" not in host.objs["domain"]
    assert host.pools["lever"] == {f"{sid}-web-root.qcow2"}


def test_destroy_removes_only_this_stack(paths):
    host = FakeHost()
    run(STACK, host, paths)
    host.objs["domain"]["foreign"] = {"xml": "<domain><name>foreign</name></domain>",
                                      "active": True, "autostart": True}
    host.pools["lever"].add("ffffffff-other-root.qcow2")
    out = destroy(STACK, host, host, paths=paths)
    assert {a["name"] for a in out["actions"] if a["kind"] == "domain"} == {"app-web", "app-db"}
    assert set(host.objs["domain"]) == {"foreign"} and host.objs["network"] == {}
    assert host.pools["lever"] == {"ffffffff-other-root.qcow2"}
    assert destroy(STACK, host, host, paths=paths)["actions"] == []


def test_destroy_on_a_host_without_the_pool(paths):
    assert destroy(STACK, FakeHost(), FakeHost(), paths=paths)["actions"] == []


def test_bad_image_checksum_is_refused_and_not_kept(paths):
    host = FakeHost()

    def fetch_bad(url, dest):
        dest.write_bytes(b"not the image")

    with pytest.raises(LeverError, match="sha256"):
        apply(STACK, host, host, paths=paths, fetch=fetch_bad, wait_s=0)
    assert not list(paths.images.glob("*")) and host.objs["domain"] == {}


def test_image_larger_than_the_disk_is_refused(paths):
    small = copy.deepcopy(STACK)
    small["vms"][0]["disks"][0]["size_gib"] = 4
    with pytest.raises(LeverError, match="larger than size_gib 4"):
        run(small, FakeHost(), paths)


def test_seed_is_copied_once_and_attached(paths, tmp_path):
    seed = tmp_path / "web-seed.iso"
    seed.write_bytes(b"opaque seed")
    stack = copy.deepcopy(STACK)
    stack["vms"][0]["user_data"] = "web-seed.iso"
    host = FakeHost()
    out = run(stack, host, paths, base_dir=tmp_path)
    placed = paths.seeds / stack["id"] / "web.iso"
    assert placed.read_bytes() == b"opaque seed"
    assert {"kind": "seed", "name": "web", "action": "write"} in out["actions"]
    assert str(placed).replace(str(paths.seeds), "/var/lib/lever/seeds") in \
        host.domain_xml("app-web", True)
    assert run(stack, host, paths, base_dir=tmp_path)["actions"] == []


def test_inventory_skips_vms_libvirt_does_not_hold(paths):
    host = FakeHost()
    run(STACK, host, paths)
    host.remove_domain("app-db")
    inv = inventory(STACK, host)
    assert [v["name"] for v in inv["vms"]] == ["web"]


def test_cli_apply_and_destroy(tmp_path, monkeypatch, capsys):
    import rodeo.lever.apply as ap

    monkeypatch.setattr(ap, "Paths", lambda: Paths(images=tmp_path / "i", seeds=tmp_path / "s",
                                                    pool=str(tmp_path / "p")))
    stack = copy.deepcopy(STACK)
    del stack["vms"][0]["disks"][0]["image"]
    f = tmp_path / "stack.json"
    f.write_text(json.dumps(stack))
    host = FakeHost()
    assert cli.main(["apply", str(f)], backend=host, writer=host) == 0
    assert json.loads(capsys.readouterr().out)["inventory"]["stack"]["name"] == "app"
    assert cli.main(["plan", str(f)], backend=host) == 0
    capsys.readouterr()
    assert cli.main(["destroy", str(f)], backend=host, writer=host) == 0
    assert host.objs["domain"] == {}
    capsys.readouterr()
    host.objs["domain"]["app-db"] = {"xml": "<domain><name>app-db</name></domain>",
                                     "active": False, "autostart": False}
    assert cli.main(["apply", str(f)], backend=host, writer=host) == 1
    assert "held by unmarked" in capsys.readouterr().err
