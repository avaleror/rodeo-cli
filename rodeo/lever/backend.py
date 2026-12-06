"""Thin backend protocol for Option A (decision 3).

libvirt-direct wraps ``rodeo.engine.libvirt.LibvirtDriver`` in place.
Apply/destroy verbs wait for docs/16 D7 (phase 4 reconciler). This protocol
stays so phase 1 PR 3 can plug a read-only plan backend without reshaping the
package.
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class LeverBackend(Protocol):
    """Minimal ops. Keep small; grow with the reconciler, not Ansible."""

    name: str

    def ensure_live(self) -> None:
        """Raise when the hypervisor is unreachable."""
        ...

    def observe_domain_xml(self, vm_name: str) -> str:
        """Domain XML or empty string when missing."""
        ...
