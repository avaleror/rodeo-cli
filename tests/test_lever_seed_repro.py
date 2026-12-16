"""lever-seed-repro: under lever the cloud-init seed ISOs come out byte-identical
from one run to the next, so a second `rodeo up` leaves lever's seeds alone.
Without lever the xorriso command is exactly what it was (the Instruqt path)."""
from __future__ import annotations

import re
from pathlib import Path

import jinja2
import yaml

ROLE = Path(__file__).resolve().parent.parent / "rodeo/data/ansible/roles/vms/tasks"
FIXED = "1970010100000100"
SEEDS = {
    "rancher_image.yml": "Build Rancher cloud-init seed ISO",
    "downstream_image.yml": "Build downstream cloud-init seed ISOs",
    "eib_image.yml": "Build EIB cloud-init seed ISO",
    "telco_image.yml": "Build the combustion seed ISO",
}
TODAY = {
    "rancher_image.yml": "xorriso -as mkisofs -V cidata -J -r -o '/img/rancher-cloud-init.iso' "
    "/tmp/rancher-cloud-init/meta-data /tmp/rancher-cloud-init/user-data "
    "/tmp/rancher-cloud-init/network-config",
    "downstream_image.yml": "xorriso -as mkisofs -V cidata -J -r -o '/img/k3s-1-cloud-init.iso' "
    "/tmp/k3s-1-cloud-init/meta-data /tmp/k3s-1-cloud-init/user-data "
    "/tmp/k3s-1-cloud-init/network-config",
    "eib_image.yml": "xorriso -as mkisofs -V cidata -J -r -o '/img/eib-cloud-init.iso' "
    "/tmp/eib-cloud-init/meta-data /tmp/eib-cloud-init/user-data /tmp/eib-cloud-init/network-config",
    "telco_image.yml": "xorriso -as mkisofs -V combustion -J -r -o '/img/k3s-1-combustion.iso' "
    "/tmp/telco-combustion/k3s-1",
}


def _task(fname):
    tasks = yaml.safe_load((ROLE / fname).read_text())
    return next(t for t in tasks if t["name"] == SEEDS[fname])


def _render(fname, **extra):
    cmd = _task(fname)["ansible.builtin.command"]
    env = jinja2.Environment(undefined=jinja2.StrictUndefined)
    env.filters["bool"] = lambda v: str(v).lower() in ("1", "true", "yes", "on")
    out = env.from_string(cmd).render(image_dir="/img", item={"name": "k3s-1"}, **extra)
    return re.sub(r"\s+", " ", out).strip()


def test_without_lever_the_command_is_unchanged():
    for fname, want in TODAY.items():
        assert _render(fname) == want, fname
        assert _render(fname, lever_provisioned=False) == want, fname


def test_under_lever_every_date_in_the_iso_is_fixed():
    for fname in SEEDS:
        got = _render(fname, lever_provisioned=True)
        assert f"--modification-date={FIXED}" in got, fname
        assert f"--set_all_file_dates {FIXED}" in got, fname
        assert got.startswith("xorriso -as mkisofs -V "), fname
        assert f"-J -r --modification-date={FIXED}" in got, fname
        assert got.endswith(TODAY[fname].rsplit(" ", 1)[-1]), fname


def test_no_other_task_changed_shape():
    for fname, name in SEEDS.items():
        t = _task(fname)
        assert set(t) <= {"name", "ansible.builtin.command", "loop", "loop_control"}, (fname, set(t))


def _hash_cmd(**extra):
    tasks = yaml.safe_load((ROLE / "telco_image.yml").read_text())
    cmd = next(t for t in tasks if t["name"] == "Hash the mgmt root password")["ansible.builtin.command"]
    env = jinja2.Environment(undefined=jinja2.StrictUndefined)
    env.filters["bool"] = lambda v: str(v).lower() in ("1", "true", "yes", "on")
    env.filters["hash"] = lambda v, algo: __import__("hashlib").new(algo, v.encode()).hexdigest()
    return env.from_string(cmd).render(mgmt_root_password="pw", **extra).strip()


def test_mgmt_password_hash_has_a_fixed_salt_only_under_lever():
    assert _hash_cmd() == "openssl passwd -6 -stdin"
    salted = _hash_cmd(lever_provisioned=True)
    assert salted == _hash_cmd(lever_provisioned=True)
    assert re.fullmatch(r"openssl passwd -6 -salt [0-9a-f]{16} -stdin", salted), salted
