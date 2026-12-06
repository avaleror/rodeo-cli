"""Phase-1 deep-audit honesty: Builder expose login, MCP annotations, schemas, lazy CLI."""
from __future__ import annotations

import base64
import json
from importlib.resources import files
from pathlib import Path

import pytest
from click.testing import CliRunner

from rodeo.builder.api import Api
from rodeo.cli import cli
from rodeo.mcp import tools as mcp_tools
from rodeo.secretgen import ensure_secrets_file, write_secrets_file


AUTH = "Basic " + base64.b64encode(b"alice:secret12").decode()


@pytest.fixture
def logins(tmp_path, monkeypatch):
    from rodeo.builder import login

    monkeypatch.setattr(login, "BCRYPT_ROUNDS", 4)
    users = tmp_path / "htpasswd"
    login.set_user("alice", "secret12", users)
    monkeypatch.setattr(login, "login_file", lambda: users)
    return users


def test_exposed_builder_save_requires_login(logins, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    api = Api(can_save=True, need_login=True)
    body = json.dumps({
        "name": "x", "files": [{"path": "rodeo-plan.yaml", "content": "type: rancher\n"}],
    }).encode()
    assert api.dispatch("save", "POST", body=body)[0] == 401
    status, _ = api.dispatch("save", "POST", body=body, auth=AUTH)
    # 400/409/200 all mean login passed; missing profile bits are fine for this gate.
    assert status != 401


def test_exposed_builder_import_requires_login(logins):
    api = Api(can_save=True, need_login=True)
    body = b'{"url": "https://github.com/example/labs"}'
    assert api.dispatch("import", "POST", body=body)[0] == 401


def test_mcp_descriptors_carry_annotations():
    read = mcp_tools.tool_map(allow_write=False)["rodeo_status"].descriptor()
    assert read["annotations"]["readOnlyHint"] is True
    write = mcp_tools.tool_map(allow_write=True)["rodeo_deploy"].descriptor()
    assert write["annotations"]["readOnlyHint"] is False
    destroy = mcp_tools.tool_map(allow_write=True, allow_destroy=True)["rodeo_destroy"].descriptor()
    assert destroy["annotations"]["destructiveHint"] is True


def test_lever_schemas_are_valid_json():
    root = files("rodeo").joinpath("data/schema")
    for name in ("stack.schema.json", "plan.schema.json", "inventory.schema.json"):
        data = json.loads(root.joinpath(name).read_text())
        assert data["properties"]["v"]["const"] == "0.1"


def test_cli_registers_commands_lazily():
    """cli.py must not import command modules (or AWS) at import time."""
    import ast
    from pathlib import Path

    import rodeo.cli as cli_mod

    tree = ast.parse(Path(cli_mod.__file__).read_text())
    imported = []
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module and "commands" in node.module:
            imported.append(node.module)
        if isinstance(node, ast.ImportFrom) and node.module and "providers" in (node.module or ""):
            imported.append(node.module)
    assert imported == []
    assert "cloud" in cli_mod._COMMANDS
    assert cli_mod._COMMANDS["cloud"] == ("cloud_cmd", "cloud_cmd")


def test_secrets_file_writes_distinct_gitea(tmp_path):
    path = tmp_path / "secrets.yaml"
    write_secrets_file(path, "Password1234", "tok")  # gitleaks:allow
    text = path.read_text()
    assert "gitea_admin_password:" in text
    assert 'gitea_admin_password: "Password1234"' not in text  # gitleaks:allow


def test_ensure_secrets_appends_missing_gitea(tmp_path):
    path = tmp_path / "secrets.yaml"
    path.write_text(
        'harvester_os_password: "Password1234"\n'
        'rancher_admin_password: "Password1234"\n'
        'harvester_token: "tok"\n'
    )  # gitleaks:allow
    ensure_secrets_file(path)
    assert "gitea_admin_password:" in path.read_text()


def test_agent_setup_writes_generic_deny(tmp_path, monkeypatch):
    from rodeo import agent_kit

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    lab = tmp_path / "lab"
    lab.mkdir()
    path, changed = agent_kit.install(lab)
    assert changed
    assert path.exists()
    deny = json.loads((lab / ".rodeo" / "agent-deny.json").read_text())
    assert deny["kind"] == "rodeo-agent-deny"
    assert "rodeo" in deny["deny_programs"]
