"""Read-write view of one libvirt host: what apply and destroy need, nothing more.

Facts checked on a real host (libvirt 11.4, 2026-12-10, rodeo-bm-tests/lever-phase3):
setMetadata changes only <metadata> and never redefines (no DEFINED event); on a
running domain AFFECT_CONFIG alone leaves the live mark stale, so marks go with
LIVE|CONFIG there. libvirt refuses a define that reuses a known UUID under another
name, or a known name with another UUID.
"""
from __future__ import annotations

import os

from .backend import _libvirt
from .errors import LeverError
from .marks import NS

KEY = "lever"


def mark_element(stack: dict, spec_hash: str, generation: int, protect: bool = False) -> str:
    """The <lever:stack> element as setMetadata takes it: no prefix, no xmlns.
    *protect* adds <protect>true</protect>: destroy and apply refuse to remove the object."""
    from xml.sax.saxutils import escape

    fields = [(k, stack[k]) for k in ("id", "name", "owner", "host")]
    fields += [("generation", generation), ("spec-hash", spec_hash)]
    if protect:
        fields.append(("protect", "true"))
    return "<stack>" + "".join(f"<{k}>{escape(str(v))}</{k}>" for k, v in fields) + "</stack>"


class LibvirtWriter:
    """Opens a read-write connection on first use."""

    def __init__(self, uri: str):
        self.uri = uri
        self._conn = None

    def _c(self):
        if self._conn is None:
            libvirt = _libvirt()
            try:
                self._conn = libvirt.open(self.uri)
            except libvirt.libvirtError as e:
                raise LeverError(f"cannot open {self.uri}: {e}") from e
        return self._conn

    def prepare_domain_xml(self, xml: str) -> str:
        """Hook for drivers that need the XML adapted (the test driver's domain type)."""
        return xml

    def _call(self, what: str, fn, *args):
        libvirt = _libvirt()
        try:
            return fn(*args)
        except libvirt.libvirtError as e:
            raise LeverError(f"{what}: {e.get_error_message()}") from e

    # ---- domains

    def define_domain(self, xml: str) -> None:
        self._call("define domain", self._c().defineXML, self.prepare_domain_xml(xml))

    def _dom(self, name: str):
        return self._call(f"domain {name}", self._c().lookupByName, name)

    def mark_domain(self, name: str, element: str) -> None:
        libvirt = _libvirt()
        dom = self._dom(name)
        flags = libvirt.VIR_DOMAIN_AFFECT_CONFIG
        if dom.isActive():
            flags |= libvirt.VIR_DOMAIN_AFFECT_LIVE
        self._call(f"mark domain {name}", dom.setMetadata,
                   libvirt.VIR_DOMAIN_METADATA_ELEMENT, element, KEY, NS, flags)

    def domain_active(self, name: str) -> bool:
        return bool(self._dom(name).isActive())

    def start_domain(self, name: str) -> None:
        dom = self._dom(name)
        if not dom.isActive():
            self._call(f"start domain {name}", dom.create)

    def set_domain_autostart(self, name: str, on: bool) -> None:
        self._call(f"autostart domain {name}", self._dom(name).setAutostart, int(on))

    def remove_domain(self, name: str) -> None:
        libvirt = _libvirt()
        dom = self._dom(name)
        if dom.isActive():
            self._call(f"stop domain {name}", dom.destroy)
        flags = getattr(libvirt, "VIR_DOMAIN_UNDEFINE_NVRAM", 0)
        try:
            dom.undefineFlags(flags)
        except libvirt.libvirtError:
            self._call(f"undefine domain {name}", dom.undefine)

    # ---- networks

    def define_network(self, xml: str) -> None:
        self._call("define network", self._c().networkDefineXML, xml)

    def _net(self, name: str):
        return self._call(f"network {name}", self._c().networkLookupByName, name)

    def mark_network(self, name: str, element: str) -> None:
        libvirt = _libvirt()
        net = self._net(name)
        flags = libvirt.VIR_NETWORK_UPDATE_AFFECT_CONFIG
        if net.isActive():
            flags |= libvirt.VIR_NETWORK_UPDATE_AFFECT_LIVE
        self._call(f"mark network {name}", net.setMetadata,
                   libvirt.VIR_NETWORK_METADATA_ELEMENT, element, KEY, NS, flags)

    def network_active(self, name: str) -> bool:
        return bool(self._net(name).isActive())

    def start_network(self, name: str) -> None:
        net = self._net(name)
        if not net.isActive():
            self._call(f"start network {name}", net.create)
        self._call(f"autostart network {name}", net.setAutostart, 1)

    def remove_network(self, name: str) -> None:
        net = self._net(name)
        if net.isActive():
            self._call(f"stop network {name}", net.destroy)
        self._call(f"undefine network {name}", net.undefine)

    # ---- storage

    def ensure_pool(self, name: str, path: str) -> None:
        libvirt = _libvirt()
        try:
            pool = self._c().storagePoolLookupByName(name)
        except libvirt.libvirtError:
            xml = (f"<pool type='dir'><name>{name}</name>"
                   f"<target><path>{path}</path></target></pool>")
            pool = self._call(f"define pool {name}", self._c().storagePoolDefineXML, xml, 0)
        local = self.uri.split("://", 1)[-1].startswith("/")  # qemu:///system, not qemu+ssh://h/
        if local and pool.isActive() and not os.path.isdir(path):
            # Running, but a mount went over /var/lib/lever since it started (kvm_host's bind
            # mount on a host lever used before): stop it, so the build below makes the dir.
            self._call(f"stop pool {name}", pool.destroy)
        if not pool.isActive():
            # Build on every start, not only on define: the directory can be gone while the
            # pool stays defined (a mount put over /var/lib/lever, #402). Building a dir pool
            # whose directory exists changes nothing.
            self._call(f"build pool {name}", pool.build, 0)
            self._call(f"start pool {name}", pool.create, 0)
        self._call(f"autostart pool {name}", pool.setAutostart, 1)

    def _pool(self, name: str):
        return self._call(f"pool {name}", self._c().storagePoolLookupByName, name)

    def volume_names(self, pool: str) -> list[str]:
        p = self._pool(pool)
        self._call(f"refresh pool {pool}", p.refresh, 0)
        return sorted(self._call(f"list volumes in {pool}", p.listVolumes))

    def create_volume(self, pool: str, name: str, size_gib: int,
                      backing: str | None = None, backing_format: str = "qcow2") -> None:
        parts = [f"<volume><name>{name}</name>",
                 f"<capacity unit='GiB'>{int(size_gib)}</capacity>",
                 "<target><format type='qcow2'/></target>"]
        if backing:
            parts.append(f"<backingStore><path>{backing}</path>"
                         f"<format type='{backing_format}'/></backingStore>")
        parts.append("</volume>")
        self._call(f"create volume {name}", self._pool(pool).createXML, "".join(parts), 0)

    def volume_capacity(self, pool: str, name: str) -> int:
        """Capacity of the volume in bytes."""
        vol = self._call(f"volume {name}", self._pool(pool).storageVolLookupByName, name)
        return int(self._call(f"info volume {name}", vol.info)[1])

    def delete_volume(self, pool: str, name: str) -> None:
        vol = self._call(f"volume {name}", self._pool(pool).storageVolLookupByName, name)
        self._call(f"delete volume {name}", vol.delete, 0)
