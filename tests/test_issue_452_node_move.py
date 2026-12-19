"""#452: a node whose rancher-system-agent belongs to another cluster (it moved, or its
old cluster was pruned) is reset and registers with the cluster the definition gives it.
The node names its plan secret in /var/lib/rancher/agent/rancher2_connection_info.json;
on the Rancher VM that secret in fleet-default carries rke.cattle.io/cluster-name.
When Rancher cannot answer, a node with an active agent is left alone."""
from __future__ import annotations

import subprocess

from tests.test_rancher_downstream import _drain, _lab_cfg, _phase, _Remote

K3S_IP = "192.168.122.41"   # node 'k3s', in cluster 'k3s-single' (rancher-test profile)
SECRET = "custom-705894bd8789-machine-plan"


class _Moved(_Remote):
    """Node k3s has an active agent whose plan secret is labelled `owner`.
    owner=None: the secret no longer exists. rancher_rc != 0: the Rancher query fails."""

    def __init__(self, owner, rancher_rc=0, release=False):
        super().__init__(agent_active={K3S_IP})
        self.owner, self.rancher_rc, self.release = owner, rancher_rc, release

    def rancher(self, script, timeout=120):
        if SECRET in script and "insecureNodeCommand" not in script:
            self.rancher_scripts.append(script)
            out = "" if self.owner is None else self.owner
            if self.release and self.owner:
                self.owner = None  # Rancher removes the old machine after one poll (#469)
            return subprocess.CompletedProcess([], self.rancher_rc, stdout=out, stderr="")
        return super().rancher(script, timeout)

    def node(self, ip, script, timeout=120):
        if "rancher2_connection_info" in script and ip == K3S_IP:
            self.node_scripts.append((ip, script))
            return subprocess.CompletedProcess([], 0, stdout=SECRET + "\n", stderr="")
        return super().node(ip, script, timeout)


def _k3s_scripts(remote):
    return [s for ip, s in remote.node_scripts if ip == K3S_IP]


def _run(tmp_path, remote):
    phase = _phase(_lab_cfg("rancher-test", tmp_path), remote)
    phase._ssh_script, phase._node_ssh_script = remote.rancher, remote.node
    assert _drain(phase.stream_downstream_clusters()) is True
    return _k3s_scripts(remote)


def _reset_then_register(scripts):
    reset = [i for i, s in enumerate(scripts) if "rancher-system-agent-uninstall" in s]
    register = [i for i, s in enumerate(scripts) if "system-agent-install" in s and "uninstall" not in s]
    assert reset, "the node's old agent was never removed"
    assert register, "the node never registered with its new cluster"
    assert reset[0] < register[0]
    assert "--node-name k3s" in scripts[register[0]]


def test_a_node_whose_agent_belongs_to_another_cluster_is_reset_and_registered(tmp_path):
    # Its old owner answers once, then Rancher has removed the machine (#469).
    _reset_then_register(_run(tmp_path, _Moved(owner="k3s-old", release=True)))


def test_a_node_whose_plan_secret_is_gone_is_reset_and_registered(tmp_path):
    # Its old cluster or machine was pruned: the agent is active but orphaned.
    _reset_then_register(_run(tmp_path, _Moved(owner=None)))


def test_a_node_already_in_its_cluster_is_left_alone(tmp_path):
    scripts = _run(tmp_path, _Moved(owner="k3s-single"))
    assert not any("uninstall" in s for s in scripts)
    assert not any("system-agent-install" in s for s in scripts)


def test_a_node_is_never_reset_when_rancher_cannot_answer(tmp_path):
    scripts = _run(tmp_path, _Moved(owner="", rancher_rc=1))
    assert not any("uninstall" in s for s in scripts)
    assert not any("system-agent-install" in s for s in scripts)
