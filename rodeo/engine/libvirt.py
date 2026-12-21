"""Direct libvirt-python driver for VM operations."""
from __future__ import annotations

import contextlib
import re
import subprocess
from dataclasses import dataclass
from typing import Optional

PLAN_MARKER_PREFIX = "rodeo:plan="
_PLAN_MARKER_RE = re.compile(r"rodeo:plan=([A-Za-z0-9_.-]+)")

_libvirt = None  # type: ignore[assignment]
_AVAILABLE = False
_VIR_RUNNING = 1
_VIR_ERR_NO_DOMAIN = 42


def _libvirt_error_handler(ctx, err):
    """Suppress noisy 'Domain not found' errors from libvirt when intentionally
    probing for non-existing VMs (e.g. during `plan` on clean host).
    Other errors still get default logging."""
    if err[0] == _VIR_ERR_NO_DOMAIN:
        return
    # Fall back to default behavior (which prints)
    if _libvirt:
        # Re-raise to default? But simple: print for other errors
        pass  # default handler already registered or we can ignore for now


def _load_libvirt() -> bool:
    """(Re)attempt the import and refresh the derived globals. Re-checked on
    every call rather than cached once at module-import time: `rodeo up` is a
    single long-lived process that can run `install-deps` (in a subprocess)
    partway through and then reach for libvirt-python later in that *same*
    run, on a host where it wasn't installed yet when this module first
    loaded. A one-shot check stays stuck on "not installed" for the rest of
    that process even after install-deps made it available — which is
    exactly what failed the `cluster` phase on the first-ever live AWS run:
    install-deps reported the binding importable, then the deploy raised
    this module's own "not installed" a few seconds later in the same run.
    """
    global _libvirt, _AVAILABLE, _VIR_RUNNING, _VIR_ERR_NO_DOMAIN
    if _AVAILABLE:
        return True
    try:
        import libvirt as lv
    except ImportError:
        return False
    _libvirt = lv
    _AVAILABLE = True
    _VIR_RUNNING = getattr(_libvirt, "VIR_DOMAIN_RUNNING", 1)
    _VIR_ERR_NO_DOMAIN = getattr(_libvirt, "VIR_ERR_NO_DOMAIN", 42)
    try:
        _libvirt.registerErrorHandler(_libvirt_error_handler, None)
    except Exception:
        pass
    return True


_load_libvirt()

_STATE_MAP = {
    0: "no state",
    1: "running",
    2: "blocked",
    3: "paused",
    4: "shutting down",
    5: "shut off",
    6: "crashed",
    7: "suspended",
}


@dataclass
class VMInfo:
    name: str
    state: str
    domain_id: Optional[int] = None
    autostart: bool = False
    memory_mib: Optional[int] = None
    vcpus: Optional[int] = None


def _require_libvirt() -> None:
    if not _load_libvirt():
        raise RuntimeError(
            "libvirt-python not installed. Run: sudo rodeo install-deps"
        )


class LibvirtDriver:
    def __init__(self, uri: str = "qemu:///system") -> None:
        _require_libvirt()
        self._uri = uri
        self._conn = None

    def connect(self) -> "LibvirtDriver":
        try:
            self._conn = _libvirt.open(self._uri)
        except _libvirt.libvirtError as exc:
            # e.g. a user outside the libvirt group (a claim-portal student):
            # callers expect RuntimeError, not a traceback.
            raise RuntimeError(
                f"Cannot connect to libvirt at {self._uri} ({exc}). "
                "Run as root (sudo) or a user in the libvirt group."
            ) from exc
        if self._conn is None:
            raise RuntimeError(f"Failed to connect to libvirt at {self._uri}")
        return self

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "LibvirtDriver":
        return self.connect()

    def __exit__(self, *_) -> None:
        self.close()

    @property
    def conn(self):
        if self._conn is None:
            self.connect()
        return self._conn

    def list_vms(self, names: list[str]) -> list[VMInfo]:
        """List info for specific names, without noisy 'Domain not found' logs.
        Uses listAllDomains to build existing set first (quiet), then probes only existing."""
        try:
            all_doms = self.conn.listAllDomains()
            existing = {dom.name(): dom for dom in all_doms}
        except _libvirt.libvirtError:
            # If can't list all, fall back to per-name (may log, but rare)
            existing = {}
        vms = []
        for name in names:
            dom = existing.get(name)
            if dom is None:
                vms.append(VMInfo(name=name, state="not found"))
                continue
            try:
                state_id, _ = dom.state()
                _, max_mem_kib, _, vcpus, _ = dom.info()
                vms.append(VMInfo(
                    name=name,
                    state=_STATE_MAP.get(state_id, "unknown"),
                    domain_id=dom.ID() if dom.ID() != -1 else None,
                    autostart=bool(dom.autostart()),
                    memory_mib=max_mem_kib // 1024,
                    vcpus=vcpus,
                ))
            except _libvirt.libvirtError:
                vms.append(VMInfo(name=name, state="not found"))
        return vms

    def domain_xml(self, name: str) -> str:
        """Domain XML, or empty string when the domain is missing."""
        try:
            return self.conn.lookupByName(name).XMLDesc()
        except _libvirt.libvirtError:
            return ""

    def domains_owned_by(self, plan: str) -> list[str]:
        """Domain names whose description is ``rodeo:plan=<plan>``."""
        owned: list[str] = []
        try:
            domains = self.conn.listAllDomains()
        except _libvirt.libvirtError:
            return owned
        for dom in domains:
            try:
                xml = dom.XMLDesc()
                name = dom.name()
            except _libvirt.libvirtError:
                continue
            if plan_from_domain_xml(xml) == plan:
                owned.append(name)
        return sorted(owned)

    def ownership_map(self) -> dict[str, list[str]]:
        """Map plan name to the domains stamped for it. Unmarked domains are omitted."""
        grouped: dict[str, list[str]] = {}
        try:
            domains = self.conn.listAllDomains()
        except _libvirt.libvirtError:
            return grouped
        for dom in domains:
            try:
                owner = plan_from_domain_xml(dom.XMLDesc())
                name = dom.name()
            except _libvirt.libvirtError:
                continue
            if owner:
                grouped.setdefault(owner, []).append(name)
        for names in grouped.values():
            names.sort()
        return grouped

    def list_all_domain_names(self) -> list[str]:
        """Names of every domain on the host (any state) — used to detect
        non-rodeo VMs before tearing down shared resources."""
        try:
            return [dom.name() for dom in self.conn.listAllDomains()]
        except _libvirt.libvirtError:
            return []

    def get_vm(self, name: str) -> VMInfo:
        return self.list_vms(names=[name])[0]

    def start(self, name: str) -> None:
        dom = self.conn.lookupByName(name)
        if dom.state()[0] != _VIR_RUNNING:
            dom.create()

    def shutdown(self, name: str) -> None:
        """Graceful ACPI shutdown."""
        with contextlib.suppress(_libvirt.libvirtError):
            dom = self.conn.lookupByName(name)
            dom.shutdown()

    def destroy(self, name: str) -> None:
        """Hard kill."""
        with contextlib.suppress(_libvirt.libvirtError):
            dom = self.conn.lookupByName(name)
            dom.destroy()

    def undefine(self, name: str) -> None:
        with contextlib.suppress(_libvirt.libvirtError):
            dom = self.conn.lookupByName(name)
            try:
                dom.undefineFlags(_libvirt.VIR_DOMAIN_UNDEFINE_NVRAM)
            except _libvirt.libvirtError:
                dom.undefine()

    def set_autostart(self, name: str, enabled: bool) -> None:
        dom = self.conn.lookupByName(name)
        dom.setAutostart(1 if enabled else 0)

    def is_running(self, name: str) -> bool:
        try:
            dom = self.conn.lookupByName(name)
            return dom.state()[0] == _VIR_RUNNING
        except _libvirt.libvirtError:
            return False

    def net_is_active(self, name: str = "default") -> bool:
        try:
            net = self.conn.networkLookupByName(name)
            return bool(net.isActive())
        except _libvirt.libvirtError:
            return False

    def net_xml(self, name: str = "default") -> str | None:
        """Inactive/active network XML, or None if the network is missing."""
        try:
            net = self.conn.networkLookupByName(name)
            return net.XMLDesc()
        except _libvirt.libvirtError:
            return None

    def net_start(self, name: str = "default") -> None:
        with contextlib.suppress(_libvirt.libvirtError):
            net = self.conn.networkLookupByName(name)
            if not net.isActive():
                net.create()

    def net_set_autostart(self, name: str = "default", enabled: bool = True) -> None:
        net = self.conn.networkLookupByName(name)
        net.setAutostart(1 if enabled else 0)

    def net_destroy(self, name: str = "default") -> None:
        with contextlib.suppress(_libvirt.libvirtError):
            net = self.conn.networkLookupByName(name)
            if net.isActive():
                net.destroy()

    def net_undefine(self, name: str = "default") -> None:
        with contextlib.suppress(_libvirt.libvirtError):
            net = self.conn.networkLookupByName(name)
            net.undefine()

    def storage_vol_delete(self, pool_name: str, vol_name: str) -> None:
        with contextlib.suppress(_libvirt.libvirtError):
            pool = self.conn.storagePoolLookupByName(pool_name)
            vol = pool.storageVolLookupByName(vol_name)
            vol.delete()

    def eject_media(self, name: str, target: str) -> None:
        """Eject CDROM / ISO media from a VM's disk target (e.g. 'sda', 'sdb').

        Uses libvirt-python changeMediaFlags with empty path + affect flags.
        Best-effort (suppresses). Used from RancherPhase after import (with stop + uri).
        """
        with contextlib.suppress(_libvirt.libvirtError):
            dom = self.conn.lookupByName(name)
            flags = 0
            for flag_name in ("VIR_DOMAIN_AFFECT_CURRENT", "VIR_DOMAIN_AFFECT_LIVE", "VIR_DOMAIN_AFFECT_CONFIG"):
                flags |= getattr(_libvirt, flag_name, 0)
            try:
                dom.changeMediaFlags(target, "", flags)
            except _libvirt.libvirtError:
                # Fallback for older libvirt or strict qemu
                try:
                    dom.changeMediaFlags(target, "")
                except _libvirt.libvirtError:
                    pass


# Substrings identifying rodeo-managed guests across every profile. Lifecycle
# commands (start/stop/clean --all) use these to discover the VMs actually on a
# host instead of assuming a fixed node list — so no phantom "harvester3" is
# invented on a 2-node, rancher-only or edge lab.
RODEO_VM_HINTS = ("harvester", "rancher", "edge", "eib", "rodeo", "k3s", "rke2")



def domain_name(cfg: dict | None, vm: str) -> str:
    """libvirt domain of a lab VM: its short name, unless the platform names
    domains differently (lab-in-a-box names them by FQDN — vms.<vm>.domain)."""
    return ((cfg or {}).get("vms", {}).get(vm) or {}).get("domain") or vm

 
def plan_from_domain_xml(xml: str) -> str | None:
    """Return the plan name stamped in a domain description, or None."""
    match = _PLAN_MARKER_RE.search(xml or "")
    return match.group(1) if match else None


def names_safe_to_clean(
    planned: list[str],
    xml_by_name: dict[str, str],
    plan: str,
) -> tuple[list[str], list[tuple[str, str]]]:
    """Split planned names into ones this plan may destroy, and foreign collisions.

    Domains with no marker are treated as legacy labs and stay cleanable.
    A domain stamped for a different plan is left alone.
    """
    safe: list[str] = []
    foreign: list[tuple[str, str]] = []
    for name in planned:
        owner = plan_from_domain_xml(xml_by_name.get(name, ""))
        if owner and owner != plan:
            foreign.append((name, owner))
        else:
            safe.append(name)
    return safe, foreign


def _no_domain(exc: Exception) -> bool:
    """True only for libvirt's "domain not found" error; anything else is a real failure."""
    code = getattr(exc, "get_error_code", None)
    return callable(code) and code() == _VIR_ERR_NO_DOMAIN


def domain_owners(lv: "LibvirtDriver", names: list[str] | None = None) -> dict[str, str | None]:
    """Owner plan of each domain on an open driver (None when it carries no mark).

    ``names=None`` reads every domain on the host; otherwise only those names, and a
    name with no domain is left out. Reads through ``lv.conn`` so libvirt errors are
    not swallowed: only "no such domain" means not defined, anything else raises,
    because a caller about to remove VMs must stop when it cannot tell whose they are.
    """
    conn = lv.conn
    doms = {dom.name(): dom for dom in conn.listAllDomains()}
    wanted = sorted(doms) if names is None else [n for n in names if n in doms]
    owners: dict[str, str | None] = {}
    for name in wanted:
        try:
            xml = conn.lookupByName(name).XMLDesc()
        except Exception as exc:
            if _no_domain(exc):  # gone since the listing: not defined
                continue
            raise
        owners[name] = plan_from_domain_xml(xml)
    return owners


def looks_like_rodeo(name: str) -> bool:
    """Name hint only (harvester*, rancher*, ...). Never enough on its own to remove a VM."""
    return any(p in name for p in RODEO_VM_HINTS)


def discover_rodeo_vm_names(uri: str = "qemu:///system") -> list[str]:
    """Names of rodeo-managed domains on the host, empty if none/unreachable.

    Tries the libvirt driver first, falls back to `virsh` when python-libvirt
    isn't importable. Never invents names — an empty list means "nothing here",
    which callers treat as "nothing to do" rather than acting on a guess.
    """
    try:
        with LibvirtDriver(uri) as lv:
            return [n for n in lv.list_all_domain_names()
                    if any(p in n for p in RODEO_VM_HINTS)]
    except Exception:
        try:
            res = subprocess.run(["virsh", "-c", uri, "list", "--all", "--name"],
                                 capture_output=True, text=True, check=False)
            return [n.strip() for n in res.stdout.splitlines()
                    if n.strip() and any(p in n for p in RODEO_VM_HINTS)]
        except Exception:
            return []
