"""Library API with a fake backend (no KVM)."""
from __future__ import annotations

from pathlib import Path

import pytest

from rodeo.lever import apply, destroy, plan
from rodeo.lever.errors import LeverOwnershipError
from rodeo.lever.inventory_out import planned_vm_rows
from rodeo.lever.markers import lever_marker

FIXTURES = Path(__file__).parent / "fixtures" / "lever"


class FakeBackend:
    name = "fake"

    def __init__(self) -> None:
        self.xml: dict[str, str] = {}
        self.started: list[str] = []
        self.stopped: list[str] = []
        self.destroyed: list[str] = []

    def ensure_live(self) -> None:
        return None

    def observe_domain_xml(self, vm_name: str) -> str:
        return self.xml.get(vm_name, "")

    def domain_absent(self, vm_name: str) -> bool:
        return vm_name not in self.xml

    def start_vm(self, vm_name: str) -> None:
        self.started.append(vm_name)

    def stop_vm(self, vm_name: str) -> None:
        self.stopped.append(vm_name)

    def destroy_vm(self, vm_name: str) -> None:
        self.destroyed.append(vm_name)
        self.xml.pop(vm_name, None)

    def apply_define(self, stack, *, seeds):
        assert all(
            "opaque_user_data" not in s or isinstance(s.get("opaque_user_data"), str)
            for s in seeds
        )
        rows = planned_vm_rows(stack)
        for row in rows:
            self.xml[row["name"]] = (
                f"<domain><description>{lever_marker(stack['name'])}</description></domain>"
            )
        return rows


def test_plan_offline():
    doc = plan(FIXTURES / "minimal-bridge.stack.yaml")
    assert doc["stack"] == "demo-prod"
    assert doc["actions"]


def test_apply_writes_inventory(tmp_path):
    out = tmp_path / "inventory.json"
    be = FakeBackend()
    inv = apply(FIXTURES / "minimal-bridge.stack.yaml", inventory_path=out, backend=be)
    assert out.is_file()
    assert inv["vms"][0]["metadata"]["stack"] == "demo-prod"
    assert "prod1" in be.started
    assert "prod2" not in be.started
    by_name = {vm["name"]: vm for vm in inv["vms"]}
    assert by_name["prod1"]["readiness"] == "powered_on"
    assert by_name["prod2"]["readiness"] == "defined"


def test_destroy_refuses_unmarked():
    be = FakeBackend()
    be.xml["prod1"] = "<domain><name>prod1</name></domain>"
    be.xml["prod2"] = (
        f"<domain><description>{lever_marker('demo-prod')}</description></domain>"
    )
    with pytest.raises(LeverOwnershipError, match="unmarked"):
        destroy(FIXTURES / "minimal-bridge.stack.yaml", backend=be)


def test_destroy_owned_and_observe_gone():
    be = FakeBackend()
    marker = lever_marker("demo-prod")
    be.xml["prod1"] = f"<domain><description>{marker}</description></domain>"
    be.xml["prod2"] = f"<domain><description>{marker}</description></domain>"
    result = destroy(FIXTURES / "minimal-bridge.stack.yaml", backend=be)
    assert set(result["destroyed"]) == {"prod1", "prod2"}
    assert be.xml == {}
