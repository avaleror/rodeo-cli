"""Ownership marks for lever stacks (Q4 + docs/13 metadata).

Labs keep ``rodeo.engine.libvirt.names_safe_to_clean`` (description
``rodeo:plan=``, unmarked = legacy cleanable).

Lever owns a domain only when ``<metadata><lever:stack>`` carries a matching
``lever:id``. Unmarked and lab-description-only domains are foreign.
"""
from __future__ import annotations

import re

# Placeholder NS until Q10 / rodeocli.com settle (docs/13).
LEVER_NS = "https://lever.example/ns/stack/1"

_LEVER_ID_RE = re.compile(
    r"<lever:id(?:\s[^>]*)?>\s*([^<\s]+)\s*</lever:id>",
    re.IGNORECASE,
)


def metadata_snippet(
    *,
    stack_id: str,
    stack_name: str,
    owner: str = "",
    host: str = "",
) -> str:
    """Static ``<metadata>`` fragment for rendered XML (no live-only fields)."""
    parts = [
        "<metadata>",
        f'<lever:stack xmlns:lever="{LEVER_NS}">',
        f"<lever:id>{_xml_text(stack_id)}</lever:id>",
        f"<lever:name>{_xml_text(stack_name)}</lever:name>",
    ]
    if owner:
        parts.append(f"<lever:owner>{_xml_text(owner)}</lever:owner>")
    if host:
        parts.append(f"<lever:host>{_xml_text(host)}</lever:host>")
    parts.extend(["</lever:stack>", "</metadata>"])
    return "".join(parts)


def _xml_text(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def stack_id_from_domain_xml(xml: str) -> str | None:
    """Return lever stack id from domain XML metadata, or None if unmarked."""
    if not xml:
        return None
    match = _LEVER_ID_RE.search(xml)
    if not match:
        return None
    return match.group(1).strip() or None


def names_safe_to_clean_lever(
    planned: list[str],
    xml_by_name: dict[str, str],
    stack_id: str,
) -> tuple[list[str], list[tuple[str, str]]]:
    """Split planned names into destroyable (this stack id) and foreign.

    Unmarked domains are foreign. Lab ``rodeo:plan=`` description marks do
    **not** grant lever ownership (avoids destroying a lab with the same name).
    Only ``lever:id`` match is safe.
    """
    safe: list[str] = []
    foreign: list[tuple[str, str]] = []
    for name in planned:
        owner_id = stack_id_from_domain_xml(xml_by_name.get(name, ""))
        if owner_id is None:
            foreign.append((name, "unmarked"))
        elif owner_id != stack_id:
            foreign.append((name, owner_id))
        else:
            safe.append(name)
    return safe, foreign
