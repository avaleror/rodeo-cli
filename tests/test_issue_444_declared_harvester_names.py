"""#444: a definition that declares harvester_node_names (even []) wins over the name
heuristic, so a lab VM outside every downstream cluster is not a Harvester node."""
from __future__ import annotations

import shutil
from pathlib import Path

import yaml

from rodeo.config import load_config
from rodeo.inventory import harvester_vm_names

DATA = Path(__file__).resolve().parent.parent / "rodeo" / "data"


def _lab(tmp_path: Path) -> Path:
    lab = tmp_path / "lab"
    lab.mkdir()
    shutil.copy(DATA / "examples" / "rancher-test" / "rodeo-plan.yaml", lab / "rodeo-plan.yaml")
    doc = yaml.safe_load((DATA / "platforms" / "rancher-test" / "definition.yaml").read_text())
    d = doc["definition"]
    assert d["harvester_node_names"] == []
    d["start_order"].append("extra1")
    d["nodes"].append({
        "name": "extra1", "template": "k3s-node", "index": 3, "hostname": "extra1",
        "uuid": "5b1f0c7e-2d3a-4e8b-9c41-6a7d8e9f0a13", "ip": "192.168.122.43",
        "config_iso_name": "", "ssh_user": "root",
        "interfaces": [{"role": "mgmt", "mac": "02:00:00:0D:6A:43"}],
        "mgmt_mac": "02:00:00:0D:6A:43",
    })
    (lab / "definition.yaml").write_text(yaml.safe_dump(doc, sort_keys=False))
    return lab


def test_declared_empty_list_is_not_replaced_by_the_heuristic(tmp_path):
    lab = _lab(tmp_path)
    cfg = load_config(str(lab / "rodeo-plan.yaml"), config_dir=str(lab))
    assert "extra1" in cfg["vms"]
    assert harvester_vm_names(cfg) == []


def test_runner_does_not_ask_for_a_harvester_token(tmp_path, monkeypatch):
    """The vars file of such a lab is written without credentials.harvester_token."""
    from rodeo.engine.runner import DeployRunner

    lab = _lab(tmp_path)
    cfg = load_config(str(lab / "rodeo-plan.yaml"), config_dir=str(lab))
    cfg.setdefault("credentials", {}).update(
        harvester_os_password="pw-os-123", rancher_admin_password="pw-admin-123",
        gitea_admin_password="pw-gitea-123")
    runner = DeployRunner(cfg, tmp_path)
    runner._write_vars_file()  # raised "credentials.harvester_token is missing" before #444
