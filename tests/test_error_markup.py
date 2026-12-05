"""Error text is printed through Rich: brackets in it must reach the user verbatim."""
from __future__ import annotations

import sys

import click
import pytest
from click.testing import CliRunner

from rodeo.config import ConfigError


def _missing_boto3_error(monkeypatch) -> ConfigError:
    from rodeo.providers import aws as aws_mod

    monkeypatch.setitem(sys.modules, "boto3", None)
    with pytest.raises(ConfigError) as exc:
        aws_mod._require_boto3()
    return exc.value


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_cli_group_prints_extras_in_brackets(monkeypatch):
    from rodeo.cli import _RodeoGroup

    err = _missing_boto3_error(monkeypatch)

    @click.group(cls=_RodeoGroup)
    def grp():
        pass

    @grp.command()
    def go():
        raise err

    result = CliRunner().invoke(grp, ["go"])
    assert result.exit_code == 1
    out = _flat(result.output)
    assert "(the [aws] extra)" in out
    assert "'boto3[crt]>=1.34'" in out


def test_cli_group_survives_a_closing_tag_in_the_message():
    from rodeo.cli import _RodeoGroup

    @click.group(cls=_RodeoGroup)
    def grp():
        pass

    @grp.command()
    def go():
        raise ConfigError("bad key vms[0] in [/etc/rodeo]")

    result = CliRunner().invoke(grp, ["go"])
    assert result.exit_code == 1
    assert "bad key vms[0] in [/etc/rodeo]" in _flat(result.output)


def test_up_aws_prints_the_install_command_verbatim(monkeypatch, tmp_path, capsys):
    from rodeo.commands import up_cmd

    err = _missing_boto3_error(monkeypatch)
    monkeypatch.setattr(up_cmd, "load_config", lambda *a, **k: {"name": "lab", "provider": {"type": "aws"}})
    monkeypatch.setattr(up_cmd, "_resolve_aws_instance_choice", lambda cfg, **k: cfg)
    monkeypatch.setattr(up_cmd, "validate_config", lambda cfg: None)
    monkeypatch.setattr(up_cmd, "_persist_plan_overlays", lambda lab, cfg: None)
    import rodeo.awscli
    import rodeo.host_context

    monkeypatch.setattr(rodeo.host_context, "apply_host_context", lambda cfg, host_facts: (cfg, []))
    monkeypatch.setattr(rodeo.awscli, "boto3_identity", lambda region: (True, "test"))

    def boom(*a, **k):
        raise err

    monkeypatch.setattr(up_cmd, "execute_aws_up", boom)
    with pytest.raises(SystemExit):
        up_cmd._aws_control_plane_deploy(tmp_path, profile="test", instance_tier=None, assume_yes=True)
    out = _flat(capsys.readouterr().out)
    assert "(the [aws] extra)" in out
    assert "'boto3[crt]>=1.34'" in out


def test_up_aws_credentials_detail_keeps_brackets(monkeypatch, tmp_path, capsys):
    from rodeo.commands import up_cmd

    monkeypatch.setattr(up_cmd, "load_config", lambda *a, **k: {"name": "lab", "provider": {"type": "aws"}})
    monkeypatch.setattr(up_cmd, "_resolve_aws_instance_choice", lambda cfg, **k: cfg)
    monkeypatch.setattr(up_cmd, "validate_config", lambda cfg: None)
    monkeypatch.setattr(up_cmd, "_persist_plan_overlays", lambda lab, cfg: None)
    import rodeo.host_context

    monkeypatch.setattr(rodeo.host_context, "apply_host_context", lambda cfg, host_facts: (cfg, []))
    monkeypatch.setitem(sys.modules, "boto3", None)
    with pytest.raises(SystemExit):
        up_cmd._aws_control_plane_deploy(tmp_path, profile="test", instance_tier=None, assume_yes=True)
    assert "(the [aws] extra)" in _flat(capsys.readouterr().out)


def test_plan_config_warning_survives_a_closing_tag(monkeypatch):
    from rodeo.commands import plan_cmd

    class Stop(Exception):
        pass

    def bad(cfg, check=False):
        raise ConfigError("vms[0].disk is [/dev/sdz]")

    def stop(*a, **k):
        raise Stop

    monkeypatch.setattr(plan_cmd, "load_config", lambda *a, **k: {"type": "suse-virt"})
    monkeypatch.setattr(plan_cmd, "validate_config", bad)
    monkeypatch.setattr(plan_cmd, "get_profile", stop)
    result = CliRunner().invoke(plan_cmd.plan_cmd, [])
    assert isinstance(result.exception, Stop), result.exception
    assert "vms[0].disk is [/dev/sdz]" in _flat(result.output)


def test_up_already_running_warning_survives_a_closing_tag(monkeypatch, tmp_path, capsys):
    import io

    from rodeo.commands import up_cmd
    from rodeo.providers.remote_up import AlreadyRunning

    monkeypatch.setattr(up_cmd, "load_config", lambda *a, **k: {"name": "lab", "provider": {"type": "aws"}})
    monkeypatch.setattr(up_cmd, "_resolve_aws_instance_choice", lambda cfg, **k: cfg)
    monkeypatch.setattr(up_cmd, "validate_config", lambda cfg: None)
    monkeypatch.setattr(up_cmd, "_persist_plan_overlays", lambda lab, cfg: None)
    import rodeo.awscli
    import rodeo.host_context

    monkeypatch.setattr(rodeo.host_context, "apply_host_context", lambda cfg, host_facts: (cfg, []))
    monkeypatch.setattr(rodeo.awscli, "boto3_identity", lambda region: (True, "test"))

    def busy(*a, **k):
        raise AlreadyRunning({"pid": "[/x]"})

    monkeypatch.setattr(up_cmd, "execute_aws_up_detached", busy)
    with pytest.raises(SystemExit):
        up_cmd._aws_control_plane_deploy(tmp_path, profile="test", instance_tier=None, assume_yes=True,
                                         detach_out=io.StringIO())
    assert "(pid [/x])" in _flat(capsys.readouterr().out)
