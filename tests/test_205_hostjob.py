"""#205 stage 2: one host-job builder (rodeo/deployment/hostjob.py) produces every script
`rodeo up` and `rodeo fleet` send to a host, byte for byte what they send today."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import rodeo
from tests.golden_cases_205 import cases

GOLDEN = json.loads((Path(__file__).parent / "golden_205_hostjob.json").read_text())
SRC = Path(rodeo.__file__).parent


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    return cases(tmp_path_factory.mktemp("ws"))


def test_every_case_is_still_covered(rendered):
    assert set(rendered) == set(GOLDEN)


@pytest.mark.parametrize("key", sorted(GOLDEN))
def test_scripts_are_byte_identical(rendered, key):
    assert rendered[key] == GOLDEN[key]


def test_one_builder_owns_the_markers_and_run_styles():
    assert (SRC / "deployment" / "hostjob.py").is_file()
    owners = {}
    for token in ("AWS_UP_RUNNING", "AWS_UP_EXIT:", "AWS_UP_DETACHED", "RODEO_FLEET_UP:", "ALREADY_RUNNING",
                  "tmux new-session"):
        files = sorted(str(p.relative_to(SRC)) for p in SRC.rglob("*.py")
                       if re.search(re.escape(token), p.read_text()))
        owners[token] = files
    assert all(files == ["deployment/hostjob.py"] for files in owners.values()), owners


def test_up_and_fleet_import_the_builder():
    for mod in ("providers/remote_up.py", "fleet/deploy.py", "fleet/status.py"):
        assert "deployment.hostjob" in (SRC / mod).read_text() or "deployment import hostjob" in (
            SRC / mod).read_text(), mod
