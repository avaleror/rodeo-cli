"""Issue #203 (server side): the builder learns which deployment targets this host can
use from local credential files only, fast, and the engines answer carries it."""
from __future__ import annotations

import json
import time

import pytest

from rodeo.builder import discovery


@pytest.fixture
def bare_host(tmp_path, monkeypatch):
    """A host with no cloud login and no instruqt CLI."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for var in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_PROFILE",
                "AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE", "GOOGLE_APPLICATION_CREDENTIALS",
                "CLOUDSDK_CONFIG"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))
    return home


def test_a_bare_host_has_no_cloud_targets_and_answers_fast(bare_host):
    t = time.monotonic()
    ready = discovery.target_ready()
    took = time.monotonic() - t
    assert ready == {"aws": False, "gcp": False, "instruqt": False}
    # The page asks on every load: no metadata-service probes (they cost 2 s for AWS, 12 s for GCP).
    assert took < 1.5, f"target_ready took {took:.1f}s"


def test_local_credential_files_make_targets_ready(bare_host, tmp_path, monkeypatch):
    # The SDKs are the optional extras (rodeo-cli[aws], rodeo-cli[gcp]); without them a
    # target cannot deploy, so it is not ready either.
    pytest.importorskip("botocore")
    pytest.importorskip("google.auth")
    aws = bare_host / ".aws"
    aws.mkdir()
    (aws / "credentials").write_text("[default]\naws_access_key_id = AKIDEXAMPLE\n"
                                     "aws_secret_access_key = secretexample\n")
    gcloud = bare_host / ".config" / "gcloud"
    gcloud.mkdir(parents=True)
    (gcloud / "application_default_credentials.json").write_text(json.dumps({
        "type": "authorized_user", "client_id": "x", "client_secret": "y", "refresh_token": "z"}))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "instruqt").write_text("#!/bin/sh\n")
    (bin_dir / "instruqt").chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir))
    assert discovery.target_ready() == {"aws": True, "gcp": True, "instruqt": True}


def test_google_application_credentials_counts_when_the_file_exists(bare_host, tmp_path, monkeypatch):
    pytest.importorskip("google.auth")
    key = tmp_path / "sa.json"
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(key))
    assert discovery.target_ready()["gcp"] is False
    key.write_text("{}")
    assert discovery.target_ready()["gcp"] is True


def test_engines_answer_carries_readiness(bare_host):
    out = discovery.engines()
    assert out["target_ready"] == {"aws": False, "gcp": False, "instruqt": False}
    assert set(out["target_ready"]) <= set(out["targets"])
    assert "baremetal" not in out["target_ready"] and "remote" not in out["target_ready"]
