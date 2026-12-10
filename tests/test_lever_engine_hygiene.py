"""Acceptance test for slow task lever-engine-hygiene (review #378, T2 and T3).

T2: the lever hook in rodeo up uses the lab's libvirt URI, like the rest of the runner.
T3: lever never replaces libvirt-python's process-wide error handler.
"""
from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from rodeo import lab_inventory
from rodeo.engine.runner import DeployRunner
from tests.conftest import drain
from tests.test_lever_provisioner import SID, LeverProfile, lever_profile  # noqa: F401


@pytest.mark.parametrize("libvirt_cfg, want", [
    ({}, "qemu:///system"),
    ({"uri": "qemu:///session"}, "qemu:///session"),
    ({"uri": "qemu+ssh://root@kvm01/system"}, "qemu+ssh://root@kvm01/system"),
])
def test_hook_uses_the_lab_uri(lever_profile, monkeypatch, libvirt_cfg, want):  # noqa: F811
    import rodeo.lever.apply as apply_mod
    import rodeo.lever.backend as backend_mod
    import rodeo.lever.writer as writer_mod

    seen = []
    monkeypatch.setattr(backend_mod, "LibvirtBackend", lambda uri: seen.append(("backend", uri)))
    monkeypatch.setattr(writer_mod, "LibvirtWriter", lambda uri: seen.append(("writer", uri)))
    monkeypatch.setattr(apply_mod, "apply", lambda *a, **k: {
        "actions": [], "reboot_needed": [], "restart_needed": []})
    monkeypatch.setattr(DeployRunner, "stream_ansible",
                        lambda self, tags, vf, extra_vars=None: (setattr(self, "_last_rc", 0), iter(()))[1])
    monkeypatch.setattr(lab_inventory, "stack_id", lambda plan: SID)
    cfg = {"type": "lever-fake", "name": "lv", "provisioner": "lever",
           "ansible": {"inventory": "inv"}, "libvirt": libvirt_cfg}
    r = DeployRunner(cfg, Path("."), install_collections=False, reconcile=False)
    drain(r.stream_lever_vms(lever_profile, Path("/dev/null")))
    assert r._last_rc == 0
    assert seen == [("backend", want), ("writer", want)]


def test_no_hardcoded_uri_in_the_hook():
    assert '"qemu:///system"' not in inspect.getsource(DeployRunner.stream_lever_vms).replace(
        'get("uri", "qemu:///system")', "")


def test_lever_never_replaces_the_libvirt_error_handler():
    import rodeo.lever.backend as backend_mod
    import rodeo.lever.writer as writer_mod

    for mod in (backend_mod, writer_mod):
        assert "registerErrorHandler" not in inspect.getsource(mod)
