"""Contract: one regcode per architecture, and documented safe sources for it."""
import re
from pathlib import Path

import pytest

import rodeo.registration as reg
from rodeo.config import ConfigError

BY_ARCH = {"registration": {"regcode": {"x86_64": "X86-CODE", "aarch64": "ARM-CODE"}}}
DOCS = Path(__file__).resolve().parents[1] / "docs" / "reference" / "plan.md"


def test_mapping_picks_the_host_arch():
    assert reg.parse(BY_ARCH, arch="aarch64").regcode == "ARM-CODE"
    assert reg.parse(BY_ARCH, arch="x86_64").regcode == "X86-CODE"


def test_default_arch_is_this_machine_normalized(monkeypatch):
    monkeypatch.setattr(reg.platform, "machine", lambda: "arm64")
    assert reg.parse(BY_ARCH).regcode == "ARM-CODE"
    monkeypatch.setattr(reg.platform, "machine", lambda: "AMD64")
    assert reg.parse(BY_ARCH).regcode == "X86-CODE"


def test_missing_arch_is_named():
    with pytest.raises(ConfigError, match="s390x"):
        reg.parse(BY_ARCH, arch="s390x")


def test_unresolved_value_in_mapping_refused():
    cfg = {"registration": {"regcode": {"aarch64": "??scc_regcode_aarch64"}}}
    with pytest.raises(ConfigError):
        reg.parse(cfg, arch="aarch64")


def test_plain_string_still_works():
    assert reg.parse({"registration": {"regcode": "PLAIN"}}, arch="aarch64").regcode == "PLAIN"


def test_repr_hides_every_code():
    text = repr(reg.parse(BY_ARCH, arch="aarch64"))
    assert "ARM-CODE" not in text and "X86-CODE" not in text


def test_cloud_payload_uses_the_cloud_host_arch(monkeypatch):
    from rodeo.providers import remote_up
    monkeypatch.setattr(reg.platform, "machine", lambda: "arm64")  # an Apple silicon laptop
    assert remote_up.preregister_payload(BY_ARCH).startswith(b"X86-CODE\n")


def test_secret_keys_found_inside_the_mapping():
    from rodeo.secretgen import registration_secret_keys
    plan = {"registration": {"regcode": {"x86_64": "??scc_x86", "aarch64": "??scc_arm"}}}
    assert {"scc_x86", "scc_arm"} <= registration_secret_keys(plan)


def test_docs_show_safe_sources_and_arch_mapping():
    text = DOCS.read_text()
    assert re.search(r"regcode:.*\?\?cmd:", text), "a ??cmd: regcode example"
    assert "aarch64:" in text, "a per-architecture regcode example"
    assert "transactional-update register" in text
