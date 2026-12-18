# ruff: noqa: F811 - pytest fixtures imported from other test modules
"""rodeo protect / unprotect: the lever mark flag and the cloud protect tag."""
from __future__ import annotations

import pytest
from click.testing import CliRunner

from rodeo.lever.apply import apply, destroy, protected, set_protect
from rodeo.lever.errors import LeverError
from rodeo.lever.marks import read_mark
from rodeo.providers.aws import AwsHostProvider
from rodeo.providers.base import PROTECT_HINT, TAG_PROTECT, DeprovisionResult
from rodeo.providers.gcp import GcpHostProvider
from tests.test_lever_apply import STACK, FakeHost, fetch_ok, paths  # noqa: F401 - fixture
from tests.test_providers_aws import _FakeEC2, managed_ssh  # noqa: F401 - fixture
from tests.test_providers_gcp import FakeApi, _spec, ssh_dir  # noqa: F401 - fixture


def _run(stack, host, paths):
    return apply(stack, host, host, paths=paths, fetch=fetch_ok, wait_s=0)


def _marks(host):
    return {(k, n): read_mark(host.domain_xml(n, True) if k == "domain" else host.network_xml(n, True))
            for k in ("domain", "network") for n in host.objs[k]}


# ---------- lever ----------

def test_set_protect_marks_every_object_and_only_the_mark(paths):
    host = FakeHost()
    _run(STACK, host, paths)
    defines = host.defines
    changed = set_protect(STACK["id"], host, host, True)
    assert set(changed) == {"domain app-web", "domain app-db", "network app-lab"}
    assert host.defines == defines, "protect never redefines"
    assert all(m.get("protect") for m in _marks(host).values())
    assert set(protected(STACK["id"], host)) == set(changed)
    assert set_protect(STACK["id"], host, host, True) == []


def test_destroy_refuses_a_protected_stack_and_removes_nothing(paths):
    host = FakeHost()
    _run(STACK, host, paths)
    set_protect(STACK["id"], host, host, True)
    with pytest.raises(LeverError, match="protected, nothing removed"):
        destroy(STACK, host, host, paths=paths)
    assert set(host.objs["domain"]) == {"app-web", "app-db"}
    set_protect(STACK["id"], host, host, False)
    destroy(STACK, host, host, paths=paths)
    assert host.objs["domain"] == {}


def test_apply_refuses_to_delete_a_protected_vm(paths):
    import copy

    host = FakeHost()
    _run(STACK, host, paths)
    set_protect(STACK["id"], host, host, True)
    smaller = copy.deepcopy(STACK)
    smaller["vms"] = smaller["vms"][:1]
    with pytest.raises(LeverError, match="protected, nothing changed"):
        _run(smaller, host, paths)
    assert "app-db" in host.objs["domain"]


def test_apply_keeps_protect_when_it_restamps_a_mark(paths):
    import copy

    host = FakeHost()
    _run(STACK, host, paths)
    set_protect(STACK["id"], host, host, True)
    bigger = copy.deepcopy(STACK)
    bigger["vms"][1]["memory_mib"] = 2048
    _run(bigger, host, paths)
    mark = _marks(host)[("domain", "app-db")]
    assert mark["generation"] == 2 and mark.get("protect") is True


# ---------- AWS ----------

def _aws(tmp_path, monkeypatch):
    from rodeo.fleet.inventory import load_inventory
    from rodeo.fleet.provision import fleet_provision
    from tests.test_providers_aws import _aws_workshop

    path = _aws_workshop(tmp_path, count=1)
    inv = load_inventory(path)
    fake = _FakeEC2()

    def delete_tags(Resources, Tags):
        keys = {t["Key"] for t in Tags}
        for rid in Resources:
            inst = fake.instances[rid]
            inst["Tags"] = [t for t in inst["Tags"] if t["Key"] not in keys]

    fake.delete_tags = delete_tags
    provider = AwsHostProvider(ec2_client=fake, sleep=lambda s: None)
    monkeypatch.setattr("rodeo.fleet.provision.get_provider", lambda name: provider)
    monkeypatch.setattr("rodeo.providers.aws.AwsHostProvider._wait_ssh", lambda *a, **k: None)
    fleet_provision(inv, path, wait_ssh=False)
    return inv, fake, provider


def _aws_spec(inv):
    from rodeo.providers.base import ProvisionSpec

    return ProvisionSpec(workshop=inv.name, host_ids=[], ssh_user="", wait_ssh=False)


def test_aws_protected_host_is_refused_by_deprovision(tmp_path, managed_ssh, monkeypatch):
    from rodeo.fleet.provision import fleet_deprovision

    from rodeo.fleet.provision import _provider_cfg

    inv, fake, provider = _aws(tmp_path, monkeypatch)
    cfg = _provider_cfg(inv)
    out = provider.set_protect(_aws_spec(inv), cfg, True)
    assert [r.detail for r in out] == ["protected"]
    iid = next(iter(fake.instances))
    assert {"Key": TAG_PROTECT, "Value": "true"} in fake.instances[iid]["Tags"]
    assert provider.protected_host_ids(_aws_spec(inv), cfg)

    results = fleet_deprovision(inv)
    assert fake.terminated == []
    assert [(r.ok, r.error) for r in results if r.provider_id == iid] == [(False, PROTECT_HINT)]

    provider.set_protect(_aws_spec(inv), cfg, False)
    assert not provider.protected_host_ids(_aws_spec(inv), cfg)
    fleet_deprovision(inv)
    assert fake.terminated == [iid]


# ---------- GCP ----------

def test_gcp_protected_host_is_refused_by_deprovision(ssh_dir):
    api = FakeApi()
    p = GcpHostProvider(api=api, sleep=lambda _s: None, caller_ip_fn=lambda: "198.51.100.9")
    cfg = {"type": "gcp", "instance_type": "c4-standard-8-lssd", "region": "europe-west4"}
    p.provision(_spec(), cfg)
    assert [r.detail for r in p.set_protect(_spec(), cfg, True)] == ["protected"]
    assert p.protected_host_ids(_spec(), cfg) == {"primary"}
    results = p.deprovision(_spec(), cfg)
    assert api.deleted == []
    assert [(r.id, r.ok, r.error) for r in results] == [("primary", False, PROTECT_HINT)]
    p.set_protect(_spec(), cfg, False)
    p.deprovision(_spec(), cfg)
    assert len(api.deleted) == 1


# ---------- release: SCC and local records ----------

class _Store:
    def __init__(self, hosts):
        self.hosts, self.forgot = hosts, None

    def load(self):
        return self.hosts

    def forget(self, ids):
        self.forgot = ids


class _Provider:
    def __init__(self, protected_ids):
        self.protected_ids = protected_ids

    def protected_host_ids(self, spec, cfg):
        return self.protected_ids

    def deprovision(self, spec, cfg):
        return [DeprovisionResult(id=h, ok=False, error=PROTECT_HINT) if h in self.protected_ids
                else DeprovisionResult(id=h, ok=True, detail="terminate requested")
                for h in spec.host_ids]


def _release(protected_ids):
    from rodeo import registration
    from rodeo.deployment import lifecycle
    from rodeo.providers.base import ProvisionedHost

    host = ProvisionedHost(id="primary", provider_id="i-1", public_ip="203.0.113.1",
                           ssh="rodeo@203.0.113.1", labels={})
    store = _Store([host])
    dep = lifecycle.Deployment(name="lab", host_ids=["primary"], ssh_user="rodeo",
                               identity_file=None, store=store,
                               provider_cfg={"type": "aws", registration.PROVIDER_FLAG: True})
    ran = []
    lifecycle.release(dep, get_provider_fn=lambda _t: _Provider(protected_ids),
                      ssh_run=lambda h, cmd: ran.append(h.id) or 0)
    return ran, store


def test_release_keeps_a_protected_hosts_registration_and_record():
    ran, store = _release({"primary"})
    assert ran == [], "a protected host keeps its SCC registration"
    assert store.forgot is None, "and its local record"


def test_release_of_an_unprotected_host_is_unchanged():
    ran, store = _release(set())
    assert ran == ["primary"]
    assert store.forgot == ["primary"]


# ---------- commands ----------

def test_clean_refuses_a_protected_lab(tmp_path, monkeypatch):
    from rodeo.commands import clean as clean_mod

    monkeypatch.setattr(clean_mod, "is_root", lambda: True)
    monkeypatch.setattr(clean_mod, "_protected_objects", lambda plan, uri: ["domain rancher"])
    result = CliRunner().invoke(clean_mod.clean_cmd, ["--yes", "--hard"])
    assert result.exit_code == 1
    assert "protected, nothing removed" in result.output
    assert "rodeo unprotect" in result.output


def test_protect_cloud_needs_a_cloud_plan(tmp_path):
    from rodeo.commands.protect_cmd import protect_cmd

    (tmp_path / "rodeo-plan.yaml").write_text("name: lab\n")
    result = CliRunner().invoke(protect_cmd, ["--cloud", "--config-dir", str(tmp_path)])
    assert result.exit_code == 1
    assert "deployment_target: aws or gcp" in result.output


def test_protect_on_host_needs_a_deployed_lab(tmp_path):
    from rodeo.commands.protect_cmd import protect_cmd

    (tmp_path / "rodeo-plan.yaml").write_text("name: never-deployed\n")
    result = CliRunner().invoke(protect_cmd, ["--config-dir", str(tmp_path)])
    assert result.exit_code == 1
    assert "no lever stack" in result.output


def test_gcp_cloud_destroy_refuses_a_deployment_with_a_protected_host(ssh_dir):
    from rodeo.config import ConfigError
    from rodeo.providers.gcp import LABEL_DEPLOYMENT

    api = FakeApi()
    p = GcpHostProvider(api=api, sleep=lambda _s: None, caller_ip_fn=lambda: "198.51.100.9")
    cfg = {"type": "gcp", "instance_type": "c4-standard-8-lssd", "region": "europe-west4"}
    p.provision(_spec(), cfg)
    p.set_protect(_spec(), cfg, True)
    dep = next(iter(api.instances.values()))["labels"][LABEL_DEPLOYMENT]
    with pytest.raises(ConfigError, match="protected host, nothing removed"):
        p.destroy_deployment(cfg, dep)
    assert api.deleted == []


def test_aws_cloud_destroy_refuses_a_deployment_with_a_protected_host(tmp_path, managed_ssh, monkeypatch):
    from rodeo.config import ConfigError
    from rodeo.fleet.provision import _provider_cfg
    from rodeo.providers.base import TAG_DEPLOYMENT

    inv, fake, provider = _aws(tmp_path, monkeypatch)
    cfg = _provider_cfg(inv)
    provider.set_protect(_aws_spec(inv), cfg, True)
    inst = next(iter(fake.instances.values()))
    dep = next(t["Value"] for t in inst["Tags"] if t["Key"] == TAG_DEPLOYMENT)
    with pytest.raises(ConfigError, match="protected host, nothing removed"):
        provider.destroy_deployment(cfg, dep)
    assert fake.terminated == []
