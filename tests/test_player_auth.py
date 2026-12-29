"""The lab's access secret: root-only, and the same on every re-run until it is rotated."""
from __future__ import annotations

import json
import stat

from rodeo.player import auth


def test_ensure_is_root_only_and_stable(tmp_path):
    f = tmp_path / "auth.json"
    a = auth.ensure(f)
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    assert auth.ensure(f).token == a.token
    assert auth.rotate(f).token != a.token


def test_the_file_is_what_the_player_reads(tmp_path):
    f = tmp_path / "auth.json"
    a = auth.ensure(f)
    data = json.loads(f.read_text())
    assert data == {"secret": a.secret.hex(), "token": a.token}
    assert len(a.secret) == 32


def test_neither_half_ends_up_in_a_log(tmp_path):
    a = auth.ensure(tmp_path / "auth.json")
    assert a.token not in repr(a) and a.secret.hex() not in repr(a)
