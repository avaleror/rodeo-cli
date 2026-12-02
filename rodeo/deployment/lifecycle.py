"""Acquire and release a deployment's hosts: one place for `rodeo up` and the fleet."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from ..config import ConfigError
from ..providers.base import DeprovisionResult, ProvisionedHost, ProvisionSpec
from ..providers.registry import get_provider
from .stores import RecordStore


@dataclass
class Deployment:
    name: str
    host_ids: list[str]
    ssh_user: str
    identity_file: str
    provider_cfg: dict[str, Any]
    store: RecordStore
    extra_labels: dict[str, str] = field(default_factory=dict)
    wait_ssh: bool = True
    forget_on_release: bool = True
    require_hosts: bool = True  # fleet tolerates an empty answer, as it always has


def acquire(dep: Deployment, *, get_provider_fn: Callable[[str], Any] | None = None) -> list[ProvisionedHost]:
    spec = ProvisionSpec(
        workshop=dep.name, host_ids=dep.host_ids, ssh_user=dep.ssh_user,
        identity_file=dep.identity_file, extra_labels=dep.extra_labels, wait_ssh=dep.wait_ssh,
    )
    kind = str(dep.provider_cfg["type"])
    hosts = (get_provider_fn or get_provider)(kind).provision(spec, dep.provider_cfg)
    if not hosts and dep.require_hosts:
        raise ConfigError(f"{kind} provision returned no hosts")
    dep.store.save(hosts)
    return hosts


def release(dep: Deployment, *, get_provider_fn: Callable[[str], Any] | None = None) -> list[DeprovisionResult]:
    spec = ProvisionSpec(
        workshop=dep.name, host_ids=dep.host_ids, ssh_user=dep.ssh_user,
        identity_file=dep.identity_file, wait_ssh=False,
        known_instance_ids=[h.provider_id for h in dep.store.load() if h.provider_id],
    )
    results = (get_provider_fn or get_provider)(str(dep.provider_cfg["type"])).deprovision(spec, dep.provider_cfg)
    if dep.forget_on_release:
        dep.store.forget(dep.host_ids)
    return results
