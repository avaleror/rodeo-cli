"""#467: the downstream phase's completion depends on downstream_clusters: a change
(add, remove, move a node) makes deploy run it again and plan show it pending."""
from __future__ import annotations

import copy

from click.testing import CliRunner

from rodeo import state
from rodeo.commands.plan_cmd import plan_cmd
from rodeo.profiles import get_profile
from tests.test_plan_cmd import _flat
from tests.test_rancher_downstream import _lab_cfg


def _key(cfg):
    return get_profile(cfg["type"]).phase_key("downstream", cfg)


def test_the_key_changes_when_a_node_moves_or_a_cluster_goes(tmp_path):
    cfg = _lab_cfg("rancher-test", tmp_path)
    base = _key(cfg)
    assert base is not None

    moved = copy.deepcopy(cfg)
    moved["downstream_clusters"][0]["nodes"].append("rke2")
    moved["downstream_clusters"][1]["nodes"].remove("rke2")
    assert _key(moved) != base

    fewer = copy.deepcopy(cfg)
    fewer["downstream_clusters"].pop()
    assert _key(fewer) != base

    same = copy.deepcopy(cfg)
    assert _key(same) == base


def test_other_phases_keep_their_key(tmp_path):
    cfg = _lab_cfg("rancher-test", tmp_path)
    moved = copy.deepcopy(cfg)
    moved["downstream_clusters"].pop()
    prof = get_profile(cfg["type"])
    for phase in ("rancher", "apply", "finalise"):
        assert prof.phase_key(phase, cfg) == prof.phase_key(phase, moved)


def test_plan_shows_downstream_pending_after_the_clusters_change(tmp_path):
    cfg = _lab_cfg("rancher-test", tmp_path)
    lab = tmp_path / "labs" / "rancher-test"
    name = cfg["name"]
    old = copy.deepcopy(cfg)
    old["downstream_clusters"].append({"name": "gone", "distro": "k3s", "nodes": []})
    state.mark_phase_done("downstream", name, _key(old))
    out = _flat(CliRunner().invoke(plan_cmd, ["--config-dir", str(lab)]).output)
    assert "downstream done" not in out
    state.mark_phase_done("downstream", name, _key(cfg))
    out = _flat(CliRunner().invoke(plan_cmd, ["--config-dir", str(lab)]).output)
    assert "downstream done" in out
