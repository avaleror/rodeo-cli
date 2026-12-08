"""Extra plan checks: the normaliser and the rows the acceptance test does not pin."""
from __future__ import annotations

import copy

from rodeo.lever.plan import diff, managed, plan
from tests.test_lever_plan import STACK, Fake, _applied


def _dom(mem: str, machine: str = "q35", os_extra: str = "") -> str:
    return (f"<domain type='kvm'><name>x</name><memory {mem}</memory>"
            f"<os{os_extra}><type machine='{machine}'>hvm</type></os></domain>")


def test_memory_units_normalise():
    want = managed(_dom("unit='MiB'>4096"))
    assert managed(_dom("unit='GiB'>4"))["memory"] == want["memory"] == "4096 MiB"
    assert managed(_dom(">4194304"))["memory"] == "4096 MiB"
    assert managed(_dom("unit='KB'>1024000"))["memory"] == "1000000 KiB"


def test_machine_alias_and_firmware_from_loader():
    a = managed(_dom("unit='MiB'>1", "pc-q35-9.1", os_extra=" firmware='efi'"))
    b = managed(_dom("unit='MiB'>1").replace("</os>", "<loader type='pflash'>/x</loader></os>"))
    assert a["machine"] == b["machine"] == "q35"
    assert a["firmware"] == b["firmware"] == "efi"
    assert managed(_dom("unit='MiB'>1", "pc-i440fx-8.2"))["machine"] == "pc"


def test_diff_reads_host_to_rendered():
    assert diff({"memory": "8192 MiB"}, {"memory": "4096 MiB"}) == [
        "memory: 8192 MiB -> 4096 MiB"]
    assert diff({}, {"tpm": "crb"}) == ["tpm: (none) -> crb"]


def test_owner_edit_is_update_with_owner_diff():
    doms, nets = _applied()
    stack = copy.deepcopy(STACK)
    stack["owner"] = "team-b"
    rows = {r["name"]: r for r in plan(stack, Fake(doms, nets))["rows"]}
    assert rows["demo-node1"]["state"] == "update"
    assert "mark owner: team-a -> team-b" in rows["demo-node1"]["diff"]
    assert rows["demo-lab"]["state"] == "update"


def test_our_leftover_network_is_delete():
    doms, nets = _applied()
    nets["demo-old"] = nets["demo-lab"]
    rows = {r["name"]: r["state"] for r in plan(copy.deepcopy(STACK), Fake(doms, nets))["rows"]}
    assert rows["demo-old"] == "delete"


def test_stopped_domain_live_xml_equals_inactive_so_no_reboot():
    doms, nets = _applied()
    doms["demo-node1"] = (doms["demo-node1"][0],) * 2
    rows = {r["name"]: r for r in plan(copy.deepcopy(STACK), Fake(doms, nets))["rows"]}
    assert rows["demo-node1"]["reboot_needed"] is False
