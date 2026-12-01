"""Secrets a lab-in-a-box plan leaves to lab-in-a-box, and the host-wide secrets file."""
from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from rodeo import config, paths, secret_prompt
from rodeo.commands import up_cmd
from rodeo.config import ConfigError, _load_secrets, validate_config


@pytest.fixture
def homes(tmp_path, monkeypatch):
    """A fresh HOME, a host-wide secrets file under tmp_path owned by this user, and a lab dir."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("SUDO_USER", raising=False)
    system = tmp_path / "etc" / "rodeo" / "secrets.yaml"
    monkeypatch.setattr(paths, "rodeo_system_secrets_path", lambda: system)
    monkeypatch.setattr(config, "rodeo_system_secrets_path", lambda: system)
    monkeypatch.setattr(config, "SYSTEM_SECRETS_UID", os.getuid())
    lab = tmp_path / "lab"
    lab.mkdir()
    return {"user": home / ".rodeo" / "secrets.yaml", "system": system, "lab": lab}


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data))
    path.chmod(0o600)


def test_passed_through_is_the_lab_in_a_box_section_only():
    assert secret_prompt.passed_through("lab_in_a_box.addons.smlm.scc_regcode")
    assert secret_prompt.passed_through("lab_in_a_box.nodes[0].key")
    assert not secret_prompt.passed_through("credentials.harvester_token")
    assert not secret_prompt.passed_through("lab_in_a_boxer.x")


def test_section_keys_are_plain_keys_of_the_section_once():
    cfg = {
        "credentials": {"a": "??outside"},
        "lab_in_a_box": {"x": "??openai_api_key", "y": ["??openai_api_key", "??env:HOME", "plain", "??scc_regcode"]},
    }
    assert secret_prompt.section_keys(cfg) == ["openai_api_key", "scc_regcode"]


def test_fill_replaces_answered_placeholders_everywhere():
    cfg = {"lab_in_a_box": {"x": "??k", "y": ["??k", "??other"]}, "z": "??k"}
    assert secret_prompt.fill(cfg, {"k": "v"}) == {"lab_in_a_box": {"x": "v", "y": ["v", "??other"]}, "z": "v"}


def test_validate_config_lets_lab_in_a_box_placeholders_through_only_on_that_platform():
    passing = {"type": "lab-in-a-box", "lab_in_a_box": {"smlm": {"scc_regcode": "??scc_regcode"}}}
    validate_config(passing)
    with pytest.raises(ConfigError, match="Secrets not resolved: credentials.token"):
        validate_config({**passing, "credentials": {"token": "??token"}})
    with pytest.raises(ConfigError, match="lab_in_a_box.smlm.scc_regcode"):
        validate_config({**passing, "type": "suse-virt"})


def test_secrets_files_lab_over_user_over_system(homes):
    _write(homes["system"], {"a": "system", "b": "system", "c": "system"})
    _write(homes["user"], {"b": "user", "c": "user"})
    _write(homes["lab"] / config.LAB_SECRETS_FILE, {"c": "lab"})
    assert _load_secrets(homes["lab"], include_global=True) == {"a": "system", "b": "user", "c": "lab"}
    assert _load_secrets(homes["lab"], include_global=False) == {"c": "lab"}


def test_system_secrets_file_must_be_owned_and_written_by_root_only(homes):
    _write(homes["system"], {"a": "system"})
    homes["system"].chmod(0o620)
    with pytest.raises(ConfigError, match="only root owns and writes"):
        _load_secrets(None, include_global=True)


def test_system_secrets_file_unreadable_here_is_skipped(homes):
    _write(homes["system"], {"a": "system"})
    homes["system"].chmod(0o200)
    try:
        assert _load_secrets(None, include_global=True) == {}
    finally:
        homes["system"].chmod(0o600)


def test_system_secrets_symlink_is_refused(homes, tmp_path):
    target = tmp_path / "elsewhere.yaml"
    _write(target, {"a": "x"})
    homes["system"].parent.mkdir(parents=True)
    homes["system"].symlink_to(target)
    with pytest.raises(ConfigError, match="symlink"):
        _load_secrets(None, include_global=True)


def test_ask_keeps_each_answer_where_the_user_says(homes, monkeypatch):
    monkeypatch.setattr("rodeo.privilege.is_root", lambda: True)
    values = {"to_lab": "v1", "to_user": "v2", "to_system": "v3", "unsaved": "v4", "left": ""}
    where = iter(["lab", "user", "system", "no"])
    answers = secret_prompt.ask(list(values), homes["lab"], can_skip=True,
                                ask_value=values.__getitem__, ask_scope=lambda choices: next(where))
    assert answers == {"to_lab": "v1", "to_user": "v2", "to_system": "v3", "unsaved": "v4"}
    assert yaml.safe_load((homes["lab"] / config.LAB_SECRETS_FILE).read_text()) == {"to_lab": "v1"}
    assert yaml.safe_load(homes["user"].read_text()) == {"to_user": "v2"}
    assert yaml.safe_load(homes["system"].read_text()) == {"to_system": "v3"}


def test_scopes_offer_system_only_as_root_and_no_only_when_skippable(monkeypatch):
    monkeypatch.setattr("rodeo.privilege.is_root", lambda: False)
    assert secret_prompt.scopes(can_skip=False) == ["lab", "user"]
    monkeypatch.setattr("rodeo.privilege.is_root", lambda: True)
    assert secret_prompt.scopes(can_skip=True) == ["lab", "user", "system", "no"]


def test_resolve_for_deploy_passes_everything_through_without_a_terminal(homes, monkeypatch):
    cfg = {"type": "lab-in-a-box", "plan_dir": str(homes["lab"]), "lab_in_a_box": {"k": "??openai_api_key"}}
    monkeypatch.setattr(secret_prompt, "ask", lambda *a, **k: pytest.fail("asked without a terminal"))
    assert secret_prompt.resolve_for_deploy(cfg, interactive=False) == cfg


def test_resolve_for_deploy_fills_what_the_user_answers(homes, monkeypatch):
    cfg = {"type": "lab-in-a-box", "plan_dir": str(homes["lab"]),
           "lab_in_a_box": {"k": "??openai_api_key", "s": "??scc_regcode"}}
    monkeypatch.setattr(secret_prompt, "ask", lambda keys, lab, can_skip: {"openai_api_key": "sk-1"})
    out = secret_prompt.resolve_for_deploy(cfg, interactive=True)
    assert out["lab_in_a_box"] == {"k": "sk-1", "s": "??scc_regcode"}


def test_resolve_for_deploy_leaves_other_platforms_alone(homes, monkeypatch):
    cfg = {"type": "suse-virt", "plan_dir": str(homes["lab"]), "lab_in_a_box": {"k": "??openai_api_key"}}
    monkeypatch.setattr(secret_prompt, "ask", lambda *a, **k: pytest.fail("asked on another platform"))
    assert secret_prompt.resolve_for_deploy(cfg, interactive=True) == cfg


def test_up_leaves_lab_in_a_box_only_secrets_to_lab_in_a_box_with_yes(homes, monkeypatch):
    plan = {"type": "lab-in-a-box", "credentials": {"t": "??shared"},
            "lab_in_a_box": {"a": "??openai_api_key", "b": "??shared"}}
    monkeypatch.setattr(secret_prompt, "ask", lambda *a, **k: pytest.fail("asked with --yes"))
    rest = up_cmd._ask_lab_in_a_box_secrets(plan, ["openai_api_key", "shared"], homes["lab"], assume_yes=True)
    assert rest == ["shared"]


def test_up_asks_lab_in_a_box_only_secrets_and_requires_keeping_them(homes, monkeypatch):
    plan = {"type": "lab-in-a-box", "lab_in_a_box": {"a": "??openai_api_key"}}
    seen = {}
    monkeypatch.setattr(secret_prompt, "ask",
                        lambda keys, lab, can_skip: seen.update(keys=keys, can_skip=can_skip) or {})
    assert up_cmd._ask_lab_in_a_box_secrets(plan, ["openai_api_key"], homes["lab"], assume_yes=False) == []
    assert seen == {"keys": ["openai_api_key"], "can_skip": False}
