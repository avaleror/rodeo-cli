"""A re-run of the vms phase under lever keeps autostart on a finished lab (#399)."""
from rodeo.engine import libvirt as lvmod
from rodeo.engine.libvirt import VMInfo
from rodeo.engine.runner import keep_autostart


class _Driver:
    def __init__(self, on):
        self.on = on

    def __call__(self, uri):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def list_vms(self, names):
        return [VMInfo(name=n, state="running" if n in self.on else "not found",
                       autostart=n in self.on) for n in names]


def _stack():
    return {"v": "0.4", "id": "4d731579-3ad3-4790-975f-98f432516648", "name": "w2n",
            "vms": [{"name": "harvester1", "domain": "harvester1", "nics": []},
                    {"name": "rancher", "domain": "rancher", "nics": []},
                    {"name": "extra", "domain": "extra", "nics": [], "autostart": False}]}


def test_existing_domains_with_autostart_keep_it(monkeypatch):
    monkeypatch.setattr(lvmod, "LibvirtDriver", _Driver({"harvester1", "extra"}))
    stack = _stack()
    keep_autostart(stack, "qemu:///system")
    vms = {vm["name"]: vm for vm in stack["vms"]}
    assert vms["harvester1"]["autostart"] is True
    assert "autostart" not in vms["rancher"]        # new or off: lever's default (off) stands
    assert vms["extra"]["autostart"] is False       # a stack that says it wins


def test_a_fresh_lab_is_left_alone(monkeypatch):
    monkeypatch.setattr(lvmod, "LibvirtDriver", _Driver(set()))
    stack = _stack()
    keep_autostart(stack, "qemu:///system")
    assert [vm.get("autostart") for vm in stack["vms"]] == [None, None, False]


def test_libvirt_unreachable_leaves_the_stack_as_is(monkeypatch):
    def boom(uri):
        raise RuntimeError("no libvirt")
    monkeypatch.setattr(lvmod, "LibvirtDriver", boom)
    stack = _stack()
    keep_autostart(stack, "qemu:///system")
    assert [vm.get("autostart") for vm in stack["vms"]] == [None, None, False]
