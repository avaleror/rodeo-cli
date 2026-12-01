"""Hints from the 2026-11-25 live run reports (#224, #226)."""
from __future__ import annotations

import inspect

from rodeo.commands import fleet_portal_cmd, up_cmd


def test_tmux_hint_on_macos_is_brew(monkeypatch):
    monkeypatch.setattr(up_cmd.sys, "platform", "darwin")
    assert up_cmd._tmux_install_hint() == "brew install tmux"


def test_tmux_hint_on_linux_keeps_the_package_managers(monkeypatch):
    monkeypatch.setattr(up_cmd.sys, "platform", "linux")
    hint = up_cmd._tmux_install_hint()
    assert "zypper" in hint and "apt/dnf" in hint and "brew" not in hint


def test_portal_up_says_a_published_workshop_stays_published():
    src = inspect.getsource(fleet_portal_cmd.portal_up_cmd.callback)
    assert "publish again only if" in src and "stays published" in src
