"""#450: the downstream phase prunes what the definition no longer has. A cluster rodeo
made (annotation field.cattle.io/description: rodeo downstream cluster) that left the
definition is deleted from Rancher; in a cluster that stays, the machine of a node that
left it is deleted. Clusters rodeo did not make are never touched."""
from __future__ import annotations

import json
import re
import subprocess

from tests.test_rancher_downstream import _drain, _lab_cfg, _phase, _Remote

RODEO = {"field.cattle.io/description": "rodeo downstream cluster"}


def _cluster(name, annotations):
    return {"metadata": {"name": name, "namespace": "fleet-default", "annotations": annotations}}


def _machine(name, cluster, node):
    m = {"metadata": {"name": name, "namespace": "fleet-default",
                      "labels": {"cluster.x-k8s.io/cluster-name": cluster}},
         "spec": {"clusterName": cluster}, "status": {}}
    if node:
        m["status"]["nodeRef"] = {"name": node}
    return m


def _lists(script, resource):
    """A script that reads every <resource> in fleet-default as JSON (not jsonpath)."""
    return resource in script and re.search(r"-o json(?!path)", script) and "delete" not in script


class _Rancher(_Remote):
    """The Rancher VM, with clusters and machines already in fleet-default."""

    def __init__(self, clusters, machines):
        super().__init__(agent_active={"192.168.122.41", "192.168.122.42"})
        self.clusters, self.machines = clusters, machines

    def rancher(self, script, timeout=120):
        if _lists(script, "clusters.provisioning.cattle.io"):
            self.rancher_scripts.append(script)
            return subprocess.CompletedProcess([], 0, stdout=json.dumps({"items": self.clusters}), stderr="")
        if _lists(script, "machines.cluster.x-k8s.io"):
            self.rancher_scripts.append(script)
            return subprocess.CompletedProcess([], 0, stdout=json.dumps({"items": self.machines}), stderr="")
        return super().rancher(script, timeout)


def _deletes(remote):
    return "\n".join(s for s in remote.rancher_scripts if "delete" in s)


def _run(tmp_path, clusters, machines):
    cfg = _lab_cfg("rancher-test", tmp_path)  # keeps k3s-single [k3s] and rke2-single [rke2]
    remote = _Rancher(clusters, machines)
    assert _drain(_phase(cfg, remote).stream_downstream_clusters()) is True
    return _deletes(remote)


def test_a_rodeo_cluster_that_left_the_definition_is_deleted(tmp_path):
    deletes = _run(tmp_path,
                   [_cluster("k3s-single", RODEO), _cluster("rke2-single", RODEO),
                    _cluster("k3s-extra", RODEO)],
                   [_machine("custom-1", "k3s-extra", "extra1")])
    assert "k3s-extra" in deletes
    assert "k3s-single" not in deletes and "rke2-single" not in deletes


def test_a_cluster_rodeo_did_not_make_is_never_deleted(tmp_path):
    deletes = _run(tmp_path,
                   [_cluster("k3s-single", RODEO), _cluster("rke2-single", RODEO),
                    _cluster("by-hand", {"field.cattle.io/description": "mine"}),
                    _cluster("no-notes", {})],
                   [])
    assert "by-hand" not in deletes and "no-notes" not in deletes


def test_the_machine_of_a_node_that_left_a_kept_cluster_is_deleted(tmp_path):
    deletes = _run(tmp_path,
                   [_cluster("k3s-single", RODEO), _cluster("rke2-single", RODEO)],
                   [_machine("custom-keep", "k3s-single", "k3s"),
                    _machine("custom-gone", "k3s-single", "old-node"),
                    _machine("custom-new", "k3s-single", None)])
    assert "custom-gone" in deletes
    assert "custom-keep" not in deletes
    assert "custom-new" not in deletes  # still provisioning, no node yet


def test_nothing_to_prune_deletes_nothing(tmp_path):
    deletes = _run(tmp_path,
                   [_cluster("k3s-single", RODEO), _cluster("rke2-single", RODEO)],
                   [_machine("custom-a", "k3s-single", "k3s"), _machine("custom-b", "rke2-single", "rke2")])
    assert deletes == ""
