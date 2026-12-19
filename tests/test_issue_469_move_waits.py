"""#469: a node whose agent still belongs to another cluster (its plan secret exists,
Rancher is still removing its machine) is not reset until that secret is gone; the
reset then runs and the node registers. If Rancher never finishes, the phase fails
with a clear error and the node is never wiped (live: wiping it early broke the old
cluster's etcd quorum)."""
from __future__ import annotations

import subprocess

from tests.test_issue_452_node_move import K3S_IP, SECRET, _Moved
from tests.test_rancher_downstream import _drain, _lab_cfg, _phase


class _Leaving(_Moved):
    """The plan secret answers each owner in `owners` in turn (None = gone), then the last."""

    def __init__(self, owners):
        super().__init__(owner=owners[0])
        self.owners, self.events = list(owners), []

    def rancher(self, script, timeout=120):
        if SECRET in script and "insecureNodeCommand" not in script:
            owner = self.owners.pop(0) if len(self.owners) > 1 else self.owners[0]
            self.events.append(("owner", owner))
            out = "" if owner is None else f"{SECRET}|{owner}"
            return subprocess.CompletedProcess([], 0, stdout=out, stderr="")
        return super().rancher(script, timeout)

    def node(self, ip, script, timeout=120):
        if ip == K3S_IP and "uninstall" in script:
            self.events.append(("reset", None))
        return super().node(ip, script, timeout)


def _phase_for(tmp_path, remote, wait=None):
    phase = _phase(_lab_cfg("rancher-test", tmp_path), remote)
    phase._ssh_script, phase._node_ssh_script = remote.rancher, remote.node
    if wait is not None:
        phase.MACHINE_GONE_TIMEOUT = wait
    return phase


def test_the_reset_waits_until_rancher_removed_the_old_machine(tmp_path):
    remote = _Leaving(["k3s-old", "k3s-old", None])
    assert _drain(_phase_for(tmp_path, remote).stream_downstream_clusters()) is True
    ev = remote.events
    assert ("reset", None) in ev
    i = ev.index(("reset", None))
    assert ev[i - 1] == ("owner", None)
    assert ("owner", "k3s-old") in ev[:i]
    assert any("system-agent-install" in s and "uninstall" not in s
               for ip, s in remote.node_scripts if ip == K3S_IP)


def test_a_node_rancher_never_releases_is_never_wiped(tmp_path):
    remote = _Leaving(["k3s-old"])
    phase = _phase_for(tmp_path, remote, wait=0)
    assert _drain(phase.stream_downstream_clusters()) is False
    assert ("reset", None) not in remote.events
    assert not any("system-agent-install" in s and "uninstall" not in s
                   for ip, s in remote.node_scripts if ip == K3S_IP)
    assert "k3s-old" in phase.error
