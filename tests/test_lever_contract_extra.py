"""Extra lever contract checks beyond the acceptance test."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from rodeo.lever.errors import LeverSchemaError
from rodeo.lever.schema import load_stack, validate

FIXTURE = Path(__file__).parent / "fixtures" / "lever" / "stack.yaml"


def _load(tmp_path, mutate):
    doc = yaml.safe_load(FIXTURE.read_text())
    mutate(doc)
    p = tmp_path / "s.yaml"
    p.write_text(yaml.safe_dump(doc))
    return load_stack(p)


def test_fixture_loads():
    assert load_stack(FIXTURE)["id"].startswith("5b0c")


@pytest.mark.parametrize("mutate", [
    lambda s: s["networks"].append(dict(s["networks"][1])),
    lambda s: s["vms"][0]["disks"].append({"name": "root", "size_gib": 1}),
    lambda s: s["vms"][0].update(name="x" * 40) or s.update(name="y" * 30),
    lambda s: s["vms"][0]["nics"][0].update(mac="03:00:00:00:00:01"),
])
def test_rejects(tmp_path, mutate):
    with pytest.raises(LeverSchemaError):
        _load(tmp_path, mutate)


def test_domain_override_lifts_name_cap(tmp_path):
    def mutate(s):
        s.update(name="y" * 30)
        s["vms"][0].update(name="x" * 40, domain="short")
    assert _load(tmp_path, mutate)["vms"][0]["domain"] == "short"


def test_edge_style_pinned_mac_allowed(tmp_path):
    _load(tmp_path, lambda s: s["vms"][0]["nics"][0].update(mac="02:00:00:0e:62:a1"))


def test_unknown_kind_and_non_object():
    with pytest.raises(LeverSchemaError):
        validate("volume", {})
    with pytest.raises(LeverSchemaError, match="must be an object"):
        validate("stack", [])


def test_error_message_names_the_field():
    doc = yaml.safe_load(FIXTURE.read_text())
    doc["vms"][0]["memory_mib"] = 64
    with pytest.raises(LeverSchemaError, match=r"vms\.0\.memory_mib"):
        validate("stack", doc)


def test_mark_with_bad_generation_and_broken_xml():
    from rodeo.lever.marks import NS, read_mark, split_owned
    xml = (f"<network><metadata><l:stack xmlns:l='{NS}'><l:id>abc</l:id>"
           "<l:generation>x</l:generation></l:stack></metadata></network>")
    assert read_mark(xml) == {"id": "abc", "name": "", "owner": "", "host": ""}
    assert split_owned({"bad": "<domain"}, "abc") == ([], [("bad", "unmarked")])
