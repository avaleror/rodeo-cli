"""Ownership markers for lever stacks (Q4).

Labs keep ``rodeo.engine.libvirt.names_safe_to_clean`` (unmarked = legacy cleanable).
Lever stacks use ``names_safe_to_clean_lever``: unmarked = foreign, never destroyed.
"""
from __future__ import annotations

from rodeo.engine.libvirt import PLAN_MARKER_PREFIX, plan_from_domain_xml

# Lever-owned stamp in domain description (compatible with existing plan marker).
# P6 will move ownership into libvirt <metadata>; description stays for A.
LEVER_MARKER_PREFIX = PLAN_MARKER_PREFIX  # "rodeo:plan="


def lever_marker(stack_name: str) -> str:
    return f"{LEVER_MARKER_PREFIX}{stack_name}"


def owner_from_xml(xml: str) -> str | None:
    return plan_from_domain_xml(xml or "")


def names_safe_to_clean_lever(
    planned: list[str],
    xml_by_name: dict[str, str],
    stack: str,
) -> tuple[list[str], list[tuple[str, str]]]:
    """Split planned names into destroyable (this stack) and foreign.

    Unmarked domains are foreign for lever stacks (never destroyed).
    Domains stamped for another plan/stack are foreign.
    Only domains stamped for *stack* are safe.
    """
    safe: list[str] = []
    foreign: list[tuple[str, str]] = []
    for name in planned:
        owner = owner_from_xml(xml_by_name.get(name, ""))
        if owner is None:
            foreign.append((name, "unmarked"))
        elif owner != stack:
            foreign.append((name, owner))
        else:
            safe.append(name)
    return safe, foreign
