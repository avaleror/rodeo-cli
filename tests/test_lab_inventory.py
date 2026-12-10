"""lever phase 2: `rodeo up` writes the lab's lever v0.2 inventory beside its state."""
from __future__ import annotations

import json
import re
import stat
import uuid
from pathlib import Path

import pytest
import yaml

from rodeo import lab_inventory
from rodeo.engine.runner import DeployComplete, DeployRunner, LogLine
from rodeo.lever.schema import validate
from rodeo.state import load_state
from tests.conftest import drain

EXAMPLES = Path(__file__).parent.parent / "rodeo" / "data" / "examples"
UUID4_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")


def domain_xml(name: str, macs: list[str], network: str = "default", bridge: str = "") -> str:
    nics = []
    for mac in macs:
        src = f"<source bridge='{bridge}'/>" if bridge else f"<source network='{network}'/>"
        kind = "bridge" if bridge else "network"
        nics.append(f"<interface type='{kind}'><mac address='{mac}'/>{src}</interface>")
    return (f"<domain type='kvm'><name>{name}</name><uuid>{uuid.uuid4()}</uuid>"
            f"<devices>{''.join(nics)}</devices></domain>")


def fake_libvirt(cfg: dict, missing: set[str] = frozenset(), running: set[str] | None = None):
    """domain_xml and is_running callables built from the lab's own definition MACs."""
    xmls = {}
    for _name, domain, node in lab_inventory.lab_vms(cfg):
        if domain in missing:
            continue
        macs = [str(i["mac"]) for i in node.get("interfaces") or [] if i.get("mac")]
        xmls[domain] = domain_xml(domain, macs or ["52:54:00:aa:bb:cc"])
    on = set(xmls) if running is None else running
    return (lambda d: xmls.get(d, "")), (lambda d: d in on)


def virt_cfg() -> dict:
    return {
        "type": "suse-virt",
        "name": "virt-lab",
        "libvirt": {"uri": "test:///default"},
        "network": {"vip": "192.168.122.10"},
        "vms": {"harvester1": {"ip": "192.168.122.11"}, "harvester2": {}, "harvester3": {},
                "rancher": {"ip": "192.168.122.9"}},
    }


def test_stack_id_is_random_uuid4_and_kept_in_state():
    first = lab_inventory.stack_id("lab-a")
    assert UUID4_RE.match(first)
    assert lab_inventory.stack_id("lab-a") == first
    assert load_state("lab-a")["lever"]["stack_id"] == first
    assert lab_inventory.stack_id("lab-b") != first


def test_stack_id_replaces_a_broken_value():
    from rodeo.state import save_state

    save_state({"lever": {"stack_id": "not-a-uuid"}}, "lab-c")
    assert UUID4_RE.match(lab_inventory.stack_id("lab-c"))


def test_virt_lab_inventory_is_valid_and_names_nics_by_role():
    cfg = virt_cfg()
    xml, running = fake_libvirt(cfg, running={"harvester1"})
    doc = validate("inventory", lab_inventory.build(cfg, xml, running, host="kvm01"))
    assert doc["stack"]["name"] == "virt-lab"
    assert doc["host"] == "kvm01"
    vms = {vm["name"]: vm for vm in doc["vms"]}
    assert vms["harvester1"]["readiness"] == "powered_on"
    assert vms["harvester2"]["readiness"] == "defined"
    h1 = vms["harvester1"]
    mgmt = [n for n in h1["nics"] if n["name"] == "mgmt"]
    assert mgmt and mgmt[0]["ip"] == "192.168.122.11"
    assert all(n["mac"] == n["mac"].lower() for n in h1["nics"])
    assert len({n["name"] for n in h1["nics"]}) == len(h1["nics"])


def test_missing_domains_are_left_out():
    cfg = virt_cfg()
    xml, running = fake_libvirt(cfg, missing={"harvester3"})
    doc = lab_inventory.build(cfg, xml, running, host="kvm01")
    assert "harvester3" not in {vm["name"] for vm in doc["vms"]}


def test_bridge_nic_reports_the_host_bridge():
    cfg = {"type": "fake", "name": "br-lab", "vms": {"vm1": {"ip": "10.0.0.5"}}}
    xml = domain_xml("vm1", ["52:54:00:00:00:01", "52:54:00:00:00:02"], bridge="br0")
    doc = validate("inventory", lab_inventory.build(cfg, lambda d: xml, lambda d: False, "h"))
    nics = doc["vms"][0]["nics"]
    assert [n["network"] for n in nics] == ["br0", "br0"]
    assert [n["name"] for n in nics] == ["nic0", "nic1"]
    assert nics[0]["ip"] == "10.0.0.5" and "ip" not in nics[1]


def _example_cfgs():
    for lab in sorted(EXAMPLES.iterdir()):
        plan = lab / "rodeo-plan.yaml"
        if not plan.exists():
            continue
        cfg = yaml.safe_load(plan.read_text()) or {}
        if cfg.get("type") in ("lab-in-a-box", "kvm-hosts"):
            continue
        cfg.setdefault("name", lab.name)
        if (lab / "definition.yaml").exists():
            cfg["config_dir"] = str(lab)
        yield pytest.param(cfg, id=lab.name)


@pytest.mark.parametrize("cfg", list(_example_cfgs()))
def test_every_shipped_profile_gives_a_valid_inventory(cfg):
    vms = lab_inventory.lab_vms(cfg)
    if not vms:
        pytest.skip("profile has no lab VMs")
    xml, running = fake_libvirt(cfg)
    doc = validate("inventory", lab_inventory.build(cfg, xml, running, host="kvm01"))
    assert [vm["name"] for vm in doc["vms"]] == [name for name, _d, _n in vms]


def test_write_is_json_0644_and_remove_deletes_it():
    doc = {"v": "0.2", "stack": {"id": str(uuid.uuid4()), "name": "w"}, "host": "h", "vms": []}
    path = lab_inventory.write(doc, "w")
    assert path == lab_inventory.inventory_path("w")
    assert json.loads(path.read_text()) == doc
    assert stat.S_IMODE(path.stat().st_mode) == 0o644
    lab_inventory.write(doc, "other")
    assert lab_inventory.remove("w") == [path]
    assert not path.exists() and lab_inventory.inventory_path("other").exists()
    assert lab_inventory.remove(None) == [lab_inventory.inventory_path("other")]


@pytest.fixture
def vms_profile(fake_profile, monkeypatch):
    monkeypatch.setattr(type(fake_profile), "phases", ["alpha", "vms", "beta"])
    monkeypatch.setattr(DeployRunner, "_write_vars_file", lambda self: Path("/dev/null"))
    return fake_profile


def test_runner_writes_inventory_after_vms_and_at_the_end(vms_profile, fake_cfg, monkeypatch):
    calls = []
    monkeypatch.setattr(lab_inventory, "write_from_libvirt",
                        lambda cfg: calls.append(cfg["name"]) or Path("/x/inv.json"))
    events, _ = drain(DeployRunner(fake_cfg, Path("."), install_collections=False, reconcile=False).run())
    assert calls == ["test-plan", "test-plan"]
    assert any(isinstance(e, LogLine) and "lever inventory: /x/inv.json" in e.line for e in events)
    assert isinstance(events[-1], DeployComplete)


def test_runner_inventory_failure_is_only_a_warning(vms_profile, fake_cfg, monkeypatch):
    def boom(cfg):
        raise RuntimeError("no libvirt")

    monkeypatch.setattr(lab_inventory, "write_from_libvirt", boom)
    events, _ = drain(DeployRunner(fake_cfg, Path("."), install_collections=False, reconcile=False).run())
    assert any(isinstance(e, LogLine) and "not written" in e.line for e in events)
    assert isinstance(events[-1], DeployComplete)
