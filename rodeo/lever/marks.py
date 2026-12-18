"""The <lever:stack> metadata mark on domains and networks (docs/13 Metadata).

Ownership rule for lever stacks: an object is ours only if its lever:id equals
the stack id. Unmarked objects and objects of another stack are foreign. This is
stricter than the lab rule in rodeo/engine/libvirt.py, where unmarked is cleanable.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET

NS = "https://lever.example/ns/stack/1"


def read_mark(xml: str) -> dict | None:
    """Return the mark of a domain or network XML, or None if it has none."""
    if not xml:
        return None
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return None
    el = root.find(f"metadata/{{{NS}}}stack")
    if el is None:
        return None

    def text(tag: str) -> str | None:
        found = el.find(f"{{{NS}}}{tag}")
        return (found.text or "").strip() if found is not None else None

    if not text("id"):
        return None
    mark = {k: text(k) or "" for k in ("id", "name", "owner", "host")}
    gen = text("generation")
    if gen:
        try:
            mark["generation"] = int(gen)
        except ValueError:
            pass
    if spec_hash := text("spec-hash"):
        mark["spec_hash"] = spec_hash
    if text("protect") == "true":
        mark["protect"] = True
    return mark


def split_owned(
    xml_by_name: dict[str, str], stack_id: str
) -> tuple[list[str], list[tuple[str, str]]]:
    """Split names into ours and foreign. Foreign reason: "unmarked" or the other id.

    Names with empty XML (object absent) are in neither list.
    """
    owned: list[str] = []
    foreign: list[tuple[str, str]] = []
    for name, xml in xml_by_name.items():
        if not xml:
            continue
        mark = read_mark(xml)
        if mark and mark["id"] == stack_id:
            owned.append(name)
        else:
            foreign.append((name, mark["id"] if mark else "unmarked"))
    return owned, foreign
