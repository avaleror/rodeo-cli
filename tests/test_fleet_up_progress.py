"""Acceptance test for issue #332: fleet up shows every lab's deploy state on the instructor page. Do not edit the copy."""
from __future__ import annotations

import json

from rodeo.commands import fleet_up_cmd as up
from rodeo.config import ConfigError
from rodeo.fleet.inventory import load_inventory
from tests.test_fleet_up import _inventory_file, _ok


def _run(tmp_path, monkeypatch, *, portal=True, admin=None):
    path = _inventory_file(tmp_path, portal=portal)
    rounds = iter([[_ok("s1"), _ok("s2", done=False)], [_ok("s1"), _ok("s2")]])
    monkeypatch.setattr("rodeo.fleet.status.fleet_status", lambda *a, **k: next(rounds))
    calls = []

    def record(inventory, args, *, stdin=None, raw=False):
        calls.append((args[0], json.loads(stdin) if stdin else None))
        if admin:
            return admin(args)
        return {}

    monkeypatch.setattr("rodeo.fleet.portal.portal_admin", record)
    lines = []
    outcome = up.wait_for_labs(load_inventory(path), path, minutes=5, echo=lines.append, sleep=lambda _: None)
    return outcome, calls, lines


def test_every_poll_pushes_progress_for_every_lab(tmp_path, monkeypatch):
    outcome, calls, _ = _run(tmp_path, monkeypatch)
    assert outcome == ("ok", [])
    pushes = [data for cmd, data in calls if cmd == "progress"]
    assert len(pushes) == 2
    assert set(pushes[0]) == {"s1", "s2"}
    assert pushes[0]["s2"]["state"] != "ok" and pushes[1]["s2"]["state"] == "ok"


def test_labs_still_building_are_listed_once_and_never_published(tmp_path, monkeypatch):
    _, calls, _ = _run(tmp_path, monkeypatch)
    imports = [data for cmd, data in calls if cmd == "import"]
    assert len(imports) == 1
    assert [r["id"] for r in imports[0]] == ["s2"]
    assert all(r["ready"] is False for r in imports[0])
    assert all(cmd in ("import", "progress") for cmd, _ in calls)


def test_no_portal_no_push(tmp_path, monkeypatch):
    outcome, calls, _ = _run(tmp_path, monkeypatch, portal=False)
    assert outcome == ("ok", []) and calls == []


def test_a_portal_failure_never_stops_the_wait(tmp_path, monkeypatch):
    def broken(args):
        raise ConfigError("portal admin progress failed (exit 255)")

    outcome, calls, lines = _run(tmp_path, monkeypatch, admin=broken)
    assert outcome == ("ok", [])
    assert any("portal" in line.lower() for line in lines)
