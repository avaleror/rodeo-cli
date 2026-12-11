"""fleet up --spares: what the acceptance test does not pin."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
import yaml
from click.testing import CliRunner

from rodeo.commands import fleet_cmd
from rodeo.commands import fleet_up_cmd as up
from rodeo.config import ConfigError
from rodeo.fleet.inventory import load_inventory


def _write(tmp_path, provider_extra, n_hosts=3):
    data = {"name": "demo", "lab": {"dir": "/root/rodeo-lab", "profile": "harvester"},
            "provider": {"type": "aws", "count": n_hosts, "region": "eu-north-1", **provider_extra},
            "hosts": [{"id": f"s{i}", "ssh": f"198.51.100.{i}"} for i in range(1, n_hosts + 1)]}
    path = tmp_path / "workshop.yaml"
    path.write_text(yaml.safe_dump(data))
    return path


@pytest.mark.parametrize("bad", [-1, 3, 4, "x"])
def test_inventory_refuses_bad_spares(tmp_path, bad):
    with pytest.raises(ConfigError, match="provider.spares"):
        load_inventory(_write(tmp_path, {"spares": bad}))


def test_inventory_loads_spares_as_int(tmp_path):
    assert load_inventory(_write(tmp_path, {"spares": "2"})).provider["spares"] == 2


def test_spares_is_refused_on_an_existing_file(tmp_path):
    path = _write(tmp_path, {})
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--spares", "1"])
    assert r.exit_code == 2 and "--spares" in r.output


def _wait(tmp_path, monkeypatch, rounds, spares, minutes=90):
    inv = load_inventory(_write(tmp_path, {"spares": spares} if spares else {}))
    it = iter(rounds)
    current: dict[str, str] = {}

    def _status(inventory, hosts, concurrency=8):
        current.clear()
        current.update(next(it))
        return [SimpleNamespace(id=h.id, ok=True, report={}) for h in hosts]

    monkeypatch.setattr("rodeo.fleet.status.fleet_status", _status)
    monkeypatch.setattr("rodeo.fleet.portal.host_progress",
                        lambda st, rec: {"state": current[st.id], "done": 1, "total": 6, "current": "x"})
    clock = iter(range(0, 10**6, 60))
    return up.wait_for_labs(inv, tmp_path / "workshop.yaml", minutes=minutes, echo=lambda *_: None,
                            sleep=lambda _s: None, clock=lambda: next(clock), spares=spares)


def test_wait_stops_early_once_failures_exceed_spares(tmp_path, monkeypatch):
    out = _wait(tmp_path, monkeypatch, [{"s1": "failed", "s2": "failed", "s3": "running"}], spares=1)
    assert out == ("failed", ["s1", "s2"])


def test_wait_with_spares_times_out_on_a_lab_still_building(tmp_path, monkeypatch):
    rounds = [{"s1": "failed", "s2": "ok", "s3": "running"}] * 10
    assert _wait(tmp_path, monkeypatch, rounds, spares=1, minutes=2) == ("timeout", ["s1", "s3"])


def _no_labs(tmp_path):
    path = tmp_path / "workshop.yaml"
    path.write_text(yaml.safe_dump({"name": "d", "lab": {"dir": "/root/rodeo-lab", "profile": "harvester"},
                                    "provider": {"type": "aws", "count": 2}, "hosts": []}))
    return load_inventory(path), path


def test_wait_with_no_lab_and_no_spares_is_ok_as_today(tmp_path):
    inv, path = _no_labs(tmp_path)
    assert up.wait_for_labs(inv, path, minutes=1, echo=lambda *_: None) == ("ok", [])



def test_wait_with_no_lab_and_spares_follows_the_normal_path(tmp_path):
    inv, path = _no_labs(tmp_path)
    assert up.wait_for_labs(inv, path, minutes=1, echo=lambda *_: None, spares=1) == ("ok", [])


def test_inventory_accepts_200_and_refuses_201(tmp_path):
    assert load_inventory(_write(tmp_path, {}, n_hosts=200)).provider["count"] == 200
    with pytest.raises(ConfigError, match="200"):
        load_inventory(_write(tmp_path, {}, n_hosts=201))


def test_dropping_a_lab_spends_its_spare_so_a_resume_provisions_nothing_new(tmp_path, monkeypatch):
    from tests.test_fleet_up_spares import _file, _scripted_wait

    seen = []
    for name in ("fleet_provision_cmd", "fleet_deploy_cmd", "fleet_open_access_cmd", "fleet_access_cmd",
                 "fleet_lab_images_cmd", "fleet_dns_cmd", "fleet_cert_cmd", "fleet_player_setup_cmd",
                 "fleet_diagnose_cmd"):
        monkeypatch.setattr(fleet_cmd, name, lambda _n=name, **kw: seen.append(_n))

    def _deprovision(**kw):
        path = kw["inventory_path"]
        data = yaml.safe_load(path.read_text())
        data["hosts"] = [h for h in data["hosts"] if h["id"] not in kw["host_ids"]]
        path.write_text(yaml.safe_dump(data))

    monkeypatch.setattr(fleet_cmd, "fleet_deprovision_cmd", _deprovision)
    monkeypatch.setattr("rodeo.providers.aws.AwsHostProvider.default_subnet", lambda self, p, **k: "subnet-d")
    monkeypatch.setattr("rodeo.fleet.placement.nearest_home_region", lambda geo=None: "eu-north-1")
    path = _file(tmp_path, 4, spares=1, monkeypatch=monkeypatch)
    _scripted_wait(monkeypatch, [{"s1": "ok", "s2": "failed", "s3": "ok", "s4": "ok"}])
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--test-mode"])
    assert r.exit_code == 0, r.output
    data = yaml.safe_load(path.read_text())
    assert data["provider"]["count"] == 3
    assert data["provider"]["spares"] == 0
    assert [h["id"] for h in data["hosts"]] == ["s1", "s3", "s4"]
