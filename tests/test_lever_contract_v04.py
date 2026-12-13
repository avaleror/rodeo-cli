"""Lever contract v0.4: what a Harvester node needs (nic model, define-only VMs, a serial log file)."""
from __future__ import annotations

import copy

import pytest

from rodeo.lever.errors import LeverSchemaError
from rodeo.lever.render import render
from rodeo.lever.schema import check_stack

from tests.test_lever_apply import STACK, FakeHost, run


def _v04():
    s = copy.deepcopy(STACK)
    s["v"] = "0.4"
    db = s["vms"][1]
    db["nics"][0]["model"] = "e1000"
    db["start"] = False
    db["serial_log"] = "/var/log/rodeo-serial/db_serial.log"
    return s


def _xml(stack, domain):
    return next(v.decode() for k, v in render(stack).items() if k.endswith(f"domain-{domain}.xml"))


def test_v04_validates_and_renders_the_new_fields():
    s = check_stack(_v04())
    db = _xml(s, "app-db")
    assert "<model type='e1000'/>" in db
    assert "<model type='virtio'/>" in _xml(s, "app-web")
    assert "<serial type='file'>" in db and "/var/log/rodeo-serial/db_serial.log" in db
    assert "<serial type='file'>" not in _xml(s, "app-web")


def test_the_new_fields_need_v04():
    s = _v04()
    s["v"] = "0.3"
    with pytest.raises(LeverSchemaError):
        check_stack(s)


def test_an_unknown_nic_model_is_refused():
    s = _v04()
    s["vms"][1]["nics"][0]["model"] = "rtl8139x"
    with pytest.raises(LeverSchemaError):
        check_stack(s)


def test_v02_and_v03_render_byte_for_byte_as_before():
    s3 = copy.deepcopy(STACK)
    s3["v"] = "0.3"
    s4 = copy.deepcopy(STACK)
    s4["v"] = "0.4"
    assert render(STACK) != {} and render(s3) == render(s4)


def test_start_false_defines_but_never_starts(tmp_path):
    from rodeo.lever.apply import Paths

    paths = Paths(images=tmp_path / "images", seeds=tmp_path / "seeds", pool=str(tmp_path / "pool"))
    host = FakeHost()
    out = run(_v04(), host, paths)
    done = {(a["kind"], a["name"], a["action"]) for a in out["actions"]}
    assert ("domain", "app-db", "create") in done
    assert ("domain", "app-db", "start") not in done
    assert not host.domain_active("app-db")
    assert host.domain_active("app-web")
    # a second apply leaves it defined, and a domain someone started stays running
    run(_v04(), host, paths)
    assert not host.domain_active("app-db")
    host.start_domain("app-db")
    run(_v04(), host, paths)
    assert host.domain_active("app-db")
