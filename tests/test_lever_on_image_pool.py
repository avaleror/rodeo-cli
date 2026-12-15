"""On an NVMe-pool host, lever's /var/lib/lever is bind-mounted from the pool (#402)."""
from pathlib import Path

import yaml

TASKS = Path(__file__).resolve().parents[1] / "rodeo/data/ansible/roles/kvm_host/tasks/nvme_storage.yml"


def _block():
    return next(t for t in yaml.safe_load(TASKS.read_text())
                if t.get("name") == "Put lever's files on the NVMe pool")


def test_only_under_lever():
    assert "provisioner" in str(_block()["when"]) and "lever" in str(_block()["when"])


def test_bind_mount_from_the_pool_keeps_the_path():
    mount = next(t for t in _block()["block"] if "ansible.posix.mount" in t)["ansible.posix.mount"]
    assert mount["path"] == "/var/lib/lever"
    assert mount["src"] == "{{ image_dir }}/lever"
    assert "bind" in mount["opts"] and "nofail" in mount["opts"]
    assert mount["state"] == "mounted"


def test_lever_paths_unchanged():
    from rodeo.lever.apply import POOL_PATH
    from rodeo.lever.render import IMAGES, SEEDS

    assert all(p.startswith("/var/lib/lever/") for p in (IMAGES, SEEDS, POOL_PATH))


class _Pool:
    def __init__(self, calls, active):
        self.calls, self.active = calls, active

    def isActive(self):
        return self.active

    def build(self, flags):
        self.calls.append("build")

    def destroy(self):
        self.calls.append("stop")
        self.active = False

    def create(self, flags):
        self.calls.append("start")
        self.active = True

    def setAutostart(self, on):
        self.calls.append("autostart")


class _LibvirtErr(Exception):
    pass


def _writer(monkeypatch, pool):
    import types

    import rodeo.lever.writer as w

    fake = types.SimpleNamespace(libvirtError=_LibvirtErr)
    monkeypatch.setattr(w, "_libvirt", lambda: fake)
    writer = w.LibvirtWriter("qemu:///system")
    conn = types.SimpleNamespace(storagePoolLookupByName=lambda name: pool)
    monkeypatch.setattr(writer, "_c", lambda: conn)
    return writer


def test_a_defined_pool_whose_directory_went_is_built_before_it_starts(monkeypatch):
    calls = []
    _writer(monkeypatch, _Pool(calls, active=False)).ensure_pool("lever", "/var/lib/lever/pool")
    assert calls == ["build", "start", "autostart"]


def test_a_running_pool_is_not_rebuilt(monkeypatch, tmp_path):
    calls = []
    _writer(monkeypatch, _Pool(calls, active=True)).ensure_pool("lever", str(tmp_path))
    assert calls == ["autostart"]


def test_a_running_pool_whose_directory_a_mount_hid_is_stopped_and_rebuilt(monkeypatch, tmp_path):
    calls = []
    _writer(monkeypatch, _Pool(calls, active=True)).ensure_pool("lever", str(tmp_path / "gone"))
    assert calls == ["stop", "build", "start", "autostart"]


def test_a_remote_uri_never_checks_a_local_directory(monkeypatch, tmp_path):
    calls = []
    w = _writer(monkeypatch, _Pool(calls, active=True))
    w.uri = "qemu+ssh://root@host/system"
    w.ensure_pool("lever", str(tmp_path / "gone"))
    assert calls == ["autostart"]
