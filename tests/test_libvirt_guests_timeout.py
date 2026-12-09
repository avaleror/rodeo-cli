"""Acceptance test for the libvirt-guests shutdown timeout. Do not edit the copy."""
from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
LIBVIRT = ROOT / "rodeo/data/ansible/roles/kvm_host/tasks/libvirt.yml"


def _conf() -> dict:
    for task in yaml.safe_load(LIBVIRT.read_text()):
        copy = task.get("ansible.builtin.copy") or {}
        if copy.get("dest") == "/etc/sysconfig/libvirt-guests":
            return dict(line.split("=", 1) for line in copy["content"].split())
    raise AssertionError("libvirt-guests config task missing")


def test_timeout_leaves_room_for_an_etcd_node():
    assert int(_conf()["SHUTDOWN_TIMEOUT"]) == 300


def test_the_rest_of_the_config_is_unchanged():
    conf = _conf()
    assert conf["ON_SHUTDOWN"] == "shutdown"
    assert conf["ON_BOOT"] == "start"
    assert conf["PARALLEL_SHUTDOWN"] == "4"
    assert set(conf) == {"ON_SHUTDOWN", "ON_BOOT", "PARALLEL_SHUTDOWN", "SHUTDOWN_TIMEOUT"}


def test_comment_no_longer_claims_the_90s_window_covers_the_fleet():
    text = LIBVIRT.read_text()
    assert "shuts down within GCP's ~90s ACPI window" not in text
    assert "GCP" in text
