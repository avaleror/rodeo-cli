"""Read-only view of one libvirt host. Plan needs nothing else."""
from __future__ import annotations

import ipaddress
import json
import subprocess
from typing import Protocol
from urllib.parse import urlsplit

from .errors import LeverError


class Backend(Protocol):
    def domain_names(self) -> list[str]: ...
    def domain_xml(self, name: str, inactive: bool) -> str: ...
    def network_names(self) -> list[str]: ...
    def network_xml(self, name: str, inactive: bool) -> str: ...
    def network_active(self, name: str) -> bool: ...
    # Optional: plan reads it with getattr, so backends without it still work.
    # def host_addresses(self) -> list[tuple[str, str]]: ...


def _libvirt():
    try:
        import libvirt
    except ImportError as e:
        raise LeverError("lever needs libvirt-python to talk to libvirt: "
                         "pip install libvirt-python") from e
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

    def host_addresses(self) -> list[tuple[str, str]]:
        """(ifname, "addr/prefix") of every IPv4 address on the host, loopback left out.

        Any failure reads as no addresses: plan never fails on this. A remote URI
        (qemu+ssh://host/...) reads nothing: `ip` here would show this machine, not the host."""
        if urlsplit(self.uri).netloc:
            return []
        try:
            res = subprocess.run(["ip", "-j", "-4", "addr", "show"],
                                 capture_output=True, text=True, timeout=10)
            if res.returncode != 0:
                return []
            out = []
            for link in json.loads(res.stdout):
                for a in link.get("addr_info", []):
                    if a.get("family") != "inet":
                        continue
                    addr = f"{a['local']}/{a['prefixlen']}"
                    if not ipaddress.ip_interface(addr).is_loopback:
                        out.append((link["ifname"], addr))
            return out
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError,
                AttributeError):
            return []
