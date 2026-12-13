"""#389: save_yaml writes the same bytes the old write_text(yaml.dump(...)) did."""
from __future__ import annotations

import yaml

from rodeo.fleet.job import load_job, new_job, save_job
from rodeo.fleet.yamlfile import save_yaml


def test_same_bytes_as_yaml_dump(tmp_path):
    data = {"name": "w", "provider": {"count": 2}, "hosts": [{"id": "s1", "labels": {"b": "1", "a": "2"}}]}
    p = tmp_path / "workshop.yaml"
    save_yaml(p, data)
    assert p.read_text() == yaml.dump(data, default_flow_style=False, sort_keys=False)


def test_save_job_round_trips_and_stays_private(tmp_path):
    p = tmp_path / "workshop.job.yaml"
    job = new_job(workshop="w", inventory_path=tmp_path / "workshop.yaml", concurrency=4, host_ids=["s1"])
    save_job(job, p)
    assert p.stat().st_mode & 0o777 == 0o600
    assert load_job(p).hosts.keys() == {"s1"}
    assert [f.name for f in tmp_path.iterdir()] == ["workshop.job.yaml"]


def test_operator_state_round_trips_and_stays_private(tmp_path, monkeypatch):
    from rodeo.fleet import operator

    p = tmp_path / "demo" / "operator.yaml"
    monkeypatch.setattr(operator, "state_path", lambda inv: p)
    inv = type("Inv", (), {"ssh_user": "root"})()
    op = operator.OperatorHost(ssh="1.2.3.4", public_ip="1.2.3.4", provider_id="i-1", ssh_user="root")
    operator.save_state(inv, op)
    assert p.stat().st_mode & 0o777 == 0o600
    assert operator.load_state(inv) == op
    assert [f.name for f in p.parent.iterdir()] == ["operator.yaml"]


def test_a_new_file_follows_the_umask(tmp_path):
    import os

    old = os.umask(0o077)
    try:
        p = tmp_path / "new.yaml"
        save_yaml(p, {"a": 1})
    finally:
        os.umask(old)
    assert p.stat().st_mode & 0o777 == 0o600
