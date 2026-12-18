"""Acquire and release a deployment's hosts: one place for `rodeo up` and the fleet."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .. import registration
from ..config import ConfigError
from ..providers.base import PROTECT_HINT, DeprovisionResult, ProvisionedHost, ProvisionSpec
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


def release(
    dep: Deployment,
    *,
    get_provider_fn: Callable[[str], Any] | None = None,
    ssh_run: Callable[[ProvisionedHost, list[str]], int] | None = None,
    warn: Callable[[str], None] | None = None,
) -> list[DeprovisionResult]:
    known = dep.store.load()
    spec = ProvisionSpec(
        workshop=dep.name, host_ids=dep.host_ids, ssh_user=dep.ssh_user,
        identity_file=dep.identity_file, wait_ssh=False,
        known_instance_ids=[h.provider_id for h in known if h.provider_id],
    )
    provider = (get_provider_fn or get_provider)(str(dep.provider_cfg["type"]))
    if dep.provider_cfg.get(registration.PROVIDER_FLAG):
        # Free the SCC subscription before the host goes (#417). Best effort: a host
        # that cannot be reached is still terminated, with a warning. A protected host
        # stays, so it keeps its registration too.
        read = getattr(provider, "protected_host_ids", None)
        try:
            keep = read(spec, dep.provider_cfg) if read else set()
        except Exception:  # noqa: BLE001 - deprovision still refuses a protected host
            keep = set()
        hosts = [h for h in known
                 if h.id in dep.host_ids and h.id not in keep and (h.ssh or h.public_ip)]
        for line in registration.remote_deregister(hosts, ssh_run or _ssh_runner(dep)):
            (warn or _warn)(line)
    results = provider.deprovision(spec, dep.provider_cfg)
    if dep.forget_on_release:
        # A protected host was refused and is still there: keep its record.
        kept = {r.id for r in results if not r.ok and r.error == PROTECT_HINT}
        left = [h for h in dep.host_ids if h not in kept]
        if left or not dep.host_ids:
            dep.store.forget(left)
    return results


def _warn(line: str) -> None:
    import click

    click.echo(f"warning: {line}", err=True)


def _ssh_runner(dep: Deployment) -> Callable[[ProvisionedHost, list[str]], int]:
    """Run a command in the lab directory on a host (as root), returning its exit code."""
    import shlex

    from ..fleet.inventory import FleetHost, FleetInventory
    from ..fleet.ssh_exec import run_remote
    from ..providers.remote_up import DEFAULT_LAB_DIR

    lab_dir = str(dep.provider_cfg.get("lab_dir") or DEFAULT_LAB_DIR)
    inv = FleetInventory(name=dep.name, lab_dir=lab_dir, hosts=[],
                         defaults={"ssh_user": dep.ssh_user, "identity_file": dep.identity_file})

    def run(host: ProvisionedHost, argv: list[str]) -> int:
        if argv[:1] == ["sudo"]:
            argv = argv[1:]  # run_remote already runs as root
        cmd = f"cd {shlex.quote(lab_dir)} && {shlex.join(argv)}"
        fh = FleetHost(id=host.id, ssh=host.ssh or host.public_ip, public_ip=host.public_ip)
        return run_remote(inv, fh, ["bash", "-c", cmd], timeout=120.0).rc

    return run
