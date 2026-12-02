"""Issue #175 phase 2: a local ledger (~/.rodeo/ledger.jsonl) of every instance rodeo
launches and terminates on AWS, so cost can be counted after a lab is gone."""
from __future__ import annotations

import json

from rodeo import ledger
from tests.test_aws_managed_sg import _provider
from tests.test_aws_managed_sg import managed_ssh  # noqa: F401 (fixture)
from tests.test_aws_multi_region import HOME, _aws, _spec
from tests.test_aws_multi_region import fakes, no_wait  # noqa: F401 (fixtures)


def _rows(kind=None):
    rows = ledger.read()
    return [r for r in rows if kind is None or r["event"] == kind]


def test_launches_are_recorded_with_what_cost_needs(managed_ssh, no_wait, fakes):  # noqa: F811
    cfg = {**_provider(), "tracking": {"kind": "workshop", "event": "kubecon-eu-2027"}}
    hosts = _aws(fakes).provision(_spec(["s1", "s2"]), cfg)
    launches = _rows("launch")
    assert sorted(r["instance"] for r in launches) == sorted(h.provider_id for h in hosts)
    r = launches[0]
    assert r["provider"] == "aws" and r["region"] == HOME
    assert r["type"] == cfg["instance_type"]
    assert r["workshop"] == "ws" and r["deployment"] and r["owner"]
    assert r["kind"] == "workshop" and r["event_name"] == "kubecon-eu-2027"
    assert "at" in r and "platform" in r and "expires_at" in r


def test_a_rerun_that_reuses_hosts_records_no_new_launch(managed_ssh, no_wait, fakes):  # noqa: F811
    p = _aws(fakes)
    p.provision(_spec(["s1"]), _provider())
    p.provision(_spec(["s1"]), _provider())
    assert len(_rows("launch")) == 1


def test_destroy_records_the_terminations(managed_ssh, no_wait, fakes):  # noqa: F811
    p = _aws(fakes)
    p.provision(_spec(["s1", "s2"]), _provider())
    launched = {r["instance"] for r in _rows("launch")}
    p.deprovision(_spec(["s1", "s2"]), _provider())
    assert {r["instance"] for r in _rows("terminate")} == launched


def test_a_failed_terminate_records_nothing(managed_ssh, no_wait, fakes, monkeypatch):  # noqa: F811
    p = _aws(fakes)
    p.provision(_spec(["s1"]), _provider())

    def denied(InstanceIds):
        raise RuntimeError("UnauthorizedOperation")

    monkeypatch.setattr(fakes[HOME], "terminate_instances", denied)
    p.deprovision(_spec(["s1"]), _provider())
    assert _rows("terminate") == []


def test_the_ledger_never_breaks_a_deploy(managed_ssh, no_wait, fakes, monkeypatch, tmp_path):  # noqa: F811
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    monkeypatch.setattr(ledger, "path", lambda: blocker / "ledger.jsonl")
    hosts = _aws(fakes).provision(_spec(["s1"]), _provider())
    assert len(hosts) == 1


def test_read_skips_lines_it_cannot_parse(tmp_path, monkeypatch):
    f = tmp_path / "ledger.jsonl"
    f.write_text(json.dumps({"event": "launch", "instance": "i-1", "at": "2026-12-02T10:00:00+00:00"})
                 + "\nnot json\n\n")
    monkeypatch.setattr(ledger, "path", lambda: f)
    assert [r["instance"] for r in ledger.read()] == ["i-1"]
