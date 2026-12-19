"""#461: plan --diff lists a lab's manifests against the record the apply phase keeps
(state "applied_manifests": {node: {file: {"sha256": <hex of the file bytes>,
"objects": [...]}}}). Local only, and deploy's reconcile never sees these rows."""
from __future__ import annotations

import hashlib

from click.testing import CliRunner

from rodeo import state
from rodeo.commands import plan_cmd as plan_cmd_mod
from rodeo.commands.plan_cmd import plan_cmd
from rodeo.config import load_config
from rodeo.profiles import get_profile
from tests.test_plan_cmd import _flat

CM = "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: {n}\n  namespace: x\n"


def _obj(n):
    return [{"apiVersion": "v1", "kind": "ConfigMap", "namespace": "x", "name": n}]


def _lab(tmp_path):
    lab = tmp_path / "lab"
    (lab / "rancher").mkdir(parents=True)
    (lab / "rodeo-plan.yaml").write_text("name: mlab\n")
    for n in ("new", "same", "changed"):
        (lab / "rancher" / f"{n}.yaml").write_text(CM.format(n=n))
    sha = lambda n: hashlib.sha256(CM.format(n=n).encode()).hexdigest()  # noqa: E731
    state.save_state({"applied_manifests": {"rancher": {
        "same.yaml": {"sha256": sha("same"), "objects": _obj("same")},
        "changed.yaml": {"sha256": "0" * 64, "objects": _obj("changed")},
        "gone.yaml": {"sha256": sha("gone"), "objects": _obj("gone")},
    }}}, "mlab")
    return lab


def test_plan_diff_lists_manifests_against_the_record(tmp_path):
    lab = _lab(tmp_path)
    result = CliRunner().invoke(plan_cmd, ["--config-dir", str(lab), "--diff"])
    out = _flat(result.output)
    assert "+ manifest rancher/new.yaml" in out
    assert "~ manifest rancher/changed.yaml" in out
    assert "- manifest rancher/gone.yaml" in out
    assert "manifest rancher/same.yaml" in out
    assert "~ manifest rancher/same.yaml" not in out
    assert "+ manifest rancher/same.yaml" not in out


def test_reconcile_rows_never_carry_manifests(tmp_path):
    lab = _lab(tmp_path)
    cfg = load_config(lab / "rodeo-plan.yaml", config_dir=str(lab))
    rows, _ = plan_cmd_mod.diff_rows(cfg, get_profile(cfg.get("type", "suse-virt")))
    assert not [r for r in rows if r.get("kind") == "manifest"]
