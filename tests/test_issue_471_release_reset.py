"""#471: after Rancher releases a moving node (its old machine is gone), rodeo always
runs the node reset before registering it, even when Rancher's cleanup already
removed the agent: K3s/RKE2 and the old datastore can still be there (live: K3s
refused to start with "bootstrap data already found and encrypted with different token")."""
from __future__ import annotations

import pytest

from tests.test_issue_452_node_move import _Cleaned, _run


@pytest.mark.parametrize("connection_file", [True, False])
def test_a_released_node_is_reset_before_it_registers(tmp_path, connection_file):
    remote = _Cleaned(after=None, connection_file=connection_file)
    scripts = _run(tmp_path, remote)
    reset = [i for i, s in enumerate(scripts) if "uninstall" in s]
    register = [i for i, s in enumerate(scripts) if "system-agent-install" in s and "uninstall" not in s]
    assert reset, "the node was registered on top of its old K3s/RKE2"
    assert register and reset[0] < register[0]
