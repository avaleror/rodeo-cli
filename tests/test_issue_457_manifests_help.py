"""#457: the --config-dir help must not send people to manifests/, which nothing reads;
manifests go in a folder named after a node and the apply phase applies them."""
from __future__ import annotations

from click.testing import CliRunner

from rodeo.cli import cli
from tests._util import plain_output


def test_deploy_help_points_to_node_folders_not_manifests():
    out = " ".join(plain_output(CliRunner().invoke(cli, ["deploy", "--help"]).output).split())
    assert "manifests/" not in out or "not read" in out
    assert "node" in out.split("--config-dir", 1)[1][:600]
