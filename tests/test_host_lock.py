"""#476: one lab per bare-metal host, with owner and co-owners."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from rodeo import host_lock
from rodeo.config import ConfigError

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def record(tmp_path, monkeypatch):
    path = tmp_path / "system" / "host-lab.yaml"
    monkeypatch.setattr(host_lock, "record_path", lambda: path)
    return path


def _busy(lab, owner, co_owners=()):
    with pytest.raises(host_lock.HostBusy) as err:
        with host_lock.acquire(lab, owner, co_owners):
            pass
    assert err.value.exit_code == 75
    return str(err.value)


def test_a_different_lab_is_refused_with_who_has_the_host(record):
    with host_lock.acquire("lab1", "ana@suse.com"):
        pass
    msg = _busy("lab2", "bob@suse.com")
    assert "lab1" in msg and "ana@suse.com" in msg
    assert "destroy" in msg or "clean" in msg


def test_the_same_lab_is_refused_while_its_deploy_runs(record):
    with host_lock.acquire("lab1", "ana@suse.com"):
        msg = _busy("lab1", "ana@suse.com")
        assert str(os.getpid()) in msg


def test_a_crashed_deploy_does_not_count_as_running_but_keeps_the_owner(record):
    code = (
        "import os, pathlib; from rodeo import host_lock; "
        f"host_lock.record_path = lambda: pathlib.Path({str(record)!r}); "
        "cm = host_lock.acquire('lab1', 'ana@suse.com'); cm.__enter__(); os._exit(0)"
    )
    subprocess.run([sys.executable, "-c", code], check=True, cwd=ROOT,
                   env={**os.environ, "PYTHONPATH": str(ROOT)})
    assert record.exists()
    with host_lock.acquire("lab1", "ana@suse.com"):
        pass
    assert "ana@suse.com" in _busy("lab2", "bob@suse.com")


def test_only_the_owner_or_a_co_owner_may_redeploy(record):
    with host_lock.acquire("lab1", "ana@suse.com", ["carl@suse.com"]):
        pass
    assert "ana@suse.com" in _busy("lab1", "bob@suse.com")
    with host_lock.acquire("lab1", "carl@suse.com"):
        pass


def test_release_frees_the_host_only_for_its_owners(record):
    with host_lock.acquire("lab1", "ana@suse.com"):
        pass
    with pytest.raises(host_lock.HostBusy):
        host_lock.release("lab1", "bob@suse.com")
    host_lock.release("lab1", "ana@suse.com")
    assert not record.exists()
    with host_lock.acquire("lab2", "bob@suse.com"):
        pass


def test_the_record_is_written_whole(record):
    with host_lock.acquire("lab1", "ana@suse.com"):
        pass
    assert {p.name for p in record.parent.iterdir()} == {record.name, "host-lab.lock"}


def test_owner_comes_from_env_then_the_user_setting(tmp_path, monkeypatch):
    monkeypatch.delenv("RODEO_OWNER", raising=False)
    with pytest.raises(ConfigError, match="owner"):
        host_lock.owner_identity()
    cfg = Path.home() / ".rodeo" / "config.yaml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text("owner: ana@suse.com\n")
    assert host_lock.owner_identity() == "ana@suse.com"
    monkeypatch.setenv("RODEO_OWNER", "ci@suse.com")
    assert host_lock.owner_identity() == "ci@suse.com"


def test_every_deploy_and_teardown_entry_uses_the_host_record():
    for f in ("commands/deploy.py", "commands/up_cmd.py", "commands/destroy_cmd.py", "commands/clean.py"):
        assert "host_lock" in (ROOT / "rodeo" / f).read_text(), f
    for f in ("commands/plan_cmd.py",):
        assert "host_lock.acquire" not in (ROOT / "rodeo" / f).read_text(), f
