"""Schema validation, Q7 NAT refuse, Q9 opaque pass-through."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from rodeo.lever.errors import LeverNetworkError, LeverSchemaError
from rodeo.lever.inventory_out import build_inventory_document, build_plan_document, planned_vm_rows
from rodeo.lever.opaque import attach_opaque_user_data, seed_payload
from rodeo.lever.stack import load_stack_file, refuse_shared_nat

FIXTURES = Path(__file__).parent / "fixtures" / "lever"


def test_minimal_bridge_stack_loads():
    stack = load_stack_file(FIXTURES / "minimal-bridge.stack.yaml")
    assert stack["name"] == "demo-prod"
    assert stack["networks"][0]["mode"] == "bridge"


def test_virbr0_refused_even_with_bridge_mode():
    with pytest.raises(LeverNetworkError, match="virbr0|default"):
        load_stack_file(FIXTURES / "nat-refused.stack.yaml")


def test_refuse_nat_mode_dict():
    with pytest.raises(LeverNetworkError, match="bridge-only"):
        refuse_shared_nat(
            {
                "name": "x",
                "networks": [{"name": "n1", "mode": "nat"}],
            }
        )


def test_schema_rejects_nat_mode(tmp_path):
    path = tmp_path / "nat.yaml"
    path.write_text(
        """
$schema: https://rodeo.dev/schema/stack-v0.1.json
v: "0.1"
name: bad
networks:
  - name: n1
    mode: nat
vms:
  - name: a
""",
        encoding="utf-8",
    )
    with pytest.raises(LeverSchemaError):
        load_stack_file(path)


def test_plan_and_inventory_validate():
    stack = load_stack_file(FIXTURES / "minimal-bridge.stack.yaml")
    plan = build_plan_document(stack)
    assert plan["v"] == "0.1"
    assert any(a["op"] == "define" and a["target"] == "prod1" for a in plan["actions"])
    assert any(a["op"] == "start" and a["target"] == "prod1" for a in plan["actions"])
    assert not any(a["op"] == "start" and a["target"] == "prod2" for a in plan["actions"])
    inv = build_inventory_document(stack, planned_vm_rows(stack))
    assert inv["stack"] == "demo-prod"
    assert "harvester" not in inv
    assert all("metadata" in vm for vm in inv["vms"])


def test_plan_inventory_golden():
    stack = load_stack_file(FIXTURES / "minimal-bridge.stack.yaml")
    plan = build_plan_document(stack)
    inv = build_inventory_document(stack, planned_vm_rows(stack))
    assert plan == json.loads((FIXTURES / "minimal-bridge.plan.json").read_text())
    assert inv == json.loads((FIXTURES / "minimal-bridge.inventory.json").read_text())


def test_opaque_user_data_untouched():
    stack = load_stack_file(FIXTURES / "minimal-bridge.stack.yaml")
    vm = stack["vms"][0]
    blob = attach_opaque_user_data(vm)
    assert blob is not None
    assert "iptables" in blob
    seed = seed_payload(vm)
    assert seed["opaque_user_data"] == blob
    # Must not rewrite: same string identity path
    assert "iptables -A INPUT" in seed["opaque_user_data"]


def test_invalid_stack_missing_version(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text(
        json.dumps(
            {
                "$schema": "https://rodeo.dev/schema/stack-v0.1.json",
                "name": "x",
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(LeverSchemaError):
        load_stack_file(path)
