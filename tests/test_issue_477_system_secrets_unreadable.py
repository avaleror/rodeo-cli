"""#477: a host-wide secrets path this process may not look at means "no host-wide secrets"."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from rodeo import config


class _Forbidden(type(Path())):
    """A path whose every look-up fails the way a 0700 /etc/rodeo does for a normal user."""

    def _deny(self, *a, **kw):
        raise PermissionError(13, "Permission denied", str(self))

    is_symlink = exists = stat = lstat = read_text = read_bytes = open = is_file = _deny


def test_a_path_that_cannot_be_looked_at_counts_as_absent(monkeypatch):
    monkeypatch.setattr(config, "rodeo_system_secrets_path", lambda: _Forbidden("/etc/rodeo/secrets.yaml"))
    assert config._read_system_secrets() == {}


@pytest.mark.skipif(os.geteuid() == 0, reason="root can look into a 0700 folder")
def test_a_root_only_folder_on_disk_counts_as_absent(monkeypatch, tmp_path):
    folder = tmp_path / "etc-rodeo"
    folder.mkdir()
    (folder / "secrets.yaml").write_text("x: 1\n")
    folder.chmod(0o700 & 0o000)
    try:
        monkeypatch.setattr(config, "rodeo_system_secrets_path", lambda: folder / "secrets.yaml")
        assert config._read_system_secrets() == {}
    finally:
        folder.chmod(0o700)


def test_a_readable_symlink_is_still_refused(monkeypatch, tmp_path):
    real = tmp_path / "real.yaml"
    real.write_text("x: 1\n")
    link = tmp_path / "secrets.yaml"
    link.symlink_to(real)
    monkeypatch.setattr(config, "rodeo_system_secrets_path", lambda: link)
    with pytest.raises(config.ConfigError, match="symlink"):
        config._read_system_secrets()
