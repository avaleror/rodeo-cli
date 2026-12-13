"""Contract v0.4 cases the sensor test does not pin."""
from __future__ import annotations

import copy

import pytest

from rodeo.lever.errors import LeverSchemaError
from rodeo.lever.render import render
from rodeo.lever.schema import check_stack

from tests.test_lever_apply import STACK, FakeHost, run


def _v04(**vm):
    s = copy.deepcopy(STACK)
    s["v"] = "0.4"
    s["vms"][1].update(vm)
    return s


def _xml(stack, domain):
    return next(v.decode() for k, v in render(stack).items() if k.endswith(f"domain-{domain}.xml"))


@pytest.mark.parametrize("v", ["0.2", "0.3"])
@pytest.mark.parametrize("field", ["start", "serial_log", "model"])
def test_each_new_field_needs_v04(v, field):
    s = _v04()
    s["v"] = v
    if field == "model":
        s["vms"][1]["nics"][0]["model"] = "virtio"
    else:
        s["vms"][1][field] = True if field == "start" else "/var/log/x.log"
    with pytest.raises(LeverSchemaError, match="need v 0.4"):
        check_stack(s)


def test_serial_log_must_be_absolute():
    with pytest.raises(LeverSchemaError):
        check_stack(_v04(serial_log="logs/db.log"))


def test_serial_log_is_escaped_and_comes_after_the_console():
    xml = _xml(check_stack(_v04(serial_log="/var/log/it's<db>.log")), "app-db")
    assert "<source path='/var/log/it&apos;s&lt;db&gt;.log' append='on'/>" in xml
    assert xml.index("</console>") < xml.index("<serial type='file'>") < xml.index("<graphics")
    assert "      <target port='1'/>\n    </serial>" in xml


def test_start_true_is_the_default():
    s = _v04(start=True)
    assert render(s) == render(_v04())


def test_start_false_domain_still_gets_marked_and_updated(tmp_path):
    from rodeo.lever.apply import Paths

    paths = Paths(images=tmp_path / "images", seeds=tmp_path / "seeds", pool=str(tmp_path / "pool"))
    host = FakeHost()
    run(_v04(start=False), host, paths)
    s = _v04(start=False, serial_log="/var/log/db.log")
    out = run(s, host, paths)
    done = {(a["kind"], a["name"], a["action"]) for a in out["actions"]}
    assert ("domain", "app-db", "update") in done
    assert not host.domain_active("app-db")
    assert out["reboot_needed"] == []
