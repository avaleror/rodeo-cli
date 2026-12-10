"""Overlap checks the acceptance test does not pin."""
from __future__ import annotations

import copy

import pytest

from rodeo.lever.apply import apply
from rodeo.lever.errors import LeverError
from rodeo.lever.plan import plan
from tests.test_lever_net_overlap import OURS, STACK, Host, net_xml, row


class Counting(Host):
    def __init__(self, **networks):
        super().__init__(**networks)
        self.reads = 0

    def network_names(self):
        self.reads += 1
        return super().network_names()


def test_one_line_per_clashing_network_and_first_holder_wins():
    r = row(Host(a=(net_xml("a", "192.168.122.1", prefix="24"), True),
                 b=(net_xml("b", "192.168.0.1", prefix="16"), True),
                 c=(net_xml("c", "10.0.0.1", prefix="8"), True)))
    assert r["holder"] == "unmarked"
    assert r["diff"] == [
        "cidr 192.168.122.0/24 overlaps network a (192.168.122.0/24, active)",
        "cidr 192.168.122.0/24 overlaps network b (192.168.0.0/16, active)"]


def test_foreign_networks_are_listed_once_per_plan():
    stack = copy.deepcopy(STACK)
    stack["networks"].append({"name": "lab2", "kind": "nat", "cidr": "192.168.124.0/24"})
    host = Counting(default=(net_xml("default", "192.168.122.1", prefix="24"), True))
    rows = {r["name"]: r["state"] for r in plan(stack, host)["rows"]}
    assert rows == {OURS: "conflict", "ov-lab2": "create"}
    assert host.reads == 2  # once for the overlap check, once for leftovers


def test_name_conflict_keeps_its_holder_and_empty_diff():
    other = "2d4f6b8c-0e1a-4b3d-9f5c-7e9a1b2d4f6c"
    r = row(Host(**{OURS: (net_xml(OURS, "192.168.122.1", prefix="24", stack_id=other), True)}))
    assert r["state"] == "conflict" and r["holder"] == other and r["diff"] == []


def test_apply_error_carries_the_diff_line():
    host = Host(default=(net_xml("default", "192.168.122.1", prefix="24"), True))
    with pytest.raises(LeverError, match=r"overlaps network default \(192\.168\.122\.0/24"):
        apply(STACK, host, object())
