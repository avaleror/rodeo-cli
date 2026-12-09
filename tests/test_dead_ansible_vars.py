"""Acceptance test: the runner stops writing Ansible vars no role reads. Do not edit the copy."""
from __future__ import annotations

import re
from pathlib import Path

from rodeo.engine.runner import DeployRunner, load_vars_file

ROOT = Path(__file__).resolve().parents[1]
ANSIBLE = ROOT / "rodeo/data/ansible"
DEAD = {
    "host_prep",
    "host_prep_sysctls",
    "libvirt_ovmf_code",
    "libvirt_ovmf_vars_template",
    "libvirt_storage_device",
    "libvirt_storage_fs_type",
    "libvirt_storage_mount_point",
}
HOST_PREP = {
    "sysctls": ["net.ipv4.conf.all.rp_filter=2"],
    "selinux_mode": "permissive",
    "libvirt": {
        "ovmf_code": "/usr/share/qemu/ovmf-x86_64-4m-code.bin",
        "ovmf_vars_template": "/usr/share/qemu/ovmf-x86_64-4m-vars.bin",
    },
}
CFG = {
    "name": "dead",
    "credentials": {"harvester_os_password": "Secret123", "harvester_token": "tok"},
    "network": {"vip": "192.168.122.10"},
}


def _vars(tmp_path, monkeypatch) -> dict:
    from rodeo import inventory

    real = inventory.build_inventory

    def with_host_prep(cfg):
        inv = real(cfg)
        inv["host_prep"] = HOST_PREP
        return inv

    monkeypatch.setattr(inventory, "build_inventory", with_host_prep)
    return load_vars_file(DeployRunner(dict(CFG), tmp_path)._write_vars_file())


def _code_text() -> str:
    chunks = []
    for path in ANSIBLE.rglob("*"):
        if path.is_file() and "defaults" not in path.parts:
            lines = path.read_text(errors="replace").splitlines()
            chunks += [ln for ln in lines if not ln.lstrip().startswith("#")]
    return "\n".join(chunks)


def test_dead_keys_are_not_written(tmp_path, monkeypatch):
    data = _vars(tmp_path, monkeypatch)
    assert not DEAD & set(data)
    assert data["selinux_mode"] == "permissive"


def test_every_written_key_is_read_outside_comments(tmp_path, monkeypatch):
    code = _code_text()
    data = _vars(tmp_path, monkeypatch)
    unread = [k for k in data if not re.search(rf"\b{re.escape(k)}\b", code)]
    assert not unread, unread


def test_dead_task_file_removed():
    assert not (ANSIBLE / "roles/kvm_host/tasks/storage-network.yml").exists()
