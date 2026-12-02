"""Issue #203 (server side): the builder learns which deployment targets this host can
use, without any network call, and the engines answer carries it."""
from __future__ import annotations

import pytest

from rodeo.builder import discovery


@pytest.fixture
def nothing_configured(monkeypatch):
    import boto3
    import google.auth
    import google.auth.exceptions

    class NoCreds:
        def get_credentials(self):
            return None

    def no_adc(*a, **k):
        raise google.auth.exceptions.DefaultCredentialsError("no ADC")

    monkeypatch.setattr(boto3, "Session", lambda *a, **k: NoCreds())
    monkeypatch.setattr(google.auth, "default", no_adc)
    monkeypatch.setattr(discovery.shutil, "which", lambda name: None)


def test_nothing_configured_means_no_cloud_targets(nothing_configured):
    ready = discovery.target_ready()
    assert ready["aws"] is False and ready["gcp"] is False and ready["instruqt"] is False


def test_each_target_is_ready_once_its_credentials_exist(nothing_configured, monkeypatch):
    import boto3
    import google.auth

    class Creds:
        def get_credentials(self):
            return object()

    monkeypatch.setattr(boto3, "Session", lambda *a, **k: Creds())
    monkeypatch.setattr(google.auth, "default", lambda *a, **k: (object(), "proj"))
    monkeypatch.setattr(discovery.shutil, "which", lambda name: "/usr/bin/" + name)
    ready = discovery.target_ready()
    assert ready["aws"] is True and ready["gcp"] is True and ready["instruqt"] is True


def test_targets_that_need_nothing_are_not_listed_as_blocked(nothing_configured):
    ready = discovery.target_ready()
    # baremetal is this host; remote is decided by the stored kvm-host credential in the page.
    assert ready.get("baremetal", True) is True
    assert "remote" not in ready or ready["remote"] is True


def test_engines_answer_carries_readiness(nothing_configured):
    out = discovery.engines()
    assert out["target_ready"] == discovery.target_ready()
    assert set(out["target_ready"]) <= set(out["targets"])


def test_a_missing_sdk_means_not_ready(nothing_configured, monkeypatch):
    import builtins

    real_import = builtins.__import__

    def no_boto(name, *a, **k):
        if name == "boto3" or name.startswith("boto3."):
            raise ImportError("no boto3")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_boto)
    assert discovery.target_ready()["aws"] is False
