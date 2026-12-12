"""#390: fleet up talks to more than 8 labs at a time on a big workshop."""
from __future__ import annotations

from types import SimpleNamespace

import yaml

from rodeo.commands import fleet_up_cmd as up
from rodeo.fleet.inventory import load_inventory


def test_width_follows_the_lab_count_up_to_32():
    assert up.fanout_width(1) == 1
    assert up.fanout_width(5) == 5
    assert up.fanout_width(32) == 32
    assert up.fanout_width(112) == 32


def _inventory(tmp_path, n):
    data = up.build_inventory(profile="harvester", count=n, name="demo", subnet_id="subnet-1",
                              portal=False, test_mode=True)
    data["hosts"] = [{"id": f"s{i}", "ssh": f"198.51.100.{i}"} for i in range(1, n + 1)]
    path = tmp_path / "workshop.yaml"
    path.write_text(yaml.safe_dump(data))
    return path


def test_the_wait_polls_40_labs_more_than_8_at_a_time(tmp_path, monkeypatch):
    path = _inventory(tmp_path, 40)
    seen = []

    def _status(inventory, hosts, concurrency=8, **_):
        seen.append(concurrency)
        return [SimpleNamespace(id=h.id, ok=True, report={}) for h in hosts]

    monkeypatch.setattr("rodeo.fleet.status.fleet_status", _status)
    monkeypatch.setattr("rodeo.fleet.portal.host_progress",
                        lambda st, rec: {"state": "ok", "done": 1, "total": 1, "current": None})
    assert up.wait_for_labs(load_inventory(path), path, minutes=1, echo=lambda *_: None) == ("ok", [])
    assert seen and seen[0] == 32
