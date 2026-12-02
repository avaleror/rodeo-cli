"""Placement registry: where the instances of a deployment_target come from."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Literal


@dataclass(frozen=True)
class Placement:
    name: str
    acquire: Literal["local", "provider", "static"]
    host_target: str  # the --target the host runs
    log_name: str = ""  # host log name; empty when nothing runs on a host
    destroyable: bool = False  # accepted by `rodeo destroy --cloud`


_REGISTRY: dict[str, Placement] = {}


def register_placement(p: Placement, *, replace: bool = False) -> None:
    key = (p.name or "").strip().lower()
    if not key:
        raise ValueError("placement name must be non-empty")
    if key in _REGISTRY and not replace:
        raise ValueError(f"placement '{key}' is already registered (pass replace=True to override)")
    _REGISTRY[key] = p


def placement_for(name: str) -> Placement | None:
    key = (name or "").strip().lower()
    if key not in _REGISTRY:
        from ..plugins import load_plugins

        load_plugins()
    return _REGISTRY.get(key)


def local_placements() -> list[str]:
    """Names of the placements that deploy on the machine rodeo runs on (fleet's lab.target)."""
    return sorted(n for n, p in _REGISTRY.items() if p.acquire == "local")


def remote_placement(
    target: str, *, resume: bool, on_cloud_host: Callable[[str], bool] | None = None
) -> Placement | None:
    """The placement `rodeo up` drives from this machine, or None to deploy locally."""
    p = placement_for(target)
    if p is None or p.acquire == "local" or resume:
        return None
    if p.acquire == "provider":
        if on_cloud_host is None:
            from ..providers.remote_up import on_cloud_host
        if on_cloud_host(target):
            return None
    return p


for _p in (
    Placement("baremetal", "local", "baremetal"),
    Placement("instruqt", "local", "instruqt"),
    Placement("aws", "provider", "aws", "aws-up", True),
    Placement("gcp", "provider", "gcp", "gcp-up", True),
    Placement("remote", "static", "baremetal", "remote-up"),
):
    register_placement(_p)
