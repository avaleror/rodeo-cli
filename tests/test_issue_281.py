"""Issue #281: a failed terminate must keep the lab key pair and the local key."""
from __future__ import annotations

from rodeo.ssh_key import lab_ssh_dir, load_lab_ssh_key
from tests.test_aws_managed_sg import _provider
from tests.test_aws_managed_sg import managed_ssh  # noqa: F401 (fixture)
from tests.test_aws_multi_region import HOME, _aws, _live, _spec
from tests.test_aws_multi_region import fakes, no_wait  # noqa: F401 (fixtures)


def test_failed_terminate_keeps_the_key(managed_ssh, no_wait, fakes, monkeypatch):  # noqa: F811
    p = _aws(fakes)
    p.provision(_spec(["s1"]), _provider())
    key = load_lab_ssh_key("ws")

    def denied(InstanceIds):
        raise RuntimeError("UnauthorizedOperation: not allowed to terminate")

    monkeypatch.setattr(fakes[HOME], "terminate_instances", denied)
    results = p.deprovision(_spec(["s1"]), _provider())

    assert any(r.id == "s1" and not r.ok for r in results)
    assert len(_live(fakes[HOME])) == 1
    assert not any(r.id == "key-pair" for r in results)
    assert key.key_name in fakes[HOME].key_pairs
    assert lab_ssh_dir("ws").exists()
    assert load_lab_ssh_key("ws") is not None


def test_successful_terminate_still_deletes_the_key(managed_ssh, no_wait, fakes):  # noqa: F811
    p = _aws(fakes)
    p.provision(_spec(["s1"]), _provider())
    key = load_lab_ssh_key("ws")
    p.deprovision(_spec(["s1"]), _provider())
    assert key.key_name not in fakes[HOME].key_pairs
    assert not lab_ssh_dir("ws").exists()
