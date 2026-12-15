"""Acceptance test for lever phase 1 PR 1: contract v0.2, loader, mark, boundary.

Copied into tests/ by the slow sensor. Do not edit the copy.
"""
from __future__ import annotations

import ast
import copy
import json
from pathlib import Path

import pytest
import yaml

STACK_ID = "5b0c1a2f-3d4e-4f60-8a71-92b3c4d5e6f7"
OTHER_ID = "0f0e0d0c-0b0a-4909-8807-060504030201"
NS = "https://lever.example/ns/stack/1"
SHA = "a" * 64

STACK = {
    "v": "0.2",
    "id": STACK_ID,
    "name": "demo",
    "owner": "team-a",
    "host": "kvm01",
    "networks": [
        {"name": "lab", "kind": "nat", "cidr": "192.168.140.0/24",
         "pxe": {"tftp_root": "/srv/tftp", "boot_file": "ipxe.efi",
                 "script_url": "http://192.168.140.1:8080/boot.ipxe"}},
        {"name": "lan", "kind": "bridge", "bridge": "br0"},
        {"name": "v100", "kind": "vlan", "parent": "br0", "tag": 100},
    ],
    "vms": [
        {
            "name": "node1",
            "memory_mib": 4096,
            "vcpus": 2,
            "firmware": "efi",
            "autostart": True,
            "disks": [
                {"name": "root", "size_gib": 40,
                 "image": {"url": "https://example.org/sles.qcow2", "sha256": SHA}},
                {"name": "data", "size_gib": 100},
            ],
            "cdrom": {"url": "https://example.org/boot.iso", "sha256": SHA},
            "nics": [
                {"name": "mgmt", "network": "lab", "ip": "192.168.140.10", "boot": 1},
                {"name": "data", "network": "lan", "mac": "0e:00:00:00:00:01"},
                {"name": "tagged", "network": "v100"},
            ],
            "user_data": "seeds/node1.yaml",
        },
        {"name": "node2", "memory_mib": 2048, "vcpus": 1, "firmware": "bios",
         "uuid": "11111111-2222-4333-8444-555555555555", "domain": "custom-node2",
         "disks": [{"name": "root", "size_gib": 20}],
         "nics": [{"name": "mgmt", "network": "lab"}]},
    ],
}

INVENTORY = {
    "v": "0.2",
    "stack": {"id": STACK_ID, "name": "demo"},
    "host": "kvm01",
    "vms": [
        {"name": "node1", "domain": "demo-node1",
         "uuid": "11111111-2222-4333-8444-555555555555",
         "readiness": "powered_on", "reboot_needed": False,
         "nics": [{"name": "mgmt", "network": "lab", "mac": "0e:12:34:56:78:9a",
                   "ip": "192.168.140.10"},
                  {"name": "data", "network": "lan", "mac": "0e:00:00:00:00:01"}]},
    ],
}

PLAN = {
    "v": "0.2",
    "stack": {"id": STACK_ID, "name": "demo"},
    "rows": [
        {"kind": "domain", "name": "demo-node1", "state": "create", "diff": []},
        {"kind": "domain", "name": "demo-node2", "state": "conflict", "diff": [],
         "holder": "unmarked"},
        {"kind": "network", "name": "demo-lab", "state": "drift",
         "diff": ["memory: 4096 MiB -> 8192 MiB"], "reboot_needed": True},
        {"kind": "domain", "name": "demo-old", "state": "delete", "diff": []},
        {"kind": "domain", "name": "demo-x", "state": "ok", "diff": []},
        {"kind": "domain", "name": "demo-y", "state": "update", "diff": ["owner: a -> b"]},
    ],
}


def _validate(kind, doc):
    from rodeo.lever.schema import validate
    return validate(kind, doc)


def _err():
    from rodeo.lever.errors import LeverSchemaError
    return LeverSchemaError


def _bad(kind, doc):
    with pytest.raises(_err()):
        _validate(kind, doc)


def test_import_without_optional_deps():
    import importlib
    import sys
    for mod in [m for m in sys.modules if m.startswith("rodeo.lever")]:
        del sys.modules[mod]
    blocked = {"jsonschema": None, "libvirt": None}
    saved = {k: sys.modules.get(k) for k in blocked}
    sys.modules.update(blocked)
    try:
        importlib.import_module("rodeo.lever")
        importlib.import_module("rodeo.lever.marks")
        importlib.import_module("rodeo.lever.schema")
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
        for mod in [m for m in sys.modules if m.startswith("rodeo.lever")]:
            del sys.modules[mod]


def test_valid_documents():
    assert _validate("stack", copy.deepcopy(STACK))["id"] == STACK_ID
    _validate("inventory", copy.deepcopy(INVENTORY))
    _validate("plan", copy.deepcopy(PLAN))


def test_schema_files_are_v02_and_avoid_rodeo_dev():
    from importlib.resources import files
    root = files("rodeo").joinpath("data/schema")
    for name in ("stack", "inventory", "plan"):
        text = root.joinpath(f"{name}.schema.json").read_text()
        data = json.loads(text)
        assert "rodeo.dev" not in text
        want = "0.3" if name == "stack" else "0.2"
        assert data["$id"] == f"https://lever.example/schema/{name}/{want}"
        assert data["properties"]["v"] == ({"enum": ["0.2", "0.3", "0.4", "0.5"]} if name == "stack" else {"const": "0.2"})


@pytest.mark.parametrize("mutate", [
    lambda s: s.pop("id"),
    lambda s: s.update(id="not-a-uuid"),
    lambda s: s.update(v="0.1"),
    lambda s: s.update(harvester={"x": 1}),
    lambda s: s.update(name="Bad Name"),
    lambda s: s["networks"][0].pop("cidr"),
    lambda s: s["networks"][0].update(cidr="192.168.140.0"),
    lambda s: s["networks"][1].pop("bridge"),
    lambda s: s["networks"][2].pop("tag"),
    lambda s: s["networks"][2].update(tag=5000),
    lambda s: s["networks"][0].update(kind="default"),
    lambda s: s["vms"][0]["disks"][0]["image"].pop("sha256"),
    lambda s: s["vms"][0]["disks"][0]["image"].update(sha256="abc"),
    lambda s: s["vms"][0]["nics"][1].update(mac="02:00:00:0D:62:AA"),
    lambda s: s["vms"][0].update(firmware="uefi-secure"),
    lambda s: s["vms"][0]["nics"][0].update(colour="red"),
    lambda s: s["vms"][0].update(memory_mib=64),
])
def test_stack_rejects(mutate):
    doc = copy.deepcopy(STACK)
    mutate(doc)
    _bad("stack", doc)


@pytest.mark.parametrize("mutate", [
    lambda d: d.update(harvester={}),
    lambda d: d["vms"][0].update(readiness="maybe"),
    lambda d: d["vms"][0]["nics"][0].pop("mac"),
    lambda d: d["stack"].pop("id"),
])
def test_inventory_rejects(mutate):
    doc = copy.deepcopy(INVENTORY)
    mutate(doc)
    _bad("inventory", doc)


@pytest.mark.parametrize("mutate", [
    lambda d: d["rows"][0].update(state="replace"),
    lambda d: d["rows"][0].update(kind="volume-ish"),
    lambda d: d.update(v="0.1"),
])
def test_plan_rejects(mutate):
    doc = copy.deepcopy(PLAN)
    mutate(doc)
    _bad("plan", doc)


def _write(tmp_path, doc, suffix=".yaml"):
    p = tmp_path / f"stack{suffix}"
    p.write_text(yaml.safe_dump(doc) if suffix == ".yaml" else json.dumps(doc))
    return p


def test_load_stack_yaml_and_json(tmp_path):
    from rodeo.lever.schema import load_stack
    assert load_stack(_write(tmp_path, STACK))["name"] == "demo"
    assert load_stack(_write(tmp_path, STACK, ".json"))["name"] == "demo"


@pytest.mark.parametrize("mutate", [
    lambda s: s["vms"][1].update(name="node1"),
    lambda s: s["vms"][0]["nics"][1].update(name="mgmt"),
    lambda s: s["vms"][0]["nics"][0].update(network="nowhere"),
])
def test_load_stack_cross_checks(tmp_path, mutate):
    from rodeo.lever.schema import load_stack
    doc = copy.deepcopy(STACK)
    mutate(doc)
    with pytest.raises(_err()):
        load_stack(_write(tmp_path, doc))


def _domain(mark: str = "", description: str = "") -> str:
    meta = f"<metadata>{mark}</metadata>" if mark else ""
    desc = f"<description>{description}</description>" if description else ""
    return f"<domain type='kvm'><name>x</name>{desc}{meta}</domain>"


MARK = (f"<lever:stack xmlns:lever='{NS}'><lever:id>{STACK_ID}</lever:id>"
        "<lever:name>demo</lever:name><lever:owner>team-a</lever:owner>"
        "<lever:host>kvm01</lever:host><lever:generation>4</lever:generation>"
        "<lever:spec-hash>sha256:9f2e</lever:spec-hash></lever:stack>")


def test_read_mark():
    from rodeo.lever import marks
    assert marks.NS == NS
    m = marks.read_mark(_domain(MARK))
    assert m["id"] == STACK_ID and m["name"] == "demo" and m["owner"] == "team-a"
    assert m["host"] == "kvm01" and m["generation"] == 4 and m["spec_hash"] == "sha256:9f2e"
    assert marks.read_mark(_domain(description="rodeo:plan=demo")) is None
    assert marks.read_mark("") is None
    other_ns = MARK.replace(NS, "https://elsewhere.example/ns")
    assert marks.read_mark(_domain(other_ns)) is None


def test_split_owned():
    from rodeo.lever.marks import split_owned
    xml = {
        "mine": _domain(MARK),
        "legacy": _domain(description="rodeo:plan=demo"),
        "theirs": _domain(MARK.replace(STACK_ID, OTHER_ID)),
        "gone": "",
    }
    owned, foreign = split_owned(xml, STACK_ID)
    assert owned == ["mine"]
    assert sorted(foreign) == [("legacy", "unmarked"), ("theirs", OTHER_ID)]


def test_lab_rule_unchanged():
    from rodeo.engine.libvirt import names_safe_to_clean
    safe, foreign = names_safe_to_clean(["a"], {"a": "<domain/>"}, "demo")
    assert safe == ["a"] and foreign == []


def test_lever_imports_nothing_else_from_rodeo():
    root = Path(__file__).resolve().parents[1] / "rodeo" / "lever"
    assert root.is_dir()
    bad = []
    for py in root.rglob("*.py"):
        rel_pkg = py.relative_to(root.parent.parent).with_suffix("").parts[:-1]
        tree = ast.parse(py.read_text())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    base = list(rel_pkg[: len(rel_pkg) - node.level + 1])
                    names = [".".join(base + ([node.module] if node.module else []))]
                else:
                    names = [node.module or ""]
            for n in names:
                if (n == "rodeo" or n.startswith("rodeo.")) and not (
                    n == "rodeo.lever" or n.startswith("rodeo.lever.")
                ):
                    bad.append(f"{py.name}: {n}")
    assert not bad, bad
