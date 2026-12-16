"""Contract for registration on AWS/GCP (issue #417). Copied in fresh by the sensor: do not edit."""
import inspect

import pytest

from rodeo import registration as reg
from rodeo.config import ConfigError
from rodeo.providers import aws, gcp


def test_payg_stays_default_without_registration():
    filt, owners = aws.default_ami_filter({}, registration=False)
    assert filt == aws.DEFAULT_AMI_NAME_FILTER
    assert list(owners) == list(aws.DEFAULT_AMI_OWNERS)


def test_registration_switches_to_byos():
    filt, owners = aws.default_ami_filter({}, registration=True)
    assert filt == aws.BYOS_AMI_NAME_FILTER
    assert "byos" in filt and filt.startswith("suse-sles-16-0-byos-v")
    assert "679593333241" in list(owners)


def test_explicit_filter_always_wins():
    cfg = {"ami_name_filter": "my-sles-*", "ami_owners": ["123"]}
    assert aws.default_ami_filter(cfg, registration=True) == ("my-sles-*", ["123"])


def test_gcp_registration_needs_explicit_family():
    with pytest.raises(ConfigError):
        gcp.default_image({}, registration=True)
    assert gcp.default_image({"image_project": "p", "image_family": "f"}, registration=True) == ("p", "f")
    assert gcp.default_image({}, registration=False) == (gcp.DEFAULT_IMAGE_PROJECT, gcp.DEFAULT_IMAGE_FAMILY)


def test_remote_deregister_is_best_effort():
    calls = []

    def ssh_run(host, argv):
        calls.append((host, list(argv)))
        if host == "bad":
            return 1
        if host == "gone":
            raise OSError("no route to host")
        return 0

    warnings = reg.remote_deregister(["ok", "bad", "gone"], ssh_run)
    assert [h for h, _ in calls] == ["ok", "bad", "gone"]
    for _, argv in calls:
        assert argv[-2:] == ["registration", "deregister"]
    assert len(warnings) == 2
    assert any("bad" in w for w in warnings) and any("gone" in w for w in warnings)


def test_destroy_path_deregisters_before_terminate():
    from rodeo.deployment import lifecycle

    src = inspect.getsource(lifecycle.release)
    assert "remote_deregister" in src
    assert src.index("remote_deregister") < src.index(".deprovision(")
