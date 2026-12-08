"""``deployment_target: remote``: deploy to a KVM host over SSH (rodeo/providers/remote_host.py)."""
from __future__ import annotations

import pytest

from rodeo.config import ConfigError
from rodeo.providers import remote_host
from rodeo.providers.remote_up import remote_up_script


def _cfg(**block):
    return {"name": "ride", "deployment_target": "remote", "remote_host": dict(block)}


def test_validate_needs_a_host():
    with pytest.raises(ConfigError, match="requires a remote_host: block"):
        remote_host.validate({"deployment_target": "remote"})
    with pytest.raises(ConfigError, match="needs a host:"):
        remote_host.validate(_cfg(ssh_user="root"))


def test_validate_rejects_a_key_that_is_not_there(tmp_path):
    with pytest.raises(ConfigError, match="no such file"):
        remote_host.validate(_cfg(host="kvm-01", identity_file=str(tmp_path / "nope")))
    key = tmp_path / "id"
    key.write_text("KEY\n")
    remote_host.validate(_cfg(host="kvm-01", identity_file=str(key)))


def test_host_from_cfg_is_the_operators_host():
    host = remote_host.host_from_cfg(_cfg(host=" kvm-01.lab ", ssh_user="ops"))
    assert host.ssh == "ops@kvm-01.lab" and host.public_ip == "kvm-01.lab"
    assert host.provider_id is None, "nothing is provisioned for a host the operator owns"
    assert remote_host.host_from_cfg(_cfg(host="kvm-01")).ssh == "root@kvm-01"


def test_deploys_to_remote_reads_the_target():
    assert remote_host.deploys_to_remote({"deployment_target": "Remote"})
    assert not remote_host.deploys_to_remote({"deployment_target": "baremetal"})
    assert not remote_host.deploys_to_remote({})


def test_execute_remote_up_runs_baremetal_on_the_host(monkeypatch, tmp_path):
    key = tmp_path / "id"
    key.write_text("KEY\n")
    seen = {}

    def fake_run(cfg, host, **kw):
        seen["host"], seen["kw"] = host, kw

    monkeypatch.setattr(remote_host, "run_remote_up", fake_run)
    cfg = _cfg(host="kvm-01", ssh_user="ops", identity_file=str(key), lab_dir="/srv/lab")
    host, record = remote_host.execute_remote_up(cfg, profile="harvester", plan_dir=tmp_path)
    assert host.public_ip == "kvm-01" and record is None
    # The host is a plain KVM host: it must not be told to ship the lab on to itself.
    assert seen["kw"]["target"] == "baremetal"
    assert seen["kw"]["ssh_user"] == "ops" and seen["kw"]["identity_file"] == str(key)
    assert seen["kw"]["lab_dir"] == "/srv/lab" and seen["kw"]["plan_dir"] == tmp_path
    assert seen["kw"]["profile"] == "harvester"


def test_execute_remote_up_validates_before_it_connects(monkeypatch):
    monkeypatch.setattr(remote_host, "run_remote_up",
                        lambda *a, **k: pytest.fail("connected without a host"))
    with pytest.raises(ConfigError):
        remote_host.execute_remote_up({"deployment_target": "remote"})


def test_identity_file_expands_a_home_path(monkeypatch):
    monkeypatch.setenv("HOME", "/home/someone")
    assert remote_host.identity_file(_cfg(host="h", identity_file="~/.ssh/id")) == "/home/someone/.ssh/id"
    assert remote_host.identity_file(_cfg(host="h")) is None


def test_remote_script_logs_under_its_own_name_and_keeps_aws_default():
    script = remote_up_script(lab_dir="/root/lab", profile="t", target="baremetal", log_name="remote")
    assert "--target baremetal" in script
    # Its own log, pid and exit files: an aws deploy and a KVM-host deploy from the same
    # control plane must not claim each other's pid file. $HOME stays unquoted so the
    # remote shell expands it.
    assert 'log="$HOME/.rodeo/logs/remote-up.log"' in script
    assert 'pidf="$HOME/.rodeo/logs/remote-up.pid"' in script
    assert 'exitf="$HOME/.rodeo/logs/remote-up.exit"' in script
    aws = remote_up_script(lab_dir="/root/lab", profile="t")
    assert "--target aws" in aws and 'log="$HOME/.rodeo/logs/aws-up.log"' in aws


def test_a_detached_remote_run_records_itself_under_its_own_name():
    script = remote_up_script(lab_dir="/root/lab", profile="t", target="baremetal",
                              log_name="remote", detach=True)
    assert 'pidf="$HOME/.rodeo/logs/remote-up.pid"' in script
    assert 'exitf="$HOME/.rodeo/logs/remote-up.exit"' in script
    assert '>>"$HOME/.rodeo/logs/remote-up.log"' in script


def test_an_odd_target_name_cannot_escape_the_log_file_name():
    script = remote_up_script(lab_dir="/root/lab", profile="t", target="a b;rm -rf /")
    assert 'log="$HOME/.rodeo/logs/a-b-rm--rf---up.log"' in script
    assert "rm -rf /-up.log" not in script
    # The target itself still reaches rodeo quoted, as one argument.
    assert "--target 'a b;rm -rf /'" in script


def test_a_plan_targeting_remote_without_a_host_does_not_validate():
    from rodeo.config import validate_config

    plan = {"name": "x", "type": "rancher", "deployment_target": "remote",
            "credentials": {"admin": "secret123"}}
    with pytest.raises(ConfigError, match="remote_host"):
        validate_config(plan)


def test_remote_is_a_known_target_shaped_like_baremetal():
    from rodeo.host_context import apply_host_context, is_known_target, known_targets

    assert is_known_target("remote") and "remote" in known_targets()
    shaped, _notes = apply_host_context({"name": "x", "deployment_target": "remote"}, host_facts={})
    baremetal, _ = apply_host_context({"name": "x", "deployment_target": "baremetal"}, host_facts={})
    shaped.pop("deployment_target"), baremetal.pop("deployment_target")
    assert shaped == baremetal


def test_profile_install_accepts_the_remote_target():
    from rodeo.profile_install import _TARGETS

    assert "remote" in _TARGETS


def test_a_detached_remote_run_returns_the_hosts_record(monkeypatch, tmp_path):
    key = tmp_path / "id"
    key.write_text("KEY\n")
    record = {"state": "started", "pid": 42, "start": "7", "log": "/root/.rodeo/logs/remote-up.log"}
    seen = {}

    def fake_run(cfg, host, **kw):
        seen.update(kw)
        return record

    monkeypatch.setattr(remote_host, "run_remote_up", fake_run)
    cfg = _cfg(host="kvm-01", identity_file=str(key))
    host, info = remote_host.execute_remote_up(cfg, detach=True)
    assert seen["detach"] is True and info == record and host.public_ip == "kvm-01"


def test_status_reads_this_targets_own_files_on_the_plans_host(monkeypatch, tmp_path):
    key = tmp_path / "id"
    key.write_text("KEY\n")
    seen = {}

    def fake_status(cfg, **kw):
        seen.update(kw)
        return {"state": "running", "pid": 7}

    monkeypatch.setattr(remote_host, "remote_up_status", fake_status)
    cfg = _cfg(host="kvm-01", ssh_user="ops", identity_file=str(key))
    assert remote_host.status(cfg, lines=9)["state"] == "running"
    # Nothing provisioned this host, so it comes from the plan, not from saved AWS state.
    assert seen["host"].public_ip == "kvm-01" and seen["log_name"] == "remote"
    assert seen["ssh_user"] == "ops" and seen["identity_file"] == str(key)
    assert seen["lines"] == 9


def test_the_status_script_reads_one_targets_files():
    from rodeo.providers.remote_up import _status_script

    aws, remote = _status_script(), _status_script("remote")
    assert 'log="$d/aws-up.log"' in aws and 'pidf="$d/aws-up.pid"' in aws
    assert 'log="$d/remote-up.log"' in remote and 'exitf="$d/remote-up.exit"' in remote
    assert "@BASE@" not in remote


def test_remote_target_needs_no_provider_block():
    """The paths remote shares with aws read provider: but must not require it."""
    from rodeo.providers.remote_up import _fleet_inventory_for, _provider_cfg

    cfg = {"name": "lab", "deployment_target": "remote", "remote_host": {"host": "kvm-01"}}
    assert "lab_dir" not in _provider_cfg(cfg)  # no raise, nothing invented
    host = remote_host.host_from_cfg(cfg)
    inv, fh = _fleet_inventory_for(cfg, host, ssh_user="ops", identity_file="/k")
    assert inv.defaults["ssh_user"] == "ops" and fh.public_ip == "kvm-01"


def test_aws_target_still_requires_a_provider_block():
    from rodeo.providers.remote_up import _provider_cfg

    with pytest.raises(ConfigError, match="requires provider"):
        _provider_cfg({"name": "lab", "deployment_target": "aws"})


def test_remote_control_plane_resolves_secrets_before_validating(monkeypatch, tmp_path):
    """Loading without secrets left ??key placeholders and validate_config refused the plan."""
    from rodeo.commands import up_cmd

    seen = {}

    def fake_load(name, **kw):
        seen.update(kw)
        raise ConfigError("stop here")

    monkeypatch.setattr(up_cmd, "load_config", fake_load)
    with pytest.raises(SystemExit):
        up_cmd._remote_control_plane_deploy(tmp_path, profile=None)
    assert seen.get("secrets") == "all"


# --- the lab player on the KVM host --------------------------------------------------

def _chapter_lab(tmp_path, name="lab"):
    lab = tmp_path / name
    (lab / "story").mkdir(parents=True)
    (lab / "story" / "01-hello.md").write_text("# Hello\n")
    (lab / "checks").mkdir()
    (lab / "checks" / "check-hello.sh").write_text("#!/bin/sh\nexit 0\n")
    return lab


def test_the_player_is_installed_where_the_lab_lands(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(remote_host, "run_remote_up", lambda cfg, host, **kw: seen.update(kw))
    lab = _chapter_lab(tmp_path)
    # No lab_dir in the plan: the host's default, the same one run_remote_up ships to.
    remote_host.execute_remote_up(_cfg(host="kvm-01"), plan_dir=lab)
    assert seen["player"] == f"rodeo player setup --chapters {remote_host.DEFAULT_LAB_DIR}"


def test_a_lab_with_no_chapters_gets_no_remote_player(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(remote_host, "run_remote_up", lambda cfg, host, **kw: seen.update(kw))
    bare = tmp_path / "bare"
    bare.mkdir()
    remote_host.execute_remote_up(_cfg(host="kvm-01", lab_dir="/srv/lab"), plan_dir=bare)
    assert seen["player"] == ""


def test_execute_remote_up_sends_the_player_with_the_deploy(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(remote_host, "run_remote_up", lambda cfg, host, **kw: seen.update(kw))
    lab = _chapter_lab(tmp_path)
    remote_host.execute_remote_up(_cfg(host="kvm-01", lab_dir="/srv/lab"), plan_dir=lab)
    assert seen["player"] == "rodeo player setup --chapters /srv/lab"


def test_a_deploy_without_the_lab_sends_no_player(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(remote_host, "run_remote_up", lambda cfg, host, **kw: seen.update(kw))
    remote_host.execute_remote_up(_cfg(host="kvm-01"), plan_dir=None)
    assert seen["player"] == ""


def test_the_remote_script_runs_the_player_after_up_as_one_job():
    player = "rodeo player setup --chapters /srv/lab"
    script = remote_up_script(lab_dir="/srv/lab", profile=None, target="baremetal",
                              log_name="remote", player=player)
    # Both steps are one command, so the job's log and exit code cover the player too.
    assert f"sh -c 'rodeo up --yes --no-tmux --dir /srv/lab --target baremetal && {player}'" in script
    assert '</dev/null >>"$log" 2>&1 &' in script


def test_the_remote_script_without_a_player_is_the_deploy_alone():
    script = remote_up_script(lab_dir="/srv/lab", profile=None, target="baremetal")
    assert "rodeo up --yes --no-tmux --dir /srv/lab --target baremetal " in script
    assert "sh -c " not in script and "player setup" not in script


# What travels with a lab: the plan files plus the rodeo's own chapters, for any host
# rodeo up ships a lab to.

def _shipped(lab):
    import base64
    import io
    import tarfile

    from rodeo.providers.remote_up import pack_plan_files

    raw = base64.b64decode(pack_plan_files(lab))
    with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
        return sorted(tar.getnames())


def test_a_lab_ships_its_chapters_and_their_scripts(tmp_path):
    lab = _chapter_lab(tmp_path)
    (lab / "rodeo-plan.yaml").write_text("name: ride\ntype: rancher\n")
    (lab / "definition.yaml").write_text("apiVersion: 1.0\n")
    assert _shipped(lab) == ["checks/check-hello.sh", "definition.yaml", "rodeo-plan.yaml",
                             "story/01-hello.md"]


def test_a_lab_ships_the_player_yaml_it_carries(tmp_path):
    # The authored file says what the student UI shows: the player on the host must read the
    # same one a player installed here would (rodeo.player.profile.load_lab).
    lab = _chapter_lab(tmp_path)
    (lab / "rodeo-plan.yaml").write_text("name: ride\ntype: rancher\n")
    (lab / "player.yaml").write_text("title: Ride\n")
    assert "player.yaml" in _shipped(lab)


def test_a_symlink_in_the_lab_never_travels(tmp_path):
    lab = _chapter_lab(tmp_path)
    secret = tmp_path / "secret"
    secret.write_text("not yours\n")
    (lab / "story" / "02-link.md").symlink_to(secret)
    assert "story/02-link.md" not in _shipped(lab)


def test_chapters_too_heavy_to_ship_are_refused(tmp_path, monkeypatch):
    from rodeo.providers import remote_up

    monkeypatch.setattr(remote_up, "_MAX_DIR_BYTES", 1024 * 1024)
    lab = _chapter_lab(tmp_path)
    (lab / "story" / "02-big.md").write_text("x" * 2 * 1024 * 1024)
    with pytest.raises(ConfigError, match=r"weigh 2.0 MiB, more than the 1 MiB"):
        remote_up.pack_plan_files(lab)
