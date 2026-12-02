"""WP8 (rodeo-ai design section 13): MCP rodeo_up detaches every target this machine only
drives (aws and gcp from outside their cloud, remote always), and blocks for local targets."""
from __future__ import annotations

import pytest

from rodeo.mcp import tools as mcp_tools
from rodeo.mcp.server import RodeoMCPServer


@pytest.fixture
def up():
    return mcp_tools.tool_map(allow_write=True)["rodeo_up"]


@pytest.fixture
def laptop(monkeypatch):
    """Not on EC2 or GCE: aws and gcp are driven from here."""
    import rodeo.providers.remote_up as ru
    monkeypatch.setattr(ru, "on_ec2", lambda: False, raising=False)
    monkeypatch.setattr(ru, "on_gce", lambda: False, raising=False)
    monkeypatch.setattr(ru, "on_cloud_host", lambda t: False, raising=False)


def _plan(tmp_path, target):
    (tmp_path / "rodeo-plan.yaml").write_text(f"name: lab\ndeployment_target: {target}\n")
    return tmp_path


@pytest.mark.parametrize("target,detach", [
    ("aws", True), ("gcp", True), ("remote", True), ("baremetal", False), ("instruqt", False),
])
def test_target_argument_decides(up, laptop, tmp_path, target, detach):
    assert ("--detach" in up.argv({"target": target}, cwd=tmp_path)) is detach


@pytest.mark.parametrize("target,detach", [("aws", True), ("remote", True), ("baremetal", False)])
def test_plan_deployment_target_decides_when_no_argument(up, laptop, tmp_path, target, detach):
    assert ("--detach" in up.argv({}, cwd=_plan(tmp_path, target))) is detach


def test_remote_on_an_empty_directory_still_detaches(up, laptop, tmp_path):
    # Seeding happens inside rodeo up, so the argument is the only signal.
    assert "--detach" in up.argv({"target": "remote", "dir": str(tmp_path / "new-lab")}, cwd=tmp_path)


def test_no_target_and_no_plan_blocks(up, laptop, tmp_path):
    assert "--detach" not in up.argv({}, cwd=tmp_path)


def test_on_the_cloud_host_itself_aws_deploys_locally(up, monkeypatch, tmp_path):
    import rodeo.providers.remote_up as ru
    monkeypatch.setattr(ru, "on_ec2", lambda: True, raising=False)
    monkeypatch.setattr(ru, "on_cloud_host", lambda t: t == "aws", raising=False)
    assert "--detach" not in up.argv({"target": "aws"}, cwd=tmp_path)
    # remote never runs on the KVM host through MCP: this machine is its control plane.
    assert "--detach" in up.argv({"target": "remote"}, cwd=tmp_path)


def test_target_schema_names_remote_and_keeps_plugin_targets_open(up, monkeypatch):
    from rodeo import host_context
    monkeypatch.setattr(host_context, "_TARGETS", dict(host_context._TARGETS))
    host_context.register_host_context("acme-cloud", lambda cfg, facts: [])
    up = mcp_tools.tool_map(allow_write=True)["rodeo_up"]
    schema = up.input_schema()["properties"]["target"]
    assert "remote" in schema.get("description", "") or "remote" in schema.get("enum", [])
    # A closed enum would hide targets that plugins register (register_host_context).
    enum = schema.get("enum")
    assert enum is None or set(host_context.known_targets()) <= set(enum)
    assert "remote" in up.description and "baremetal" in up.description


def test_status_cloud_text_is_not_ec2_only():
    status = mcp_tools.tool_map()["rodeo_status"]
    assert "remote" in status.description.lower()


def test_initialize_steers_long_deploys_to_detaching_targets():
    text = str(RodeoMCPServer(allow_write=True).handle(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})["result"])
    assert "remote" in text
