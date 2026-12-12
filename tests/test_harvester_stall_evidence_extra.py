"""Extra pins for harvester-stall-evidence: file format, the 50 MB cap, and a
broken logs dir that must not break the phase."""
from __future__ import annotations

import os
import subprocess

from rodeo.engine import cluster as cluster_mod
from rodeo.fleet.diagnose import collect_script, extract_collect_b64
from rodeo.fleet.inventory import load_inventory

from .conftest import drain
from .test_fleet_diagnose import _workshop
from .test_harvester_join_stall import _phase, _text

STALL = (lambda m: 1, lambda m: [] if m < 3 else [None, None])


def _ok_run(args, **kw):
    return subprocess.CompletedProcess(args, 0, stdout="hello\n", stderr="")


def test_each_command_has_its_own_headed_section(monkeypatch, tmp_path):
    monkeypatch.setattr(cluster_mod, "rodeo_logs_dir", lambda: tmp_path)
    monkeypatch.setattr(cluster_mod.subprocess, "run", _ok_run)
    p, _ = _phase(monkeypatch, *STALL)
    drain(p._wait_nodes_ready())
    text = next(tmp_path.glob("harvester-stall-*.log")).read_text()
    heads = [line for line in text.splitlines() if line.startswith("===== ")]
    assert len(heads) == 6  # 3 nodes + 3 kubectl
    assert "short-iso" in heads[0] and " -n " not in heads[0].split("journalctl")[1]
    assert "clusters.provisioning.cattle.io" in text and "--tail=5000" in text


def test_a_broken_logs_dir_only_warns(monkeypatch, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setattr(cluster_mod, "rodeo_logs_dir", lambda: blocker / "logs")
    monkeypatch.setattr(cluster_mod.subprocess, "run", _ok_run)
    p, _ = _phase(monkeypatch, *STALL)
    events, ok = drain(p._wait_nodes_ready())
    assert ok is False and "rodeo clean" in (p.error or "")
    assert "could not save the stall evidence" in _text(events)


def test_diagnose_caps_the_evidence_at_50_mb_and_does_not_tail_it(tmp_path):
    home = tmp_path / "home"
    logs = home / ".rodeo" / "logs"
    logs.mkdir(parents=True)
    with open(logs / "harvester-stall-x.log", "wb") as f:
        f.truncate(50 * 1024 * 1024 + 10)
    (logs / "other.log").write_text("".join(f"{i}\n" for i in range(1000)))
    script = collect_script(load_inventory(_workshop(tmp_path)), lines=50)
    env = {**os.environ, "HOME": str(home), "PATH": "/usr/bin:/bin"}
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env, timeout=120)
    assert out.returncode == 0, out.stderr
    dest = tmp_path / "out"
    extract_collect_b64(out.stdout, dest)
    assert (dest / "logs" / "harvester-stall-x.log").stat().st_size == 50 * 1024 * 1024
    assert len((dest / "logs" / "other.log").read_text().splitlines()) == 50
