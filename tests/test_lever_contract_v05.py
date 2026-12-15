"""Lever contract v0.5: VMs created once (reconcile: create) and a TPM."""
from __future__ import annotations

import copy
import xml.etree.ElementTree as ET

import pytest

from rodeo.lever.errors import LeverSchemaError
from rodeo.lever.render import render
from rodeo.lever.schema import check_stack

from tests.test_lever_apply import STACK, FakeHost, paths, run, states  # noqa: F401


def _v05():
    s = copy.deepcopy(STACK)
    s["v"] = "0.5"
    db = s["vms"][1]
    db["reconcile"] = "create"
    db["tpm"] = True
    return s


def _xml(stack, domain):
    return next(v.decode() for k, v in render(stack).items() if k.endswith(f"domain-{domain}.xml"))


def _redefine(host, name, edit):
    """What a tool outside lever does: dump the XML, change it, define it again."""
    o = host.objs["domain"][name]
    root = ET.fromstring(o["xml"])
    edit(root)
    o["xml"] = ET.tostring(root, encoding="unicode")


def _memory(root, mib):
    root.find("memory").text = str(mib)


def test_v05_validates_and_renders_a_tpm_only_where_asked():
    s = check_stack(_v05())
    assert "<tpm model='tpm-crb'>" in _xml(s, "app-db")
    assert "<backend type='emulator' version='2.0'/>" in _xml(s, "app-db")
    assert "<tpm" not in _xml(s, "app-web")


@pytest.mark.parametrize("field, value", [("reconcile", "create"), ("tpm", True)])
def test_the_new_fields_need_v05(field, value):
    s = copy.deepcopy(STACK)
    s["v"] = "0.4"
    s["vms"][1][field] = value
    with pytest.raises(LeverSchemaError, match="need v 0.5"):
        check_stack(s)


def test_an_unknown_reconcile_value_is_refused():
    s = _v05()
    s["vms"][1]["reconcile"] = "never"
    with pytest.raises(LeverSchemaError):
        check_stack(s)


def test_v05_differs_from_v04_only_by_the_flash_loader_on_efi_vms():
    s4 = copy.deepcopy(STACK)
    s4["v"] = "0.4"
    s5 = copy.deepcopy(STACK)
    s5["v"] = "0.5"
    loader = b"    <loader type='pflash'/>\n"
    r4, r5 = render(s4), render(s5)
    assert r4.keys() == r5.keys()
    for key in r4:
        assert r5[key].replace(loader, b"") == r4[key]


def test_create_once_is_created_like_any_vm(paths):  # noqa: F811
    host = FakeHost()
    out = run(_v05(), host, paths)
    done = {(a["kind"], a["name"], a["action"]) for a in out["actions"]}
    assert ("domain", "app-db", "create") in done and ("domain", "app-db", "start") in done
    assert host.domain_active("app-db")


def test_a_changed_create_once_domain_is_kept_and_plan_still_shows_it(paths):  # noqa: F811
    s = _v05()
    host = FakeHost()
    run(s, host, paths)
    _redefine(host, "app-db", lambda r: _memory(r, 4096))
    assert states(s, host)[("domain", "app-db")] == "drift"
    before = host.defines
    out = run(s, host, paths)
    assert host.defines == before
    assert {"kind": "domain", "name": "app-db", "action": "keep",
            "detail": "reconcile create"} in out["actions"]
    assert ET.fromstring(host.objs["domain"]["app-db"]["xml"]).findtext("memory") == "4096"


def test_a_changed_always_domain_is_still_put_back(paths):  # noqa: F811
    s = _v05()
    host = FakeHost()
    run(s, host, paths)
    _redefine(host, "app-web", lambda r: _memory(r, 4096))
    run(s, host, paths)
    assert ET.fromstring(host.objs["domain"]["app-web"]["xml"]).findtext("memory") != "4096"


def test_a_stopped_create_once_vm_is_not_started_or_waited_for(paths):  # noqa: F811
    s = _v05()
    host = FakeHost()
    run(s, host, paths)
    host.objs["domain"]["app-db"]["active"] = False  # e.g. Metal3 powered it off
    host.objs["domain"]["app-db"]["autostart"] = True
    out = run(s, host, paths)
    assert not host.domain_active("app-db")
    assert host.objs["domain"]["app-db"]["autostart"] is True
    assert ("domain", "app-db", "start") not in {(a["kind"], a["name"], a["action"])
                                                 for a in out["actions"]}


def test_a_resized_create_once_volume_is_not_refused(paths):  # noqa: F811
    s = _v05()
    host = FakeHost()
    run(s, host, paths)
    vol = next(v for v in host.pools["lever"] if "-db-" in v)
    host.vol_capacity[vol] += 1 << 30
    run(s, host, paths)  # an always VM would raise "lever never resizes"


def test_a_missing_create_once_domain_is_created_again(paths):  # noqa: F811
    s = _v05()
    host = FakeHost()
    run(s, host, paths)
    host.remove_domain("app-db")
    out = run(s, host, paths)
    assert ("domain", "app-db", "create") in {(a["kind"], a["name"], a["action"])
                                              for a in out["actions"]}


def test_v05_efi_asks_for_flash_firmware_and_v04_does_not():
    s5 = _v05()
    s5["vms"][0]["firmware"] = "efi"
    s5["vms"][1]["firmware"] = "bios"
    assert "<loader type='pflash'/>" in _xml(check_stack(s5), "app-web")
    assert "<loader" not in _xml(s5, "app-db")
    s4 = copy.deepcopy(STACK)
    s4["v"] = "0.4"
    s4["vms"][0]["firmware"] = "efi"
    assert "<loader" not in _xml(check_stack(s4), "app-web")
