"""harvester-stall-evidence: when the join-stall detector fails a lab, the evidence for the
root cause is kept: a file in ~/.rodeo/logs with the full rancherd and rancher-system-agent
journals of every Harvester node, the CAPI machines and the Rancher log. fleet diagnose
brings that file back whole, and fleet up --spares collects it before it terminates a lab."""
from __future__ import annotations

import os
import subprocess

from click.testing import CliRunner

from rodeo.commands import fleet_cmd
from rodeo.engine import cluster as cluster_mod
from rodeo.fleet.diagnose import collect_script, extract_collect_b64
from rodeo.fleet.inventory import load_inventory

from .conftest import drain
from .test_fleet_diagnose import _workshop
from .test_fleet_up_spares import _file, _names, _scripted_wait, calls  # noqa: F401
from .test_harvester_join_stall import _phase, _text

STALL = (lambda m: 1, lambda m: [] if m < 3 else [None, None])


def _fake_run(seen, broken_ip=None):
    def run(args, **kw):
        seen.append(list(args))
        flat = " ".join(map(str, args))
        if broken_ip and broken_ip in flat:
            raise subprocess.TimeoutExpired(args, kw.get("timeout") or 1)
        return subprocess.CompletedProcess(args, 0, stdout=f"OUT[{flat}]\n", stderr="")
    return run


def _stall_files(tmp_path):
    return sorted(tmp_path.glob("harvester-stall-*.log"))


def test_a_stall_saves_the_evidence_before_failing(monkeypatch, tmp_path):
    monkeypatch.setattr(cluster_mod, "rodeo_logs_dir", lambda: tmp_path)
    seen = []
    monkeypatch.setattr(cluster_mod.subprocess, "run", _fake_run(seen))
    p, _ = _phase(monkeypatch, *STALL)
    events, ok = drain(p._wait_nodes_ready())
    assert ok is False
    assert "rodeo clean" in (p.error or "")
    files = _stall_files(tmp_path)
    assert len(files) == 1
    text = files[0].read_text()
    for ip in ("10.0.0.11", "10.0.0.12", "10.0.0.13"):
        # the full journal of both units on every Harvester node, over ssh
        assert any(ip in " ".join(a) and "journalctl" in " ".join(a) and "rancherd" in " ".join(a)
                   and "rancher-system-agent" in " ".join(a) for a in seen), ip
    for want in ("harvester1", "harvester2", "harvester3", "journalctl", "machines.cluster.x-k8s.io",
                 "fleet-local", "deploy/rancher"):
        assert want in text, want
    assert str(files[0]) in _text(events)


def test_one_node_that_does_not_answer_does_not_lose_the_rest(monkeypatch, tmp_path):
    monkeypatch.setattr(cluster_mod, "rodeo_logs_dir", lambda: tmp_path)
    monkeypatch.setattr(cluster_mod.subprocess, "run", _fake_run([], broken_ip="10.0.0.12"))
    p, _ = _phase(monkeypatch, *STALL)
    _, ok = drain(p._wait_nodes_ready())
    assert ok is False
    text = _stall_files(tmp_path)[0].read_text()
    assert "10.0.0.11" in text and "10.0.0.13" in text
    assert "rodeo clean" in (p.error or "")


def test_no_evidence_file_without_a_stall_or_on_instruqt(monkeypatch, tmp_path):
    monkeypatch.setattr(cluster_mod, "rodeo_logs_dir", lambda: tmp_path)
    seen = []
    monkeypatch.setattr(cluster_mod.subprocess, "run", _fake_run(seen))
    p, _ = _phase(monkeypatch, lambda m: 3 if m > 20 else 1, lambda m: ["harvester1", None, None])
    _, ok = drain(p._wait_nodes_ready())
    assert ok is True
    p, _ = _phase(monkeypatch, lambda m: 3 if m > 80 else 1, STALL[1], target="instruqt")
    drain(p._wait_nodes_ready())
    assert _stall_files(tmp_path) == []
    assert seen == []


def test_fleet_diagnose_brings_the_evidence_back_whole(tmp_path):
    home = tmp_path / "home"
    logs = home / ".rodeo" / "logs"
    logs.mkdir(parents=True)
    body = "".join(f"line {i}\n" for i in range(30000))
    (logs / "harvester-stall-20261211T133400Z.log").write_text(body)
    script = collect_script(load_inventory(_workshop(tmp_path)), lines=200)
    env = {**os.environ, "HOME": str(home), "PATH": "/usr/bin:/bin"}
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env, timeout=60)
    assert out.returncode == 0, out.stderr
    dest = tmp_path / "out"
    extract_collect_b64(out.stdout, dest)
    got = list(dest.rglob("harvester-stall-20261211T133400Z.log"))
    assert len(got) == 1
    assert got[0].read_text() == body


def test_fleet_up_collects_the_evidence_before_it_drops_a_lab(tmp_path, calls, monkeypatch):  # noqa: F811
    path = _file(tmp_path, 4, spares=1, monkeypatch=monkeypatch)
    calls.clear()
    monkeypatch.setattr(fleet_cmd, "fleet_diagnose_cmd", lambda **kw: calls.append(("fleet_diagnose_cmd", kw)))
    _scripted_wait(monkeypatch, [{"s1": "ok", "s2": "failed", "s3": "ok", "s4": "ok"}])
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--test-mode"])
    assert r.exit_code == 0, r.output
    names = _names(calls)
    assert names.index("fleet_diagnose_cmd") < names.index("fleet_deprovision_cmd")
    kw = dict(calls)["fleet_diagnose_cmd"]
    assert tuple(kw["host_ids"]) == ("s2",)


def test_a_failed_collection_does_not_stop_the_drop(tmp_path, calls, monkeypatch):  # noqa: F811
    path = _file(tmp_path, 4, spares=1, monkeypatch=monkeypatch)
    calls.clear()

    def _broken(**kw):
        calls.append(("fleet_diagnose_cmd", kw))
        raise SystemExit(1)

    monkeypatch.setattr(fleet_cmd, "fleet_diagnose_cmd", _broken)
    _scripted_wait(monkeypatch, [{"s1": "ok", "s2": "failed", "s3": "ok", "s4": "ok"}])
    r = CliRunner().invoke(fleet_cmd.fleet_cmd, ["up", "-f", str(path), "--test-mode"])
    assert r.exit_code == 0, r.output
    assert "fleet_deprovision_cmd" in _names(calls)
