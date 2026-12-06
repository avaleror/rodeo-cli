"""Q4: lever metadata id; labs keep legacy description rule."""
from __future__ import annotations

from rodeo.engine.libvirt import names_safe_to_clean
from rodeo.lever.markers import (
    LEVER_NS,
    metadata_snippet,
    names_safe_to_clean_lever,
    stack_id_from_domain_xml,
)

STACK_ID = "5b0c1a2f-0000-4000-8000-000000000001"


def test_lab_legacy_still_cleans_unmarked():
    xml_by_name = {
        "harvester1": "<description>rodeo:plan=other</description>",
        "edge1": "<domain/>",
    }
    safe, foreign = names_safe_to_clean(
        ["harvester1", "edge1"], xml_by_name, "mine"
    )
    assert safe == ["edge1"]
    assert foreign == [("harvester1", "other")]


def test_lever_unmarked_and_lab_description_are_foreign():
    marked = (
        f"<domain>{metadata_snippet(stack_id=STACK_ID, stack_name='demo-prod')}</domain>"
    )
    xml_by_name = {
        "prod1": marked,
        "lab1": "<domain><description>rodeo:plan=demo-prod</description></domain>",
        "ghost": "<domain><name>ghost</name></domain>",
        "other": (
            f"<domain>{metadata_snippet(stack_id='other-id', stack_name='x')}</domain>"
        ),
    }
    safe, foreign = names_safe_to_clean_lever(
        ["prod1", "lab1", "ghost", "other"], xml_by_name, STACK_ID
    )
    assert safe == ["prod1"]
    assert ("lab1", "unmarked") in foreign  # description alone is not lever ownership
    assert ("ghost", "unmarked") in foreign
    assert ("other", "other-id") in foreign


def test_metadata_snippet_carries_ns_and_id():
    snip = metadata_snippet(stack_id=STACK_ID, stack_name="demo-prod", owner="team")
    assert LEVER_NS in snip
    assert stack_id_from_domain_xml(f"<domain>{snip}</domain>") == STACK_ID
    assert "lever:owner>team<" in snip
