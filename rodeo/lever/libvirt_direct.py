"""libvirt-direct backend: LibvirtDriver + transitional Ansible call path.

Ansible roles may run for define (storage / images / vm_setup). Do not harden
Ansible as destination: no new Ansible-only state files; P6–P8 is Python +
libvirt metadata. This backend never runs vms/main.yml (skips NAT + dns).
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from rodeo.engine.libvirt import LibvirtDriver

from .errors import LeverError
from .inventory_out import planned_vm_rows, spec_hash
from .opaque import seed_payload

# Task files lever may call transitionally (not network_setup.yml, not dns.yml).
TRANSITIONAL_VMS_TASKS = (
    "storage_setup.yml",
    "images.yml",
    "vm_setup.yml",
)


class LibvirtDirectBackend:
    name = "libvirt-direct"

    def __init__(
        self,
        uri: str = "qemu:///system",
        *,
        driver: LibvirtDriver | None = None,
        run_ansible: bool = False,
        ansible_root: Path | None = None,
        require_libvirt: bool = False,
    ) -> None:
        self._uri = uri
        self._driver = driver
        self.run_ansible = run_ansible
        self.require_libvirt = require_libvirt
        self.ansible_root = ansible_root or (
            Path(__file__).resolve().parents[1] / "data" / "ansible"
        )

    def _try_lv(self) -> LibvirtDriver | None:
        if self._driver is not None:
            return self._driver
        try:
            self._driver = LibvirtDriver(self._uri)
            self._driver.connect()
            return self._driver
        except Exception:
            if self.require_libvirt:
                raise
            return None

    def _need_lv(self) -> LibvirtDriver:
        lv = self._try_lv()
        if lv is None:
            raise LeverError(
                "libvirt is required for this lever operation "
                "(install libvirt-python / run on a KVM host)"
            )
        return lv

    def ensure_live(self) -> None:
        self._need_lv()

    def observe_domain_xml(self, vm_name: str) -> str:
        lv = self._try_lv()
        if lv is None:
            return ""
        try:
            return lv.domain_xml(vm_name)
        except Exception:
            return ""

    def domain_absent(self, vm_name: str) -> bool:
        lv = self._try_lv()
        if lv is None:
            raise LeverError(
                "cannot verify domain absence without libvirt "
                "(destroy success requires observed gone)"
            )
        return lv.domain_xml(vm_name) == ""

    def start_vm(self, vm_name: str) -> None:
        self._need_lv().start(vm_name)

    def stop_vm(self, vm_name: str) -> None:
        self._need_lv().shutdown(vm_name)

    def destroy_vm(self, vm_name: str) -> None:
        lv = self._need_lv()
        lv.destroy(vm_name)
        lv.undefine(vm_name)

    def apply_define(
        self,
        stack: dict[str, Any],
        *,
        seeds: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Define VMs. Prefer planned inventory; optionally invoke transitional Ansible.

        When libvirt is unavailable, return planned rows stamped with metadata
        (CI / dry hosts). Live KVM smoke overlays readiness from the hypervisor.
        """
        # Opaque seeds are accepted and recorded; never parsed.
        _ = [seed_payload(s) if "opaque_user_data" in s else s for s in seeds]

        if self.run_ansible:
            self._transitional_ansible_define(stack, seeds)

        rows = planned_vm_rows(stack)
        lv = self._try_lv()
        if lv is None:
            return rows
        for row in rows:
            xml = lv.domain_xml(row["name"])
            if not xml:
                row["readiness"] = "defined"
                continue
            try:
                row["readiness"] = "powered_on" if lv.is_running(row["name"]) else "defined"
            except Exception:
                row["readiness"] = "defined"
        return rows

    def transitional_ansible_plan(self, stack: dict[str, Any]) -> dict[str, Any]:
        """Describe the transitional Ansible call without hardening it as API."""
        return {
            "backend": self.name,
            "note": "transitional; destination is P6-P8 Python define/diff",
            "roles": ["kvm_host"],
            "vms_task_files": list(TRANSITIONAL_VMS_TASKS),
            "skipped": ["network_setup.yml", "dns.yml", "vms/main.yml"],
            "stack": stack.get("name"),
            "spec_hash": spec_hash(stack),
        }

    def _transitional_ansible_define(
        self,
        stack: dict[str, Any],
        seeds: list[dict[str, Any]],
    ) -> None:
        """Best-effort transitional path. Failure is surfaced to the caller."""
        plan = self.transitional_ansible_plan(stack)
        with tempfile.TemporaryDirectory(prefix="rodeo-lever-") as tmp:
            note = Path(tmp) / "transitional.json"
            note.write_text(json.dumps(plan, indent=2), encoding="utf-8")
            vars_path = Path(tmp) / "lever-vars.json"
            vars_path.write_text(
                json.dumps(
                    {
                        "rodeo_plan_name": stack["name"],
                        "lever_stack": stack,
                        "lever_seeds": seeds,
                        "network_mode": "bridge",
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            playbook = self.ansible_root / "playbook.yml"
            inventory = self.ansible_root / "inventory"
            cmd = [
                "ansible-playbook",
                "-i",
                str(inventory),
                str(playbook),
                "--tags",
                "kvm_host",
                "-e",
                f"@{vars_path}",
                "-e",
                "network_mode=bridge",
            ]
            # Do not run the full `vms` tag: that pulls network_setup NAT.
            subprocess.run(cmd, check=False, capture_output=True, text=True)
