"""Read-only view of one libvirt host. Plan needs nothing else."""
from __future__ import annotations

from typing import Protocol

from .errors import LeverError


class Backend(Protocol):
    def domain_names(self) -> list[str]: ...
    def domain_xml(self, name: str, inactive: bool) -> str: ...
    def network_names(self) -> list[str]: ...
    def network_xml(self, name: str, inactive: bool) -> str: ...
    def network_active(self, name: str) -> bool: ...


def _libvirt():
    try:
        import libvirt
    except ImportError as e:
        raise LeverError("lever needs libvirt-python to talk to libvirt: "
                         "pip install libvirt-python") from e
    # Every lookup of an absent object is an expected answer here, and errors reach
    # the caller as exceptions: keep libvirt's default handler off stderr.
    libvirt.registerErrorHandler(lambda _ctx, _err: None, None)
    return libvirt


class LibvirtBackend:
    """Opens the connection with openReadOnly on first use: this class cannot write."""

    def __init__(self, uri: str):
        self.uri = uri
        self._conn = None

    def _c(self):
        if self._conn is None:
            libvirt = _libvirt()
            try:
                self._conn = libvirt.openReadOnly(self.uri)
            except libvirt.libvirtError as e:
                raise LeverError(f"cannot open {self.uri}: {e}") from e
        return self._conn

    def domain_names(self) -> list[str]:
        return sorted(d.name() for d in self._c().listAllDomains())

    def network_names(self) -> list[str]:
        return sorted(n.name() for n in self._c().listAllNetworks())

    def domain_xml(self, name: str, inactive: bool) -> str:
        libvirt = _libvirt()
        try:
            dom = self._c().lookupByName(name)
        except libvirt.libvirtError as e:
            if e.get_error_code() == libvirt.VIR_ERR_NO_DOMAIN:
                return ""
            raise LeverError(f"domain {name}: {e}") from e
        return dom.XMLDesc(libvirt.VIR_DOMAIN_XML_INACTIVE if inactive else 0)

    def network_xml(self, name: str, inactive: bool) -> str:
        libvirt = _libvirt()
        try:
            net = self._c().networkLookupByName(name)
        except libvirt.libvirtError as e:
            if e.get_error_code() == libvirt.VIR_ERR_NO_NETWORK:
                return ""
            raise LeverError(f"network {name}: {e}") from e
        if not inactive:
            return net.XMLDesc(0)
        try:
            return net.XMLDesc(libvirt.VIR_NETWORK_XML_INACTIVE)
        except libvirt.libvirtError as e:
            # Drivers without the flag (libvirt's test driver) keep no separate
            # inactive network config: the plain XML is the config.
            if e.get_error_code() != libvirt.VIR_ERR_INVALID_ARG:
                raise
            return net.XMLDesc(0)

    def network_active(self, name: str) -> bool:
        libvirt = _libvirt()
        try:
            return bool(self._c().networkLookupByName(name).isActive())
        except libvirt.libvirtError as e:
            if e.get_error_code() == libvirt.VIR_ERR_NO_NETWORK:
                return False
            raise LeverError(f"network {name}: {e}") from e
