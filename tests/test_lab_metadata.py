"""#484: each bundled lab's label, RAM need and cloud sizes come from its folder's lab.yaml."""
from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path

import yaml

from rodeo import labseed, preflight
from rodeo.providers import instance_catalog as ic

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "rodeo" / "data" / "examples"
# Values before #484, captured from the hand-typed lists. They must move over unchanged.
EXPECTED = json.loads((Path(__file__).with_name("expected_lab_metadata.json")).read_text())


def _catalog(c):
    return {p: {t: dataclasses.asdict(o) for t, o in tiers.items()} for p, tiers in c.items()}


def test_every_bundled_lab_folder_has_a_lab_yaml_with_a_label():
    for folder in sorted(p for p in EXAMPLES.iterdir() if p.is_dir()):
        meta = folder / "lab.yaml"
        assert meta.is_file(), f"{folder.name} has no lab.yaml"
        assert (yaml.safe_load(meta.read_text()) or {}).get("label"), f"{folder.name}/lab.yaml has no label"


def test_values_move_over_unchanged():
    assert labseed.PROFILE_EXAMPLE == EXPECTED["PROFILE_EXAMPLE"]
    assert preflight.PROFILE_SIZING == EXPECTED["PROFILE_SIZING"]
    assert _catalog(ic.AWS_PROFILE_TIERS) == EXPECTED["AWS_PROFILE_TIERS"]
    assert _catalog(ic.GCP_PROFILE_TIERS) == EXPECTED["GCP_PROFILE_TIERS"]


def test_the_lists_are_no_longer_typed_in_code():
    src = {f: (ROOT / "rodeo" / f).read_text() for f in
           ("labseed.py", "preflight.py", "providers/instance_catalog.py")}
    assert '"harvester-ha": "harvester-ha-config"' not in src["labseed.py"]
    assert '"ram_gib": 18' not in src["preflight.py"]
    assert not re.search(r"InstanceOffer\(\s*\"m\d", src["providers/instance_catalog.py"])
    assert "m8id.4xlarge" not in src["providers/instance_catalog.py"]


def test_rodeo_init_does_not_copy_lab_yaml_into_the_users_lab(tmp_path):
    from click.testing import CliRunner

    from rodeo.commands.init_cmd import init_cmd

    dest = tmp_path / "mylab"
    result = CliRunner().invoke(init_cmd, ["--profile", "rancher-test", str(dest)])
    assert (dest / "rodeo-plan.yaml").exists(), result.output
    assert not (dest / "lab.yaml").exists()
