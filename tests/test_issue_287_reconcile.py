"""Issue #287 (part 2): `up --reconcile` on memory or vCPU drift resets only the
`vms` phase, so the phases after it stay done and nothing is reinstalled. DHCP
drift still resets from `vms` onwards: later phases use those addresses."""
from __future__ import annotations

import inspect

import pytest

from rodeo.drift import DriftReport, VmChange
from rodeo.profiles.suse_virt import SuseVirtProfile
from rodeo.state import is_phase_done, mark_phase_done

PLAN = "lab"
PHASES = SuseVirtProfile().phases
AFTER = PHASES[PHASES.index("vms") + 1:]
BEFORE = PHASES[:PHASES.index("vms")]


def _all_done():
    for p in PHASES:
        mark_phase_done(p, PLAN)


def _report(*kinds, reachable=True):
    return DriftReport(reachable=reachable, vm_changes=[
        VmChange(name=f"h{i}", kind=k, desired="x", from_value=1, to_value=2) for i, k in enumerate(kinds)])


def _reset(report):
    from rodeo.drift import reconcile_reset
    return reconcile_reset(report, PLAN, PHASES)


def test_the_profile_has_phases_after_vms():
    assert AFTER, "the test needs phases after vms to mean anything"


@pytest.mark.parametrize("kinds", [("memory",), ("vcpu",), ("memory", "vcpu")])
def test_resource_drift_resets_only_vms(kinds):
    _all_done()
    reset = _reset(_report(*kinds))
    assert list(reset) == ["vms"]
    assert not is_phase_done("vms", PLAN)
    assert all(is_phase_done(p, PLAN) for p in BEFORE + AFTER)


@pytest.mark.parametrize("kinds", [("dhcp",), ("memory", "dhcp")])
def test_dhcp_drift_still_resets_from_vms_onwards(kinds):
    _all_done()
    reset = _reset(_report(*kinds))
    assert list(reset) == ["vms", *AFTER]
    assert not any(is_phase_done(p, PLAN) for p in ["vms", *AFTER])
    assert all(is_phase_done(p, PLAN) for p in BEFORE)


def test_no_drift_or_an_unreachable_host_resets_nothing():
    _all_done()
    assert list(_reset(_report())) == []
    assert list(_reset(_report("memory", reachable=False))) == []
    assert all(is_phase_done(p, PLAN) for p in PHASES)


def test_the_runner_uses_it():
    from rodeo.engine import runner
    src = inspect.getsource(runner)
    assert "reconcile_reset(" in src
    assert 'reset_from("vms"' not in src
