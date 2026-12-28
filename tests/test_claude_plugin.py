"""The Claude Code plugin: its manifest, and the launcher that starts `rodeo mcp`."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from rodeo import __version__

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / ".claude-plugin" / "plugin.json"
LAUNCHER = ROOT / "scripts" / "claude-plugin-mcp.sh"


def _manifest() -> dict:
    return json.loads(MANIFEST.read_text())


def test_manifest_version_is_rodeo_version():
    """release-please bumps both; a drift means the config lost its extra-file."""
    assert _manifest()["version"] == __version__


def test_release_please_bumps_the_manifest():
    config = json.loads((ROOT / "release-please-config.json").read_text())
    paths = [f["path"] for f in config["packages"]["."]["extra-files"]]
    assert ".claude-plugin/plugin.json" in paths


def test_manifest_starts_the_launcher_with_the_access_option():
    manifest = _manifest()
    server = manifest["mcpServers"]["rodeo"]
    assert server["command"] == "${CLAUDE_PLUGIN_ROOT}/scripts/claude-plugin-mcp.sh"
    assert server["env"] == {"RODEO_MCP_ACCESS": "${user_config.mcp_access}"}
    option = manifest["userConfig"]["mcp_access"]
    assert option["options"] == ["read", "write", "destroy"]
    assert option["default"] == "read"


def test_plugin_ships_the_agent_skill():
    skill = (ROOT / "skills" / "rodeo" / "SKILL.md").read_text()
    assert skill.startswith("---\nname: rodeo\n")


def test_launcher_is_executable():
    assert os.access(LAUNCHER, os.X_OK)


@pytest.fixture
def stub_rodeo(tmp_path):
    """A `rodeo` that prints its arguments, first on PATH."""
    stub = tmp_path / "rodeo"
    stub.write_text('#!/bin/sh\necho "$*"\n')
    stub.chmod(0o755)
    return f"{tmp_path}{os.pathsep}/usr/bin{os.pathsep}/bin"


def _launch(path: str, access: str | None) -> subprocess.CompletedProcess:
    env = {"PATH": path}
    if access is not None:
        env["RODEO_MCP_ACCESS"] = access
    return subprocess.run([str(LAUNCHER)], env=env, capture_output=True, text=True, timeout=10)


@pytest.mark.parametrize(
    "access, expected",
    [
        ("read", "mcp"),
        ("write", "mcp --allow-write"),
        ("destroy", "mcp --allow-destroy"),
        (None, "mcp"),
        ("", "mcp"),
        ("${user_config.mcp_access}", "mcp"),  # an option that was never set
    ],
)
def test_launcher_maps_access_to_flags(stub_rodeo, access, expected):
    result = _launch(stub_rodeo, access)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == expected


def test_launcher_refuses_an_unknown_access_level(stub_rodeo):
    result = _launch(stub_rodeo, "admin")
    assert result.returncode == 2
    assert result.stdout == ""
    assert "unknown access level" in result.stderr


def test_launcher_says_when_rodeo_is_missing(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    # /bin/sh is given by path, so an empty PATH still runs the launcher.
    result = subprocess.run(
        ["/bin/sh", str(LAUNCHER)], env={"PATH": str(empty)},
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 127
    assert "not on PATH" in result.stderr
