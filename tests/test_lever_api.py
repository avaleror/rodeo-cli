"""Library API: plan works; mutating verbs defer."""
from __future__ import annotations

from pathlib import Path

import pytest

from rodeo.lever import LeverError, apply, destroy, plan, start, stop

FIXTURES = Path(__file__).parent / "fixtures" / "lever"


def test_plan_offline():
    doc = plan(FIXTURES / "minimal-bridge.stack.yaml")
    assert doc["stack"] == "demo-prod"
    assert doc["actions"]
    assert doc["errors"] == []


@pytest.mark.parametrize("fn", [apply, destroy, start, stop])
def test_mutating_verbs_deferred(fn):
    with pytest.raises(LeverError, match="deferred|D7|reconciler"):
        fn(FIXTURES / "minimal-bridge.stack.yaml")
