"""rodeo clean on a suse-telco lab also removes what telco leaves besides its VMs."""
from __future__ import annotations

import fnmatch
import inspect

import rodeo.commands.clean as clean


def test_telco_work_trees_go(tmp_path, monkeypatch):
    for d in clean.TELCO_DIRS:
        (tmp_path / d / "sub").mkdir(parents=True)
        (tmp_path / d / "sub" / "f").write_text("x")
    (tmp_path / "workshop-cache").mkdir()  # not telco's: stays
    calls = []
    monkeypatch.setattr(clean.subprocess, "run", lambda *a, **k: calls.append(a))
    clean._destroy_telco_extras(tmp_path)
    assert not any((tmp_path / d).exists() for d in clean.TELCO_DIRS)
    assert (tmp_path / "workshop-cache").is_dir()


def test_telco_files_match_sushy_boot_media_and_the_combustion_seed():
    names = ["mgmt-combustion.iso",
             "boot-09620e75-a574-4e46-9639-2263f5768e3d-iso-a1000004-0f00-4000-8000-000000000023.img"]
    for n in names:
        assert any(fnmatch.fnmatch(n, pat) for pat in clean.TELCO_FILES), n
    assert not any(fnmatch.fnmatch("rancher-vda.qcow2", pat) for pat in clean.TELCO_FILES)


def test_only_a_telco_lab_runs_the_telco_cleanup():
    src = inspect.getsource(clean)
    assert 'get("type") == "suse-telco"' in src and "_destroy_telco_extras(image_dir)" in src
