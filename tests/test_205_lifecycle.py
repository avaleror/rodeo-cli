"""#205 stage 3: `rodeo up` is a deployment of one instance. Both paths acquire and release
hosts through rodeo/deployment/lifecycle.py, and remember them in a record store that reads
and writes today's files (the single-host state file, workshop.yaml hosts[])."""
from __future__ import annotations

import inspect
import textwrap

import yaml

from rodeo.deployment import lifecycle, stores
from rodeo.providers.base import DeprovisionResult, ProvisionedHost
from rodeo.providers.remote_up import aws_host_state_path, load_aws_host_state, save_aws_host_state


def _host(hid="primary", pid="i-1"):
    return ProvisionedHost(id=hid, ssh="198.51.100.1", public_ip="198.51.100.1", provider_id=pid,
                           labels={"provider_id": pid, "scope": "single-host"})


class FakeProvider:
    def __init__(self):
        self.provisioned, self.deprovisioned = [], []

    def provision(self, spec, cfg):
        self.provisioned.append((spec, cfg))
        return [_host(h, f"i-{n}") for n, h in enumerate(spec.host_ids, 1)]

    def deprovision(self, spec, cfg):
        self.deprovisioned.append((spec, cfg))
        return [DeprovisionResult(id=h, ok=True, detail="terminating") for h in spec.host_ids]


def test_single_host_store_reads_a_file_written_before_this_change():
    save_aws_host_state("lab", _host())
    before = aws_host_state_path("lab").read_text()
    store = stores.SingleHostStore("lab")
    (h,) = store.load()
    assert (h.id, h.ssh, h.provider_id, h.labels["scope"]) == ("primary", "198.51.100.1", "i-1", "single-host")
    store.save([h])
    assert aws_host_state_path("lab").read_text() == before, "same file, same shape"
    store.forget(["primary"])
    assert load_aws_host_state("lab") is None


def test_workshop_store_round_trips_hosts(tmp_path):
    p = tmp_path / "workshop.yaml"
    p.write_text(textwrap.dedent("""\
        name: ws
        lab: {dir: /root/rodeo-lab, profile: rancher-test}
        provider: {type: aws, region: eu-north-1, count: 2}
        hosts: []
        """))
    store = stores.WorkshopStore(p)
    store.save([_host("student-01", "i-1"), _host("student-02", "i-2")])
    raw = yaml.safe_load(p.read_text())
    assert [h["id"] for h in raw["hosts"]] == ["student-01", "student-02"]
    assert {h.id: h.provider_id for h in store.load()} == {"student-01": "i-1", "student-02": "i-2"}


def test_acquire_builds_the_spec_once_and_records_the_hosts():
    prov, saved = FakeProvider(), []

    class Mem:
        def load(self):
            return []

        def save(self, hosts):
            saved.extend(hosts)

        def forget(self, ids):
            raise AssertionError("acquire never forgets")

    dep = lifecycle.Deployment(name="lab", host_ids=["primary"], ssh_user="rodeo", identity_file="/k",
                               provider_cfg={"type": "fake"}, store=Mem(), extra_labels={"scope": "single-host"})
    hosts = lifecycle.acquire(dep, get_provider_fn=lambda t: prov)
    (spec, cfg), = prov.provisioned
    assert spec.workshop == "lab" and spec.host_ids == ["primary"] and spec.extra_labels == {"scope": "single-host"}
    assert [h.id for h in hosts] == [h.id for h in saved] == ["primary"]


def test_release_uses_the_recorded_instance_ids_then_forgets():
    prov, forgotten = FakeProvider(), []

    class Mem:
        def load(self):
            return [_host("primary", "i-9")]

        def save(self, hosts):
            raise AssertionError

        def forget(self, ids):
            forgotten.extend(ids)

    dep = lifecycle.Deployment(name="lab", host_ids=["primary"], ssh_user="rodeo", identity_file="/k",
                               provider_cfg={"type": "fake"}, store=Mem())
    results = lifecycle.release(dep, get_provider_fn=lambda t: prov)
    (spec, _), = prov.deprovisioned
    assert spec.known_instance_ids == ["i-9"] and spec.wait_ssh is False
    assert forgotten == ["primary"] and [r.id for r in results] == ["primary"]


def test_up_and_fleet_go_through_the_lifecycle():
    from rodeo.fleet import provision
    from rodeo.providers import remote_up
    for fn in (remote_up.provision_primary, remote_up.destroy_primary,
               provision.fleet_provision, provision.fleet_deprovision):
        src = inspect.getsource(fn)
        assert "lifecycle." in src or "acquire(" in src or "release(" in src, fn.__name__
