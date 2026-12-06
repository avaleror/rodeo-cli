"""Thin backend protocol for Option A (decision 3).

libvirt-direct is the only backend now. SVMM may implement the same ops later.
Destination API is P6–P8 (render XML, stamp metadata, diff, define/start).
Ansible is transitional behind LibvirtDirectBackend, not the durable contract.
"""
from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class LeverBackend(Protocol):
    """Operations today's lever path needs. Keep this small."""

    name: str

    def ensure_live(self) -> None:
        """Raise when the hypervisor is unreachable (destroy/start/stop need it)."""
        ...

    def observe_domain_xml(self, vm_name: str) -> str:
        """Domain XML or empty string when missing."""
        ...

    def domain_absent(self, vm_name: str) -> bool:
        """True when the domain is not present (destroy success check)."""
        ...

    def start_vm(self, vm_name: str) -> None:
        ...

    def stop_vm(self, vm_name: str) -> None:
        ...

    def destroy_vm(self, vm_name: str) -> None:
        """Hard power-off + undefine. Caller enforces ownership first."""
        ...

    def apply_define(
        self,
        stack: dict[str, Any],
        *,
        seeds: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Define/update VMs for *stack*. Return observed VM inventory rows.

        Transitional backends may call Ansible roles. New behaviour must land
        on the Python / libvirt metadata path (P6–P8), not new Ansible APIs.
        """
        ...
