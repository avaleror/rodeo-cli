"""Acceptance test: a NotFound batch must not confirm running instances. Do not edit the copy."""
from __future__ import annotations

from rodeo.providers.aws import AwsHostProvider


class NotFound(Exception):
    def __init__(self):
        super().__init__("InvalidInstanceID.NotFound")
        self.response = {"Error": {"Code": "InvalidInstanceID.NotFound", "Message": "gone"}}


class FakeEC2:
    def __init__(self, states, gone):
        self.states, self.gone, self.calls = states, set(gone), []

    def describe_instances(self, InstanceIds):
        self.calls.append(list(InstanceIds))
        if self.gone & set(InstanceIds):
            raise NotFound()
        return {"Reservations": [{"Instances": [
            {"InstanceId": i, "State": {"Name": self.states[i]}} for i in InstanceIds]}]}


def _provider():
    return AwsHostProvider(ec2_client=object(), sleep=lambda s: None)


def test_notfound_batch_keeps_running_instance_unconfirmed():
    ec2 = FakeEC2({"i-run": "running", "i-down": "shutting-down"}, gone={"i-gone"})
    states = _provider()._confirm_terminating(ec2, ["i-gone", "i-run", "i-down"], timeout=0.2)
    assert states["i-gone"] == "terminated"
    assert states["i-down"] == "shutting-down"
    assert states["i-run"] not in ("terminated", "shutting-down")


def test_result_for_running_instance_is_not_ok():
    p = _provider()
    ec2 = FakeEC2({"i-run": "running"}, gone={"i-gone"})
    states = p._confirm_terminating(ec2, ["i-gone", "i-run"], timeout=0.2)
    assert p._terminate_result("h1", "i-run", states).ok is False
    assert p._terminate_result("h2", "i-gone", states).ok is True


def test_all_gone_is_terminated():
    ec2 = FakeEC2({}, gone={"a", "b"})
    states = _provider()._confirm_terminating(ec2, ["a", "b"], timeout=0.2)
    assert states == {"a": "terminated", "b": "terminated"}


def test_happy_path_single_call():
    ec2 = FakeEC2({"a": "shutting-down", "b": "terminated"}, gone=set())
    states = _provider()._confirm_terminating(ec2, ["a", "b"], timeout=0.2)
    assert states == {"a": "shutting-down", "b": "terminated"}
    assert len(ec2.calls) == 1
