"""Record stores: where acquired hosts are remembered, in today's files unchanged."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

import yaml

from ..providers.base import SINGLE_HOST_ID, ProvisionedHost


class RecordStore(Protocol):
    def load(self) -> list[ProvisionedHost]: ...
    def save(self, hosts: list[ProvisionedHost]) -> None: ...
    def forget(self, ids: list[str]) -> None: ...


class SingleHostStore:
    """``~/.rodeo/state/<plan>-aws-host.yaml`` (one host, id ``primary``)."""

    def __init__(self, plan_name: str):
        self.plan = plan_name

    def load(self) -> list[ProvisionedHost]:
        from ..providers.remote_up import load_aws_host_state

        saved = load_aws_host_state(self.plan)
        if not saved:
            return []
        ip = str(saved.get("public_ip") or "")
        return [ProvisionedHost(
            id=str(saved.get("host_id") or SINGLE_HOST_ID),
            ssh=str(saved.get("ssh") or ip),
            public_ip=ip,
            labels=dict(saved.get("labels") or {}),
            provider_id=saved.get("provider_id"),
        )]

    def save(self, hosts: list[ProvisionedHost]) -> None:
        from ..providers.remote_up import save_aws_host_state

        save_aws_host_state(self.plan, hosts[0])

    def forget(self, ids: list[str]) -> None:
        from ..providers.remote_up import clear_aws_host_state

        clear_aws_host_state(self.plan)


class WorkshopStore:
    """``workshop.yaml`` ``hosts[]``. Fleet commands forget through forget_cloud_hosts."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> list[ProvisionedHost]:
        raw = yaml.safe_load(self.path.read_text()) or {}
        out = []
        for e in raw.get("hosts") or []:
            if isinstance(e, dict) and e.get("id"):
                labels = {str(k): str(v) for k, v in (e.get("labels") or {}).items()}
                out.append(ProvisionedHost(
                    id=str(e["id"]), ssh=str(e.get("ssh") or e.get("public_ip") or ""),
                    public_ip=str(e.get("public_ip") or ""), labels=labels,
                    provider_id=labels.get("provider_id"),
                ))
        return out

    def save(self, hosts: list[ProvisionedHost]) -> None:
        from ..fleet.inventory import merge_provisioned_hosts

        merge_provisioned_hosts(self.path, hosts)

    def forget(self, ids: list[str]) -> None:
        raise NotImplementedError("fleet forgets through forget_cloud_hosts")
