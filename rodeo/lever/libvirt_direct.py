"""libvirt-direct backend: thin wrap of LibvirtDriver (docs/16 phase 1 PR 1).

No define/apply here. Transitional Ansible define was dishonest (no VM create,
swallowed errors) and is removed. Real apply lands with the reconciler (D7).
"""
from __future__ import annotations

from rodeo.engine.libvirt import LibvirtDriver

from .errors import LeverError


class LibvirtDirectBackend:
    name = "libvirt-direct"

    def __init__(
        self,
        uri: str = "qemu:///system",
        *,
        driver: LibvirtDriver | None = None,
    ) -> None:
        self._uri = uri
        self._driver = driver

    def _try_lv(self) -> LibvirtDriver | None:
        if self._driver is not None:
            return self._driver
        try:
            self._driver = LibvirtDriver(self._uri)
            self._driver.connect()
            return self._driver
        except Exception:
            return None

    def ensure_live(self) -> None:
        if self._try_lv() is None:
            raise LeverError(
                "libvirt is required "
                "(install libvirt-python / run on a KVM host)"
            )

    def observe_domain_xml(self, vm_name: str) -> str:
        lv = self._try_lv()
        if lv is None:
            return ""
        try:
            return lv.domain_xml(vm_name)
        except Exception:
            return ""
