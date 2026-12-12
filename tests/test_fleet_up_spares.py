"""fleet-up-spares: `fleet up --spares N` provisions N extra labs; when at most N labs
fail, fleet up terminates the failed ones and goes on with the rest instead of stopping."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
import yaml
from click.testing import CliRunner

from rodeo.commands import fleet_cmd, fleet_portal_cmd
from rodeo.commands import fleet_up_cmd as up
from rodeo.fleet.inventory import load_inventory


@pytest.fixture()
def calls(monkeypatch):
    seen: list[tuple[str, dict]] = []
    for module, names in ((fleet_cmd, ("fleet_provision_cmd", "fleet_deploy_cmd", "fleet_open_access_cmd",
                                       "fleet_access_cmd", "fleet_lab_images_cmd", "fleet_dns_cmd",
                                       "fleet_cert_cmd", "fleet_player_setup_cmd", "fleet_deprovision_cmd",
                                       "fleet_diagnose_cmd")),
                          (fleet_portal_cmd, ("portal_up_cmd", "portal_publish_cmd", "portal_info_cmd"))):
        for name in names:
            monkeypatch.setattr(module, name, lambda _n=name, **kw: seen.append((_n, kw)))

    def _deprovision(**kw):
        # like the real command: the terminated hosts leave workshop.yaml
        seen.append(("fleet_deprovision_cmd", kw))
        path = kw["inventory_path"]
        data = yaml.safe_load(path.read_text())
        data["hosts"] = [h for h in data["hosts"] if h["id"] not in kw["host_ids"]]
        path.write_text(yaml.safe_dump(data))

    monkeypatch.setattr(fleet_cmd, "fleet_deprovision_cmd", _deprovision)
    monkeypatch.setattr("rodeo.fleet.dns.route53_client", lambda: object())
    monkeypatch.setattr("rodeo.fleet.dns.find_zone", lambda client, domain: "Z123")
    monkeypatch.setattr("rodeo.providers.aws.AwsHostProvider.default_subnet", lambda self, p, **k: "subnet-d")
    monkeypatch.setattr("rodeo.fleet.placement.nearest_home_region", lambda geo=None: "eu-north-1")
    return seen


def _names(calls):
    return [n for n, _ in calls]


def _file(tmp_path, n_hosts, spares, monkeypatch):
    data = up.build_inventory(profile="harvester", count=n_hosts, name="demo", subnet_id="subnet-1",
                              portal=False, test_mode=True)
    data["hosts"] = [{"id": f"s{i}", "ssh": f"198.51.100.{i}"} for i in range(1, n_hosts + 1)]
    path = tmp_path / "workshop.yaml"
    path.write_text(yaml.safe_dump(data))
    if spares is not None:
        # written the way `fleet up --spares` writes it, so the file is the contract
        new = tmp_path / "new" / "workshop.yaml"
        real_wait = up.wait_for_labs
        monkeypatch.setattr(up, "wait_for_labs", lambda *a, **k: ("ok", []))
        r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(new), "--profile", "harvester",
                                                     "--count", str(n_hosts - spares), "--spares", str(spares),
                                                     "--name", "demo", "--no-portal", "--test-mode"])
        assert r.exit_code == 0, r.output
        monkeypatch.setattr(up, "wait_for_labs", real_wait)
        written = yaml.safe_load(new.read_text())
        written["hosts"] = data["hosts"]
        path.write_text(yaml.safe_dump(written))
    return path


def test_spares_add_hosts_and_are_kept_in_the_file(tmp_path, calls, monkeypatch):
    monkeypatch.setattr(up, "wait_for_labs", lambda *a, **k: ("ok", []))
    path = tmp_path / "w" / "workshop.yaml"
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--profile", "harvester", "--count", "3",
                                                 "--spares", "1", "--name", "w", "--no-portal", "--test-mode"])
    assert r.exit_code == 0, r.output
    inv = load_inventory(path)
    assert inv.provider["count"] == 4
    assert "spares" in path.read_text()


def _scripted_wait(monkeypatch, script):
    """script: list of rounds, each {host id: state}."""
    rounds = iter(script)
    current = {}

    def _status(inventory, hosts, concurrency=8):
        current.clear()
        current.update(next(rounds))
        return [SimpleNamespace(id=h.id, ok=True, report={}) for h in hosts]

    def _progress(status, rec):
        state = current[status.id]
        return {"state": state, "done": 6 if state == "ok" else 1, "total": 6,
                "current": None if state == "ok" else "cluster"}

    monkeypatch.setattr("rodeo.fleet.status.fleet_status", _status)
    monkeypatch.setattr("rodeo.fleet.portal.host_progress", _progress)
    monkeypatch.setattr(up, "POLL_SECONDS", 0)


def test_one_failure_within_spares_waits_for_the_rest_then_drops_it(tmp_path, calls, monkeypatch):
    path = _file(tmp_path, 4, spares=1, monkeypatch=monkeypatch)
    calls.clear()
    _scripted_wait(monkeypatch, [
        {"s1": "ok", "s2": "failed", "s3": "running", "s4": "running"},
        {"s1": "ok", "s2": "failed", "s3": "ok", "s4": "running"},
        {"s1": "ok", "s2": "failed", "s3": "ok", "s4": "ok"},
    ])
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--test-mode"])
    assert r.exit_code == 0, r.output
    names = _names(calls)
    assert "fleet_deprovision_cmd" in names
    dep = dict(calls)["fleet_deprovision_cmd"]
    assert tuple(dep["host_ids"]) == ("s2",) and dep["yes"] is True
    assert names.index("fleet_deprovision_cmd") < names.index("fleet_player_setup_cmd")
    assert "s2" in r.output


def test_more_failures_than_spares_stops_as_today(tmp_path, calls, monkeypatch):
    path = _file(tmp_path, 4, spares=1, monkeypatch=monkeypatch)
    calls.clear()
    _scripted_wait(monkeypatch, [
        {"s1": "ok", "s2": "failed", "s3": "failed", "s4": "running"},
        {"s1": "ok", "s2": "failed", "s3": "failed", "s4": "ok"},
    ])
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--test-mode"])
    assert r.exit_code == 1
    assert "--failed-only" in r.output
    assert "fleet_deprovision_cmd" not in _names(calls)
    assert "fleet_player_setup_cmd" not in _names(calls)


def test_without_spares_the_first_failure_stops_as_today(tmp_path, calls, monkeypatch):
    path = _file(tmp_path, 3, spares=None, monkeypatch=monkeypatch)
    calls.clear()
    _scripted_wait(monkeypatch, [
        {"s1": "ok", "s2": "failed", "s3": "running"},
        {"s1": "ok", "s2": "failed", "s3": "ok"},
    ])
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--test-mode"])
    assert r.exit_code == 1 and "s2: failed" in r.output
    assert "fleet_deprovision_cmd" not in _names(calls)


def test_a_failed_lab_that_stays_in_the_file_is_never_published(tmp_path, calls, monkeypatch):
    path = _file(tmp_path, 4, spares=1, monkeypatch=monkeypatch)
    calls.clear()
    _scripted_wait(monkeypatch, [{"s1": "ok", "s2": "failed", "s3": "ok", "s4": "ok"}])
    # a terminate that failed: deprovision returns but s2 stays in workshop.yaml
    monkeypatch.setattr(fleet_cmd, "fleet_deprovision_cmd",
                        lambda **kw: calls.append(("fleet_deprovision_cmd", kw)))
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--test-mode"])
    assert r.exit_code == 1
    assert "s2" in r.output
    assert "fleet_player_setup_cmd" not in _names(calls)
    assert "portal_publish_cmd" not in _names(calls)


def test_a_100_lab_workshop_loads(tmp_path, calls, monkeypatch):
    monkeypatch.setattr(up, "wait_for_labs", lambda *a, **k: ("ok", []))
    path = tmp_path / "big" / "workshop.yaml"
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--profile", "harvester", "--count", "100",
                                                 "--spares", "12", "--name", "big", "--no-portal", "--test-mode"])
    assert r.exit_code == 0, r.output
    assert load_inventory(path).provider["count"] == 112


def test_count_plus_spares_over_the_limit_is_refused_before_any_file(tmp_path, calls, monkeypatch):
    path = tmp_path / "huge" / "workshop.yaml"
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--profile", "harvester", "--count", "195",
                                                 "--spares", "10", "--name", "huge", "--no-portal", "--test-mode"])
    assert r.exit_code != 0
    assert "200" in r.output
    assert not path.exists()
    assert _names(calls) == []


def test_on_timeout_a_failed_lab_within_spares_is_dropped_and_only_the_slow_one_reported(
        tmp_path, calls, monkeypatch):
    path = _file(tmp_path, 4, spares=1, monkeypatch=monkeypatch)
    calls.clear()
    _scripted_wait(monkeypatch, [
        {"s1": "ok", "s2": "failed", "s3": "ok", "s4": "running"},
        {"s1": "ok", "s2": "failed", "s3": "ok", "s4": "running"},
    ])
    ticks = iter([0, 0, 10**6])  # deadline, first poll in time, second poll past it
    real_wait = up.wait_for_labs
    monkeypatch.setattr(up, "wait_for_labs", lambda *a, **k: real_wait(*a, clock=lambda: next(ticks), **k))
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--test-mode"])
    assert r.exit_code == 1
    dep = dict(calls)["fleet_deprovision_cmd"]
    assert tuple(dep["host_ids"]) == ("s2",)
    assert "s4: not ready" in r.output
    assert "s2: not ready" not in r.output and "s2, s4" not in r.output
    assert load_inventory(path).provider["count"] == 3
    assert "fleet_player_setup_cmd" not in _names(calls)
