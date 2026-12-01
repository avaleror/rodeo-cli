"""Issue #283: `fleet dns` must not publish names for hosts whose address no live rodeo instance holds."""
from __future__ import annotations

from rodeo.fleet import dns
from rodeo.fleet.inventory import player_id
import yaml

from rodeo.fleet.inventory import ensure_player_ids, load_inventory
from tests.test_fleet_dns import ZONE, FakeRoute53, _workshop


def _ready(tmp_path):
    """An AWS fleet: two hosts in eu-north-1, so publish can ask which addresses are live."""
    p = _workshop(tmp_path)
    raw = yaml.safe_load(p.read_text())
    raw["provider"] = {"type": "aws", "region": "eu-north-1", "count": 2}
    p.write_text(yaml.safe_dump(raw))
    ensure_player_ids(p)
    return p, load_inventory(p)


def test_publish_skips_a_host_the_dead_man_switch_terminated(tmp_path):
    _, inv = _ready(tmp_path)  # lab-1 at 203.0.113.1, lab-2 at 203.0.113.2
    client = FakeRoute53()
    asked = []

    def live(region):
        asked.append(region)
        return {"203.0.113.1"}

    rows = {r.id: r for r in dns.publish(inv, client=client, live_ips=live)}
    assert asked == ["eu-north-1"], "publish must ask the fleet's region which addresses are live"

    gone = rows["lab-2"]
    assert not gone.ok and "gone" in gone.detail
    pid2 = player_id(inv.hosts[1])
    assert not any(pid2 in name for name, _ in client.records)

    assert rows["lab-1"].ok
    pid1 = player_id(inv.hosts[0])
    assert (f"{pid1}.{ZONE}.", "A") in client.records


def test_publish_with_every_host_live_is_unchanged(tmp_path):
    _, inv = _ready(tmp_path)
    client = FakeRoute53()
    rows = dns.publish(inv, client=client, live_ips=lambda region: {"203.0.113.1", "203.0.113.2"})
    assert all(r.ok for r in rows)
    assert len(client.records) == 2 + 2 * 3 * 2
