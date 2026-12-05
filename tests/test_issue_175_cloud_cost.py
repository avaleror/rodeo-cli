"""Issue #175 phase 2: `rodeo cloud cost --mine` adds up what this laptop's labs cost,
from the local ledger and the cached on-demand prices. Always labelled an estimate."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from click.testing import CliRunner

from rodeo import ledger, pricing
from rodeo.cli import cli

NOW = datetime(2026, 12, 2, 13, 0, tzinfo=timezone.utc)


def _launch(iid, at, *, event="kubecon-eu-2027", kind="workshop", workshop="ws", dep="d1",
            itype="i7i.4xlarge", expires="never"):
    return {"event": "launch", "at": at, "provider": "aws", "region": "eu-north-1", "instance": iid,
            "type": itype, "platform": "SUSE Linux", "workshop": workshop, "deployment": dep,
            "owner": "me", "kind": kind, "event_name": event, "expires_at": expires}


def _term(iid, at):
    return {"event": "terminate", "at": at, "instance": iid}


ROWS = [
    _launch("i-1", "2026-12-02T10:00:00+00:00"), _term("i-1", "2026-12-02T12:00:00+00:00"),   # 2 h
    _launch("i-2", "2026-12-02T10:00:00+00:00", expires="2026-12-02T11:00:00+00:00"),         # dead-man: 1 h
    _launch("i-3", "2026-12-02T10:00:00+00:00", event="", kind="demo", workshop="demo-lab", dep="d2"),  # live: 3 h
    _launch("i-old", "2026-10-01T10:00:00+00:00"), _term("i-old", "2026-10-01T20:00:00+00:00"),  # outside 30 d
]


def test_usage_closes_each_instance_at_its_end():
    hours = {u["instance"]: round(u["hours"], 2) for u in ledger.usage(ROWS, now=NOW)}
    assert hours["i-1"] == 2.0
    assert hours["i-2"] == 1.0, "no terminate record: the dead-man switch ended it at expires_at"
    assert hours["i-3"] == 3.0, "still running: counted until now"


def _cost(monkeypatch, tmp_path, *args, price=1.5):
    f = tmp_path / "ledger.jsonl"
    f.write_text("".join(json.dumps(r) + "\n" for r in ROWS))
    monkeypatch.setattr(ledger, "path", lambda: f)
    monkeypatch.setattr(pricing, "aws_hourly", lambda region, itype, platform, **kw: price)
    monkeypatch.setattr(ledger, "_now", lambda: NOW, raising=False)
    return CliRunner().invoke(cli, ["cloud", "cost", "--mine", *args])


def test_cost_by_event(monkeypatch, tmp_path):
    out = _cost(monkeypatch, tmp_path, "--by", "event", "--since", "30d")
    assert out.exit_code == 0, out.output
    assert "kubecon-eu-2027" in out.output and "4.50" in out.output   # (2 h + 1 h) x 1.5
    assert "9.00" in out.output                                        # total: 6 h x 1.5
    assert "i-old" not in out.output and "15.00" not in out.output     # outside the window
    assert "estimate" in out.output.lower()


def test_cost_by_kind_and_lab(monkeypatch, tmp_path):
    by_kind = _cost(monkeypatch, tmp_path, "--by", "kind")
    assert "workshop" in by_kind.output and "demo" in by_kind.output
    by_lab = _cost(monkeypatch, tmp_path, "--by", "lab")
    assert "demo-lab" in by_lab.output and "ws" in by_lab.output


def test_csv(monkeypatch, tmp_path):
    out = _cost(monkeypatch, tmp_path, "--by", "event", "--csv")
    lines = [ln for ln in out.output.splitlines() if ln.strip()]
    assert lines[0].split(",")[:2] == ["event", "instances"]
    assert any(ln.startswith("kubecon-eu-2027,2,") for ln in lines)


def test_a_missing_price_is_shown_not_guessed(monkeypatch, tmp_path):
    out = _cost(monkeypatch, tmp_path, "--by", "event", price=None)
    assert out.exit_code == 0, out.output
    assert "-" in out.output and "no price" in out.output.lower()


def test_an_empty_ledger(monkeypatch, tmp_path):
    f = tmp_path / "none.jsonl"
    monkeypatch.setattr(ledger, "path", lambda: f)
    out = CliRunner().invoke(cli, ["cloud", "cost", "--mine"])
    assert out.exit_code == 0 and "nothing" in out.output.lower()


def test_suse_linux_is_billed_by_the_started_hour():
    """49 minutes of a SLES PAYG instance is charged as a full hour; plain Linux per second."""
    rows = [_launch("i-s", "2026-12-02T10:00:00+00:00"), _term("i-s", "2026-12-02T10:49:00+00:00"),
            {**_launch("i-l", "2026-12-02T10:00:00+00:00"), "platform": "Linux/UNIX"},
            _term("i-l", "2026-12-02T10:49:00+00:00")]
    used = {u["instance"]: u for u in ledger.usage(rows, now=NOW)}
    assert round(used["i-s"]["hours"], 2) == 0.82 and used["i-s"]["billed_hours"] == 1.0
    assert used["i-l"]["billed_hours"] == used["i-l"]["hours"]


def test_cost_charges_suse_linux_whole_hours(monkeypatch, tmp_path):
    f = tmp_path / "ledger.jsonl"
    rows = [_launch("i-s", "2026-12-02T10:00:00+00:00"), _term("i-s", "2026-12-02T10:49:00+00:00")]
    f.write_text("".join(json.dumps(r) + "\n" for r in rows))
    monkeypatch.setattr(ledger, "path", lambda: f)
    monkeypatch.setattr(pricing, "aws_hourly", lambda region, itype, platform, **kw: 1.5)
    monkeypatch.setattr(ledger, "_now", lambda: NOW, raising=False)
    out = CliRunner().invoke(cli, ["cloud", "cost", "--mine", "--csv"])
    assert out.exit_code == 0, out.output
    assert "ws,1,0.8,1.50" in out.output   # ran 0.8 h, charged 1 h x 1.5


def test_suse_linux_window_counts_only_hours_that_start_in_it():
    """Launched 09:30, ended 12:15 (hours start 09:30, 10:30, 11:30): a window from
    10:00 holds two of them; the 09:30 hour belongs to an earlier window."""
    from datetime import timedelta

    rows = [_launch("i-s", "2026-12-02T09:30:00+00:00"), _term("i-s", "2026-12-02T12:15:00+00:00")]
    since = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
    (u,) = ledger.usage(rows, now=NOW, since=since)
    assert u["billed_hours"] == 2.0 and u["hours"] == 2.25
    (whole,) = ledger.usage(rows, now=NOW)
    assert whole["billed_hours"] == 3.0
    (later,) = ledger.usage(rows, now=NOW, since=since + timedelta(minutes=30))
    assert later["billed_hours"] == 2.0   # 10:30 and 11:30 both start at or after 10:30


def test_suse_linux_zero_seconds_is_one_hour():
    """AWS charges the first started hour even for an instance that ran 0 s."""
    rows = [_launch("i-s", "2026-12-02T10:00:00+00:00"), _term("i-s", "2026-12-02T10:00:00+00:00"),
            _launch("i-now", NOW.isoformat())]
    used = {u["instance"]: u for u in ledger.usage(rows, now=NOW)}
    assert used["i-s"]["billed_hours"] == 1.0
    assert used["i-now"]["billed_hours"] == 1.0
