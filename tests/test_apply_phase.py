"""stream_apply must run kubectl under sudo with the node kubeconfig.

Harvester nodes SSH in as the non-root `rancher` user, but the RKE2 kubeconfig
is root-only. A plain `kubectl apply` fails with "permission denied". This locks
in that the apply phase wraps kubectl in sudo, selects the RKE2/K3s kubeconfig,
and streams the manifest over stdin — the fix validated live on a real lab.
"""
from __future__ import annotations

import subprocess

import yaml

from rodeo.engine.runner import DeployRunner, LogLine


def _drain(gen):
    return list(gen)


def test_apply_uses_sudo_kubectl_with_node_kubeconfig(tmp_path, monkeypatch):
    # A manifest dir named after the harvester1 host, with one namespace file.
    host_dir = tmp_path / "harvester1"
    host_dir.mkdir()
    (host_dir / "namespaces.yml").write_text("apiVersion: v1\nkind: Namespace\nmetadata:\n  name: demo\n")

    cfg = {
        "type": "suse-virt",
        "name": "t",
        "config_dir": str(tmp_path),
        "vms": {"harvester1": {"ip": "10.0.0.11", "user": "rancher"}},
        "ssh": {"identity_file": "/root/.ssh/id_ed25519"},
    }

    captured = {}

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        captured["input"] = kwargs.get("input")
        return subprocess.CompletedProcess(argv, 0, stdout="namespace/demo created", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    runner = DeployRunner(cfg, tmp_path)
    events = _drain(runner.stream_apply())

    argv = captured["argv"]
    assert argv[0] == "ssh"
    assert "rancher@10.0.0.11" in argv  # SSHes as the node's user
    remote = argv[-1]
    # kubectl must run under sudo, picking the RKE2 (Harvester) or K3s kubeconfig.
    assert "sudo" in remote
    assert "kubectl apply -f -" in remote
    assert "/etc/rancher/rke2/rke2.yaml" in remote
    assert "/etc/rancher/k3s/k3s.yaml" in remote
    # The manifest body is streamed over stdin, not argv.
    assert "kind: Namespace" in captured["input"]
    # Success is reported.
    assert any(isinstance(e, LogLine) and "applied" in e.line for e in events)


def test_apply_is_noop_without_manifest_dirs(tmp_path, monkeypatch):
    # A profile like harvester-2n bundles no per-host manifests: apply must be a
    # clean no-op (no ssh call), not an error.
    called = {"n": 0}
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: called.__setitem__("n", called["n"] + 1))

    cfg = {"type": "suse-virt", "name": "t", "config_dir": str(tmp_path), "vms": {}}
    runner = DeployRunner(cfg, tmp_path)
    _drain(runner.stream_apply())

    assert called["n"] == 0
    assert runner._last_rc == 0


def test_apply_skips_the_labs_own_folders(tmp_path, monkeypatch):
    # A rancher lab dir has story/chapters.yaml: it is lab content, not a host.
    (tmp_path / "story").mkdir()
    (tmp_path / "story" / "chapters.yaml").write_text("chapters: []\n")
    (tmp_path / "custom").mkdir()
    (tmp_path / "custom" / "x.yaml").write_text("a: 1\n")
    (tmp_path / "bake").mkdir()  # smlm-workshop's image bake inputs
    (tmp_path / "bake" / "b.yaml").write_text("b: 1\n")
    called = {"n": 0}
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: called.__setitem__("n", called["n"] + 1))

    cfg = {"type": "rancher", "name": "t", "config_dir": str(tmp_path), "vms": {"rancher": {}}}
    runner = DeployRunner(cfg, tmp_path)
    events = _drain(runner.stream_apply())

    assert called["n"] == 0
    assert not any(isinstance(e, LogLine) and "story" in e.line for e in events)
    assert runner._last_rc == 0


def test_apply_records_the_ids_of_what_it_applied(tmp_path, monkeypatch):
    """#460/#461: the record is {node: {file: {sha256, objects}}} with ids only."""
    import hashlib

    from rodeo.state import load_state

    host_dir = tmp_path / "rancher"
    host_dir.mkdir()
    body = "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: c\n  namespace: demo\n---\napiVersion: v1\nkind: Namespace\nmetadata:\n  name: demo\n"
    (host_dir / "all.yaml").write_text(body)
    cfg = {"type": "rancher", "name": "rec", "config_dir": str(tmp_path),
           "vms": {"rancher": {"ip": "10.0.0.11", "user": "root"}},
           "ssh": {"identity_file": "/tmp/k"}}
    monkeypatch.setattr(subprocess, "run",
                        lambda argv, **kw: subprocess.CompletedProcess(argv, 0, stdout="", stderr=""))
    _drain(DeployRunner(cfg, tmp_path).stream_apply())

    assert load_state("rec")["applied_manifests"] == {"rancher": {"all.yaml": {
        "sha256": hashlib.sha256(body.encode()).hexdigest(),
        "objects": [
            {"apiVersion": "v1", "kind": "ConfigMap", "namespace": "demo", "name": "c"},
            {"apiVersion": "v1", "kind": "Namespace", "namespace": "", "name": "demo"},
        ],
    }}}


def _apply_twice(tmp_path, monkeypatch, first, second):
    """Apply *first*, then *second*, as rancher/x.yaml; return the remote commands of run two."""
    host_dir = tmp_path / "rancher"
    host_dir.mkdir(exist_ok=True)
    cfg = {"type": "rancher", "name": "same", "config_dir": str(tmp_path),
           "vms": {"rancher": {"ip": "10.0.0.11", "user": "root"}},
           "ssh": {"identity_file": "/tmp/k"}}
    seen = []

    def fake_run(argv, **kw):
        seen.append(argv[-1])
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    (host_dir / "x.yaml").write_text(first)
    _drain(DeployRunner(cfg, tmp_path).stream_apply())
    seen.clear()
    (host_dir / "x.yaml").write_text(second)
    _drain(DeployRunner(cfg, tmp_path).stream_apply())
    return seen


HPA = "apiVersion: autoscaling/{v}\nkind: HorizontalPodAutoscaler\nmetadata:\n  name: web\n  namespace: apps\n"
CM_NO_NS = "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: c\n"


def test_an_apiversion_bump_does_not_delete_the_object(tmp_path, monkeypatch):
    """#460 review: autoscaling/v1 -> v2 is the same HPA; deleting the old id removed it."""
    seen = _apply_twice(tmp_path, monkeypatch, HPA.format(v="v1"), HPA.format(v="v2"))
    assert not [r for r in seen if "kubectl delete" in r]


def test_writing_namespace_default_out_does_not_delete_the_object(tmp_path, monkeypatch):
    seen = _apply_twice(tmp_path, monkeypatch, CM_NO_NS, CM_NO_NS + "  namespace: default\n")
    assert not [r for r in seen if "kubectl delete" in r]


GITREPO = ("apiVersion: fleet.cattle.io/v1alpha1\nkind: GitRepo\nmetadata:\n"
           "  name: gitops-test\n  namespace: fleet-default\n")
NS = "apiVersion: v1\nkind: Namespace\nmetadata:\n  name: demo\n"


def _ids(text):
    return {(d["kind"], d["metadata"]["name"]) for d in yaml.safe_load_all(text) if d}


class _Cluster:
    """A node that applies and deletes like kubectl, with some files failing and some kinds gone."""

    def __init__(self):
        self.objects, self.fail_markers, self.gone_kinds, self.deletes = set(), set(), set(), 0

    def run(self, argv, **kw):
        remote, stdin = argv[-1], kw.get("input") or ""
        if "kubectl apply" in remote:
            if any(m in stdin for m in self.fail_markers):
                return subprocess.CompletedProcess(argv, 1, stdout="", stderr="admission webhook denied")
            self.objects |= _ids(stdin)
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
        self.deletes += 1
        ids = _ids(stdin)
        errs = [f'error: resource mapping not found for name: "{n}": no matches for kind "{k}"'
                for k, n in ids if k in self.gone_kinds]
        self.objects -= ids
        return subprocess.CompletedProcess(argv, 1 if errs else 0, stdout="", stderr="\n".join(errs))


def _prune_lab(tmp_path, monkeypatch, cluster):
    host_dir = tmp_path / "rancher"
    host_dir.mkdir(exist_ok=True)
    cfg = {"type": "rancher", "name": "prune", "config_dir": str(tmp_path),
           "vms": {"rancher": {"ip": "10.0.0.11", "user": "root"}},
           "ssh": {"identity_file": "/tmp/k"}}
    monkeypatch.setattr(subprocess, "run", cluster.run)

    def apply():
        runner = DeployRunner(cfg, tmp_path)
        _drain(runner.stream_apply())
        return runner

    return host_dir, apply


def test_an_object_moved_into_a_failing_file_is_not_deleted(tmp_path, monkeypatch):
    """#460 review: any failed file on a node skips that node's prune and keeps its record."""
    from rodeo.state import load_state

    cluster = _Cluster()
    host_dir, apply = _prune_lab(tmp_path, monkeypatch, cluster)
    (host_dir / "a.yaml").write_text(GITREPO)
    apply()
    (host_dir / "a.yaml").unlink()
    (host_dir / "b.yaml").write_text(GITREPO + "---\n" + "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: FAILME\n")
    cluster.fail_markers.add("FAILME")
    runner = apply()
    assert runner._last_rc == 1
    assert ("GitRepo", "gitops-test") in cluster.objects
    assert cluster.deletes == 0
    assert "a.yaml" in load_state("prune")["applied_manifests"]["rancher"]

    # Once b.yaml applies, a.yaml's object is still in b.yaml, so nothing is deleted.
    cluster.fail_markers.clear()
    apply()
    assert ("GitRepo", "gitops-test") in cluster.objects
    assert list(load_state("prune")["applied_manifests"]["rancher"]) == ["b.yaml"]


def test_an_object_whose_kind_is_gone_is_dropped_from_the_record(tmp_path, monkeypatch):
    """#460 review: 'no matches for kind' (CRD uninstalled) means already gone, not a retry forever."""
    from rodeo.state import load_state

    cluster = _Cluster()
    host_dir, apply = _prune_lab(tmp_path, monkeypatch, cluster)
    cm = "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: c\n"
    (host_dir / "gone.yaml").write_text(GITREPO + "---\n" + cm)
    (host_dir / "ns.yaml").write_text(NS)
    apply()
    (host_dir / "gone.yaml").unlink()
    cluster.gone_kinds.add("GitRepo")
    runner = apply()
    assert runner._last_rc == 0
    assert ("ConfigMap", "c") not in cluster.objects
    assert list(load_state("prune")["applied_manifests"]["rancher"]) == ["ns.yaml"]
    before = cluster.deletes
    apply()
    assert cluster.deletes == before


def test_an_entry_dropped_while_another_file_fails_is_deleted_on_the_next_clean_run(tmp_path, monkeypatch):
    """#460: f.yaml loses an object in the same run another file fails. The prune is
    skipped that run, but the dropped object must stay tracked and go next run."""
    from tests.test_issue_460_apply_prune import CM, GITREPO, NS, _apply, _Cluster, _lab, _write

    class _FailsG(_Cluster):
        fail = True

        def run(self, argv, **kw):
            if self.fail and "kubectl apply" in argv[-1] and "name: broken" in (kw.get("input") or ""):
                return subprocess.CompletedProcess(argv, 1, stdout="", stderr="rejected")
            return super().run(argv, **kw)

    cluster = _FailsG()
    _write(tmp_path, "f.yaml", NS + "---\n" + CM + "---\n" + GITREPO)
    cluster.fail = False
    _apply(tmp_path, monkeypatch, cluster)
    cm = ("v1", "ConfigMap", "iac-test", "extra")
    assert cm in cluster.objects

    cluster.fail = True
    _write(tmp_path, "f.yaml", NS + "---\n" + GITREPO)
    _write(tmp_path, "g.yaml", "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: broken\n")
    _apply(tmp_path, monkeypatch, cluster)
    assert cm in cluster.objects  # nothing deleted while a file fails

    (_lab(tmp_path) / "rancher" / "g.yaml").unlink()
    _apply(tmp_path, monkeypatch, cluster)
    assert cm not in cluster.objects
