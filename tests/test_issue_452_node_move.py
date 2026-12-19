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


class _Cleaned(_Moved):
    """#469: the plan secret answers 'k3s-old', then `after` (None = gone). Rancher's cleanup
    uninstalls the agent once it stops answering 'k3s-old'. connection_file=False: the cleanup
    also removed the agent's connection file, so the node no longer names its secret."""

    def __init__(self, after, connection_file=True):
        super().__init__(owner="k3s-old")
        self.after, self.connection_file = after, connection_file

    def rancher(self, script, timeout=120):
        r = super().rancher(script, timeout)
        if SECRET in script and "insecureNodeCommand" not in script and self.owner == "k3s-old":
            self.owner = self.after
        elif SECRET in script and "insecureNodeCommand" not in script:
            self.agent_active.discard(K3S_IP)
        return r

    def node(self, ip, script, timeout=120):
        reads = [s for i, s in self.node_scripts if i == K3S_IP and "rancher2_connection_info" in s]
        if ip == K3S_IP and "rancher2_connection_info" in script and not self.connection_file and reads:
            self.agent_active.discard(K3S_IP)
            self.node_scripts.append((ip, script))
            return subprocess.CompletedProcess([], 1, stdout="", stderr="")
        return super().node(ip, script, timeout)


def test_a_node_rancher_already_cleaned_is_still_reset_before_it_registers(tmp_path):
    # The secret is gone and the agent with it, but K3s/RKE2 and the old datastore may remain (#471).
    _reset_then_register(_run(tmp_path, _Cleaned(after=None)))


def test_a_cleaned_node_whose_connection_file_is_gone_does_not_wait_out_the_timeout(tmp_path):
    # The cleanup removed the agent's files before the plan secret: every later poll reads unknown.
    remote = _Cleaned(after="k3s-old", connection_file=False)
    phase = _phase(_lab_cfg("rancher-test", tmp_path), remote)
    phase._ssh_script, phase._node_ssh_script = remote.rancher, remote.node
    phase.MACHINE_GONE_TIMEOUT = 1  # released at once: must not run out the clock
    assert _drain(phase.stream_downstream_clusters()) is True, phase.error
    _reset_then_register(_k3s_scripts(remote))


class _Flaky(_Moved):
    """#469: during the wait, one poll fails at the SSH level (rc 255) for both the owner
    read and the is-active check; then the old owner answers again, then the secret is gone."""

    def __init__(self):
        super().__init__(owner="k3s-old")
        self.owners, self.events, self.waiting, self.flaky = ["k3s-old", "k3s-old", None], [], False, False

    def rancher(self, script, timeout=120):
        if SECRET in script and "insecureNodeCommand" not in script:
            self.owner = self.owners.pop(0) if len(self.owners) > 1 else self.owners[0]
            self.events.append(("owner", self.owner))
        return super().rancher(script, timeout)

    def node(self, ip, script, timeout=120):
        if ip == K3S_IP:
            if "rancher2_connection_info" in script:
                reads = sum(1 for i, s in self.node_scripts if i == K3S_IP and "rancher2_connection_info" in s)
                if reads == 1:  # the first poll of the wait: SSH drops
                    self.node_scripts.append((ip, script))
                    self.events.append(("ssh-fail", None))
                    self.flaky = True
                    return subprocess.CompletedProcess([], 255, stdout="", stderr="ssh: connection reset")
            elif "is-active" in script and self.flaky:
                self.flaky = False
                self.node_scripts.append((ip, script))
                self.events.append(("is-active", 255))
                return subprocess.CompletedProcess([], 255, stdout="", stderr="ssh: connection reset")
            elif "uninstall" in script:
                self.events.append(("reset", None))
            elif "system-agent-install" in script:
                self.events.append(("register", None))
        return super().node(ip, script, timeout)


def test_an_ssh_failure_during_the_wait_does_not_end_it(tmp_path):
    remote = _Flaky()
    _reset_then_register(_run(tmp_path, remote))
    ev = remote.events
    assert ("is-active", 255) in ev, ev
    fail = ev.index(("is-active", 255))
    first = min(ev.index(("reset", None)), ev.index(("register", None)))
    # Nothing was reset or registered until the old owner answered again and the secret went.
    assert fail < first
    assert ("owner", "k3s-old") in ev[fail:first]
    assert ev[first - 1] == ("owner", None)


class _Inactive(_Remote):
    """#471: Rancher's cleanup removed node k3s's agent (and its connection file) before
    rodeo first looked. leftover=True: K3s and its datastore are still on the node."""

    def __init__(self, leftover):
        super().__init__()
        self.leftover = leftover

    def node(self, ip, script, timeout=120):
        if ip == K3S_IP and "rancher2_connection_info" in script:
            self.node_scripts.append((ip, script))
            return subprocess.CompletedProcess([], 1, stdout="", stderr="")
        if ip == K3S_IP and "/var/lib/rancher/k3s/server" in script and "uninstall.sh; do" in script:
            self.node_scripts.append((ip, script))
            out = "leftover\n" if self.leftover else ""
            return subprocess.CompletedProcess([], 0, stdout=out, stderr="")
        return super().node(ip, script, timeout)


def test_a_clean_node_without_an_agent_registers_without_a_reset(tmp_path):
    scripts = _run(tmp_path, _Inactive(leftover=False))
    assert not any("|| true; fi" in s for s in scripts), "a clean node was reset"
    assert any("system-agent-install" in s and "--node-name k3s" in s for s in scripts)
