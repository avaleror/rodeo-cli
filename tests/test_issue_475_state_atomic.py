"""#475: the lab state file is written whole or not at all, and is 0600 from the start."""
from __future__ import annotations

import os
import stat

import pytest
import yaml

from rodeo import state
from rodeo.paths import rodeo_state_dir


def _path(plan: str):
    return rodeo_state_dir() / f"{plan}.yaml"


def _boom(*args, **kwargs):
    # Writes part of the document to a given stream, then fails, like a full disk.
    stream = args[1] if len(args) > 1 else kwargs.get("stream")
    if stream is not None:
        stream.write("phases:\n  half")
        stream.flush()
    raise OSError("No space left on device")


def test_a_failed_write_leaves_the_old_state_intact(monkeypatch):
    state.mark_phase_done("vms", "lab-a")
    before = _path("lab-a").read_text()
    real_dump, real_safe_dump = yaml.dump, yaml.safe_dump
    monkeypatch.setattr(yaml, "dump", _boom)
    monkeypatch.setattr(yaml, "safe_dump", _boom)
    with pytest.raises(OSError):
        state.mark_phase_done("cluster", "lab-a")
    monkeypatch.setattr(yaml, "dump", real_dump)
    monkeypatch.setattr(yaml, "safe_dump", real_safe_dump)
    assert _path("lab-a").read_text() == before
    assert state.is_phase_done("vms", "lab-a")
    leftovers = [p.name for p in _path("lab-a").parent.iterdir() if p.name != "lab-a.yaml"]
    assert leftovers == []


def test_the_file_is_0600_before_it_takes_the_final_name(monkeypatch):
    seen = []
    real_replace = os.replace

    def spy(src, dst, *a, **kw):
        seen.append(stat.S_IMODE(os.stat(src).st_mode))
        return real_replace(src, dst, *a, **kw)

    monkeypatch.setattr(os, "replace", spy)
    state.mark_phase_done("vms", "lab-b")
    assert seen and all(m == 0o600 for m in seen)
    assert stat.S_IMODE(_path("lab-b").stat().st_mode) == 0o600


def test_an_old_world_readable_state_file_ends_up_0600():
    state.mark_phase_done("vms", "lab-c")
    _path("lab-c").chmod(0o644)
    state.mark_phase_done("cluster", "lab-c")
    assert stat.S_IMODE(_path("lab-c").stat().st_mode) == 0o600
    assert state.is_phase_done("vms", "lab-c") and state.is_phase_done("cluster", "lab-c")
