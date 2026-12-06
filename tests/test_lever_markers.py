"""Q4: lever unmarked = foreign; labs keep legacy cleanable rule."""
from __future__ import annotations

from rodeo.engine.libvirt import names_safe_to_clean
from rodeo.lever.markers import lever_marker, names_safe_to_clean_lever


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


def test_lever_unmarked_is_foreign():
    xml_by_name = {
        "prod1": "<description>rodeo:plan=demo-prod</description>",
        "foreign": "<description>rodeo:plan=other</description>",
        "ghost": "<domain><name>ghost</name></domain>",
    }
    safe, foreign = names_safe_to_clean_lever(
        ["prod1", "foreign", "ghost"], xml_by_name, "demo-prod"
    )
    assert safe == ["prod1"]
    assert ("foreign", "other") in foreign
    assert ("ghost", "unmarked") in foreign


def test_lever_marker_format():
    assert lever_marker("demo-prod") == "rodeo:plan=demo-prod"
