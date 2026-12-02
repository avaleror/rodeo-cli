"""WP7 (rodeo-ai design section 13): an agent's write grant no longer deletes labs or replaces
rodeo. clean and destroy need --allow-destroy, self-update leaves the MCP surface."""
from __future__ import annotations

from click.testing import CliRunner

from rodeo.commands.mcp_cmd import mcp_cmd
from rodeo.mcp import tools as mcp_tools
from rodeo.mcp.server import RodeoMCPServer

DESTROY = {"rodeo_clean", "rodeo_destroy"}


def _req(method, params=None):
    msg = {"jsonrpc": "2.0", "method": method, "id": 1}
    if params is not None:
        msg["params"] = params
    return msg


def _listed(server):
    return {t["name"] for t in server.handle(_req("tools/list"))["result"]["tools"]}


def test_write_grant_deploys_but_cannot_delete():
    names = _listed(RodeoMCPServer(allow_write=True))
    assert {"rodeo_up", "rodeo_deploy"} <= names
    assert not names & DESTROY
    assert "rodeo_self_update" not in names


def test_destroy_grant_adds_clean_and_destroy_and_implies_write():
    names = _listed(RodeoMCPServer(allow_destroy=True))
    assert DESTROY <= names
    assert {"rodeo_up", "rodeo_deploy"} <= names
    assert "rodeo_self_update" not in names


def test_self_update_is_never_offered():
    assert "rodeo_self_update" not in mcp_tools.tool_map(allow_write=True, allow_destroy=True)
    assert all(t.name != "rodeo_self_update" for t in mcp_tools.WRITE_TOOLS)


def test_calling_destroy_with_only_the_write_grant_is_an_unknown_tool(monkeypatch):
    started = []
    monkeypatch.setattr(mcp_tools, "run_rodeo", lambda *a, **k: started.append(a), raising=False)
    result = RodeoMCPServer(allow_write=True).handle(
        _req("tools/call", {"name": "rodeo_destroy", "arguments": {}}))["result"]
    assert result["isError"] is True and "unknown tool" in result["content"][0]["text"]
    assert started == []


def test_clean_drops_all_and_secrets_keeps_hard_and_yes():
    clean = mcp_tools.tool_map(allow_write=True, allow_destroy=True)["rodeo_clean"]
    props = clean.input_schema()["properties"]
    assert "all" not in props and "secrets" not in props and "hard" in props
    argv = clean.argv({"all": True, "secrets": True, "hard": True})
    assert "--all" not in argv and "--secrets" not in argv
    assert "--hard" in argv and "--yes" in argv


def test_destroy_always_passes_cloud_and_yes():
    destroy = mcp_tools.tool_map(allow_write=True, allow_destroy=True)["rodeo_destroy"]
    assert "cloud" not in destroy.input_schema()["properties"]
    argv = destroy.argv({})
    assert "--cloud" in argv and "--yes" in argv


def test_initialize_text_names_both_grants():
    text = str(RodeoMCPServer(allow_write=True).handle(_req("initialize", {}))["result"])
    assert "--allow-destroy" in text


def test_list_tools_matches_tools_list():
    for flags, server in ((["--allow-write"], RodeoMCPServer(allow_write=True)),
                          (["--allow-destroy"], RodeoMCPServer(allow_destroy=True)),
                          ([], RodeoMCPServer())):
        out = CliRunner().invoke(mcp_cmd, ["--list-tools", *flags]).output
        printed = {w for line in out.splitlines() for w in line.split()[1:2]}
        assert printed == _listed(server), flags


def test_list_tools_includes_plugin_tools_like_tools_list(monkeypatch):
    monkeypatch.setattr(mcp_tools, "_PLUGIN_TOOLS", dict(mcp_tools._PLUGIN_TOOLS))
    mcp_tools.register_mcp_tool(mcp_tools.Tool("acme_report", "A plugin tool.", ("version",)),
                                mutating=False, lab_scoped=False)
    out = CliRunner().invoke(mcp_cmd, ["--list-tools"]).output
    assert "acme_report" in out
    assert "acme_report" in _listed(RodeoMCPServer())


def test_destroy_tells_the_agent_which_plans_it_accepts():
    text = mcp_tools.tool_map(allow_destroy=True)["rodeo_destroy"].description.lower()
    assert "remote" in text and ("aws" in text or "cloud" in text)
