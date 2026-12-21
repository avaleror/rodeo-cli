"""rodeo clean hands what lever created to lever destroy (phase 4b)."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from rodeo import lab_inventory
from rodeo.commands import clean as clean_mod
from rodeo.state import load_state, save_state

SID = "3a9c1e7b-2d4f-4e81-9b60-7c5d4e3f2a10"
SID2 = "5b1d3f60-8a2c-4e73-9d15-0f6e7a8b9c21"


def with_stack_id(plan: str, sid: str) -> None:
    state = load_state(plan)
    state["lever"] = {"stack_id": sid}
    save_state(state, plan)


class _Dom:
    def __init__(self, name, xml):
        self._n, self._x = name, xml

    def name(self):
        return self._n

    def XMLDesc(self, *a):
        return self._x


class _Conn:
    def __init__(self, domains):
        self.domains = domains

    def listAllDomains(self, *a):
        return [_Dom(n, x) for n, x in self.domains.items()]

    def lookupByName(self, name):
        return _Dom(name, self.domains[name])


class FakeLv:
    calls: list = []
    owners: dict = {}  # domain -> plan stamped in its description (rodeo's mark)

    def __init__(self, uri):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def domain_xml(self, name):
        owner = FakeLv.owners.get(name)
        return f"<domain><description>rodeo:plan={owner}</description></domain>" if owner else None

    @property
    def conn(self):
        # clean reads ownership straight from the libvirt connection.
        return _Conn({n: self.domain_xml(n) for n in FakeLv.owners})

    def is_running(self, name):
        return False

    def destroy(self, name):
        FakeLv.calls.append(("destroy", name))

    def undefine(self, name):
        pass

    def list_all_domain_names(self):
        return []

    def net_destroy(self, name):
        pass

    def net_undefine(self, name):
        pass


@pytest.fixture
def lever_calls(monkeypatch):
    import rodeo.lever.apply as apply_mod
    import rodeo.lever.backend as backend_mod
    import rodeo.lever.writer as writer_mod

    calls = []

    def fake_destroy(stack, backend, writer, paths=None):
        calls.append(stack["id"])
        FakeLv.calls.append(("lever", stack["id"]))
        if calls_error:
            raise calls_error[0]
        return {"actions": [{"kind": "domain", "name": "lvbm-c1", "action": "delete"},
                            {"kind": "volume", "name": "3a9c1e7b-c1-root.qcow2", "action": "delete"}],
                "reboot_needed": [], "restart_needed": []}

    calls_error: list = []
    monkeypatch.setattr(apply_mod, "destroy", fake_destroy)
    monkeypatch.setattr(backend_mod, "LibvirtBackend", lambda uri: object())
    monkeypatch.setattr(writer_mod, "LibvirtWriter", lambda uri: object())
    monkeypatch.setattr(clean_mod, "is_root", lambda: True)
    monkeypatch.setattr(clean_mod, "LibvirtDriver", FakeLv)
    FakeLv.calls = []
    FakeLv.owners = {}
    return calls, calls_error


def lab(tmp_path: Path, name: str, **extra) -> Path:
    d = tmp_path / name
    d.mkdir()
    images = tmp_path / "images"
    images.mkdir(exist_ok=True)
    plan = {"name": name, "type": "rancher", "storage": {"image_dir": str(images)},
            "vms": {"rancher": {}}, **extra}
    (d / "rodeo-plan.yaml").write_text(yaml.dump(plan))
    return d


def test_known_stack_id_never_creates_one():
    assert lab_inventory.known_stack_id("nolab") is None
    assert "lever" not in load_state("nolab")
    with_stack_id("lab1", SID)
    assert lab_inventory.known_stack_id("lab1") == SID


def test_stack_ids_for_one_plan_and_for_all():
    with_stack_id("lab1", SID)
    with_stack_id("lab2", SID2)
    save_state({"phases": {}}, "lab3")
    assert clean_mod._lever_stack_ids("lab1") == [SID]
    assert clean_mod._lever_stack_ids("lab3") == []
    assert sorted(clean_mod._lever_stack_ids(None)) == sorted([SID, SID2])


def test_clean_runs_lever_destroy_before_the_old_path(tmp_path, lever_calls):
    calls, _ = lever_calls
    d = lab(tmp_path, "lvbm", provisioner="lever")
    with_stack_id("lvbm", SID)
    result = CliRunner().invoke(clean_mod.clean_cmd, ["--yes", "--hard", "--config-dir", str(d)])
    assert result.exit_code == 0, result.output
    assert calls == [SID]
    assert FakeLv.calls[0] == ("lever", SID)
    assert "lever domain lvbm-c1" in result.output
    assert "lever volume 3a9c1e7b-c1-root.qcow2" in result.output


def test_clean_skips_lever_when_the_lab_has_no_stack_id(tmp_path, lever_calls):
    calls, _ = lever_calls
    d = lab(tmp_path, "plain")
    result = CliRunner().invoke(clean_mod.clean_cmd, ["--yes", "--hard", "--config-dir", str(d)])
    assert result.exit_code == 0, result.output
    assert calls == []


def test_clean_keeps_the_stack_id(tmp_path, lever_calls):
    d = lab(tmp_path, "lvbm", provisioner="lever")
    with_stack_id("lvbm", SID)
    CliRunner().invoke(clean_mod.clean_cmd, ["--yes", "--hard", "--config-dir", str(d)])
    assert lab_inventory.known_stack_id("lvbm") == SID


@pytest.mark.parametrize("prov, loud", [("lever", True), ("ansible", False)])
def test_lever_failure_never_stops_clean(tmp_path, lever_calls, prov, loud):
    from rodeo.lever.errors import LeverError

    calls, err = lever_calls
    err.append(LeverError("lever needs libvirt-python"))
    d = lab(tmp_path, "lvbm", provisioner=prov)
    with_stack_id("lvbm", SID)
    FakeLv.owners = {"rancher": "lvbm"}
    result = CliRunner().invoke(clean_mod.clean_cmd, ["--yes", "--hard", "--config-dir", str(d)])
    assert result.exit_code == 0, result.output
    assert "lever destroy failed (LeverError: lever needs libvirt-python)" in result.output
    assert ("destroy", "rancher") in FakeLv.calls


def test_clean_all_destroys_every_lever_stack(tmp_path, lever_calls, monkeypatch):
    calls, _ = lever_calls
    with_stack_id("lab1", SID)
    with_stack_id("lab2", SID2)
    result = CliRunner().invoke(clean_mod.clean_cmd, ["--yes", "--hard", "--all"])
    assert result.exit_code == 0, result.output
    assert sorted(calls) == sorted([SID, SID2])


def test_nm_drop_in_adds_lever_bridges_only_on_lever():
    import jinja2

    root = Path(__file__).parent.parent / "rodeo/data/ansible/roles/kvm_host/tasks/libvirt.yml"
    task = next(t for t in yaml.safe_load(root.read_text())
                if t.get("name", "").startswith("Mark virbr0 and vnet*"))
    tmpl = jinja2.Template(task["ansible.builtin.copy"]["content"])
    base = "[keyfile]\nunmanaged-devices=interface-name:virbr0;interface-name:vnet*"
    assert tmpl.render().rstrip("\n") == base
    assert tmpl.render(provisioner="ansible").rstrip("\n") == base
    assert tmpl.render(provisioner="lever").rstrip("\n") == base + ";interface-name:lv*"


def test_vars_file_carries_the_provisioner():
    import inspect

    from rodeo.engine.runner import DeployRunner

    assert '"provisioner":           provisioner(self.cfg),' in inspect.getsource(DeployRunner._write_vars_file)
