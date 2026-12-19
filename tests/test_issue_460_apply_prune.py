"""#460: the apply phase deletes the objects it applied whose file, or whose entry in a
file, is gone. Only what rodeo applied; never a Namespace or CRD; a failed delete is a
warning. Deletes go over SSH as `kubectl delete ... -f -` with the objects on stdin."""
from __future__ import annotations

import subprocess

import yaml

from rodeo.engine.runner import DeployRunner

GITREPO = """apiVersion: fleet.cattle.io/v1alpha1
kind: GitRepo
metadata:
  name: gitops-test
  namespace: fleet-default
spec:
  repo: https://example.invalid/repo
"""
NS = "apiVersion: v1\nkind: Namespace\nmetadata:\n  name: iac-test\n"
CM = "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: extra\n  namespace: iac-test\n"


def _ids(text):
    out = set()
    for d in yaml.safe_load_all(text):
        if d:
            m = d.get("metadata") or {}
            out.add((d["apiVersion"], d["kind"], m.get("namespace") or "", m["name"]))
    return out


class _Cluster:
    """The node: objects on it, fed by `kubectl apply -f -` / `kubectl delete ... -f -`."""

    def __init__(self, preexisting=(), delete_rc=0):
        self.objects = set(preexisting)
        self.delete_rc = delete_rc

    def run(self, argv, **kw):
        remote, stdin = argv[-1], kw.get("input") or ""
        if "kubectl delete" in remote:
            if self.delete_rc == 0:
                self.objects -= _ids(stdin)
            return subprocess.CompletedProcess(argv, self.delete_rc, stdout="", stderr="boom" if self.delete_rc else "")
        if "kubectl apply" in remote:
            self.objects |= _ids(stdin)
            return subprocess.CompletedProcess(argv, 0, stdout="configured", stderr="")
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")


def _lab(tmp_path):
    lab = tmp_path / "lab"
    lab.mkdir(exist_ok=True)
    return lab


def _cfg(tmp_path):
    return {"type": "rancher", "name": "iac-test", "config_dir": str(_lab(tmp_path)),
            "vms": {"rancher": {"ip": "192.168.122.9", "user": "root"}},
            "ssh": {"identity_file": "/root/.ssh/id_ed25519"}}


def _apply(tmp_path, monkeypatch, cluster):
    monkeypatch.setattr(subprocess, "run", cluster.run)
    runner = DeployRunner(_cfg(tmp_path), _lab(tmp_path))
    lines = [getattr(e, "line", "") for e in runner.stream_apply()]
    return runner, "\n".join(lines)


def _write(tmp_path, name, text):
    d = _lab(tmp_path) / "rancher"
    d.mkdir(exist_ok=True)
    (d / name).write_text(text)


GR = ("fleet.cattle.io/v1alpha1", "GitRepo", "fleet-default", "gitops-test")


def test_a_removed_file_removes_its_objects(tmp_path, monkeypatch):
    cluster = _Cluster()
    _write(tmp_path, "gitrepo.yaml", GITREPO)
    _write(tmp_path, "namespace.yaml", NS)
    _apply(tmp_path, monkeypatch, cluster)
    assert GR in cluster.objects

    (_lab(tmp_path) / "rancher" / "gitrepo.yaml").unlink()
    runner, _ = _apply(tmp_path, monkeypatch, cluster)
    assert GR not in cluster.objects
    assert ("v1", "Namespace", "", "iac-test") in cluster.objects
    assert runner._last_rc == 0


def test_an_entry_removed_from_a_file_is_removed(tmp_path, monkeypatch):
    cluster = _Cluster()
    _write(tmp_path, "all.yaml", NS + "---\n" + CM + "---\n" + GITREPO)
    _apply(tmp_path, monkeypatch, cluster)
    _write(tmp_path, "all.yaml", NS + "---\n" + GITREPO)
    _apply(tmp_path, monkeypatch, cluster)
    assert ("v1", "ConfigMap", "iac-test", "extra") not in cluster.objects
    assert GR in cluster.objects


def test_objects_rodeo_did_not_apply_are_never_deleted(tmp_path, monkeypatch):
    theirs = ("v1", "ConfigMap", "iac-test", "by-hand")
    cluster = _Cluster(preexisting={theirs})
    _write(tmp_path, "gitrepo.yaml", GITREPO)
    _apply(tmp_path, monkeypatch, cluster)
    (_lab(tmp_path) / "rancher" / "gitrepo.yaml").unlink()
    _apply(tmp_path, monkeypatch, cluster)
    assert theirs in cluster.objects


def test_a_namespace_rodeo_applied_is_left_in_place(tmp_path, monkeypatch):
    cluster = _Cluster()
    _write(tmp_path, "namespace.yaml", NS)
    _write(tmp_path, "keep.yaml", CM)
    _apply(tmp_path, monkeypatch, cluster)
    (_lab(tmp_path) / "rancher" / "namespace.yaml").unlink()
    _, out = _apply(tmp_path, monkeypatch, cluster)
    assert ("v1", "Namespace", "", "iac-test") in cluster.objects
    assert "iac-test" in out


def test_a_failed_delete_is_a_warning_and_is_tried_again(tmp_path, monkeypatch):
    cluster = _Cluster()
    _write(tmp_path, "gitrepo.yaml", GITREPO)
    _write(tmp_path, "namespace.yaml", NS)
    _apply(tmp_path, monkeypatch, cluster)
    (_lab(tmp_path) / "rancher" / "gitrepo.yaml").unlink()
    cluster.delete_rc = 1
    runner, _ = _apply(tmp_path, monkeypatch, cluster)
    assert runner._last_rc == 0
    assert GR in cluster.objects
    cluster.delete_rc = 0
    _apply(tmp_path, monkeypatch, cluster)
    assert GR not in cluster.objects


def test_the_record_holds_no_manifest_content(tmp_path, monkeypatch):
    secret = "apiVersion: v1\nkind: Secret\nmetadata:\n  name: s\n  namespace: iac-test\nstringData:\n  pw: hunter2-XYZ\n"
    _write(tmp_path, "secret.yaml", secret)
    _apply(tmp_path, monkeypatch, _Cluster())
    state_dir = tmp_path / ".rodeo"
    blob = "".join(p.read_text(errors="ignore") for p in state_dir.rglob("*") if p.is_file())
    assert "hunter2-XYZ" not in blob
