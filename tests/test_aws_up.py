"""Tests for deployment_target: aws and single-host remote_up orchestration."""
from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from rodeo.config import ConfigError, load_config, validate_config
from rodeo.providers.aws import AwsHostProvider
from rodeo.providers.base import SINGLE_HOST_ID, ProvisionedHost
from rodeo.install_source import (
    DEFAULT_INSTALL_URL as _DEFAULT_INSTALL,
    bootstrap_fragment,
    install_url_for_ref,
    resolve_install_source,
)
from rodeo.providers.remote_up import (
    destroy_primary,
    execute_aws_up,
    provision_primary,
    remote_up_script,
    save_aws_host_state,
)
from tests.test_providers_aws import _FakeEC2


def _aws_plan(tmp_path: Path) -> Path:
    lab = tmp_path / "lab"
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text(
        textwrap.dedent(
            """
            type: suse-virt
            name: aws-demo
            deployment_target: aws
            credentials:
              harvester_os_password: "secret"
              harvester_admin_password: "secret"
              rancher_admin_password: "secret"
              harvester_token: "token-token-token"
            provider:
              type: aws
              region: eu-central-1
              instance_type: m7i.metal-24xl
              ami: ami-abc
              key_name: rodeo
              subnet_id: subnet-1
              security_group_ids: [sg-1]
              identity_file: /tmp/key.pem
              ssh_user: ec2-user
            """
        )
    )
    return lab


def test_validate_aws_requires_provider(tmp_path, monkeypatch):
    monkeypatch.setattr("rodeo.providers.remote_up.on_ec2", lambda **_k: False)
    lab = tmp_path / "lab"
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text(
        textwrap.dedent(
            """
            type: suse-virt
            name: x
            deployment_target: aws
            credentials:
              harvester_os_password: "s"
              harvester_admin_password: "s"
              rancher_admin_password: "s"
              harvester_token: "tok"
            """
        )
    )
    cfg = load_config(config_dir=str(lab))
    with pytest.raises(ConfigError, match="provider:"):
        validate_config(cfg)


def test_validate_aws_ok(tmp_path, monkeypatch):
    monkeypatch.setattr("rodeo.providers.remote_up.on_ec2", lambda **_k: False)
    lab = _aws_plan(tmp_path)
    cfg = load_config(config_dir=str(lab))
    validate_config(cfg)


def test_remote_up_script_keeps_the_aws_target():
    """The remote must run --target aws, not --target baremetal.

    This test previously asserted the opposite. On EC2, up_cmd detects IMDS and
    takes the local-deploy path either way, but only "aws" keeps
    deployment_target: aws in the plan — which is what makes apply_host_context
    raise disk_gb to the aws floor and set storage.backend: nvme so kvm_host
    mounts the instance store. Phase behaviour is baremetal regardless, via
    up_cmd's local_target.

    With baremetal the remote seeded a plain baremetal lab (disk_gb 250) on the
    10 GB root EBS and preflight failed — "need ~520 GB, have 7 GB free" — with
    a 3.4 TB NVMe sitting unmounted beside it.
    """
    script = remote_up_script(lab_dir="/root/lab", profile="harvester")
    assert "--target aws" in script
    assert "--target baremetal" not in script
    assert "--profile harvester" in script
    assert "install.sh" in script
    assert 'wait "$rp"; ec=$?' in script
    assert "AWS_UP_EXIT:$ec" in script


def test_remote_up_script_creates_the_log_dir_before_logging():
    """rodeo logs into $HOME/.rodeo/logs, which does not exist on a fresh
    host: rodeo creates it on first run, and that run is the one being logged."""
    script = remote_up_script(lab_dir="/root/lab", profile="test")
    assert 'mkdir -p "$HOME/.rodeo/logs"' in script
    assert script.index('mkdir -p "$HOME/.rodeo/logs"') < script.index('>>"$log"')


def test_remote_up_script_does_not_hand_the_ssh_channel_to_rodeo():
    """Live-caught 2026-11-18: with rodeo piped into tee, a process the deploy
    left behind kept the pipe, so the laptop's SSH session never closed after
    the host finished. rodeo now writes to the log and the session follows it
    with tail --pid, which ends when rodeo does."""
    script = remote_up_script(lab_dir="/root/lab", profile="test")
    assert "| tee" not in script
    assert '</dev/null >>"$log" 2>&1 & rp=$!' in script
    assert 'tail -c "+$off" --pid="$rp" -f "$log"' in script


def _run_script_with_fake_rodeo(tmp_path, body: str) -> subprocess.CompletedProcess:
    """Run the real remote script under bash, with a fake rodeo on PATH and the
    bootstrap stubbed out (it would curl install.sh)."""
    import os

    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    fake = bindir / "rodeo"
    fake.write_text(f"#!/bin/bash\n{body}\n")
    fake.chmod(0o755)
    script = remote_up_script(lab_dir=str(tmp_path / "lab"), profile="test")
    script = script.replace(bootstrap_fragment(install_url=_DEFAULT_INSTALL, ref=None), "true")
    env = {**os.environ, "HOME": str(tmp_path), "PATH": f"{bindir}:{os.environ['PATH']}"}
    return subprocess.run(
        ["bash", "-c", script], env=env, capture_output=True, text=True, timeout=30
    )


@pytest.mark.skipif(sys.platform != "linux", reason="GNU tail/stat, as on the lab host")
def test_remote_up_script_returns_when_rodeo_ends_despite_a_leftover_child(tmp_path):
    """The 2026-11-18 hang: a child of the deploy keeps stdout open. The session
    must still end when rodeo ends, with rodeo's exit code and only this run's log."""
    (tmp_path / ".rodeo" / "logs").mkdir(parents=True)
    (tmp_path / ".rodeo" / "logs" / "aws-up.log").write_text("old run\n")
    proc = _run_script_with_fake_rodeo(
        tmp_path, "echo deploying; (sleep 60 &) ; sleep 1; echo done; exit 3"
    )
    assert proc.returncode == 3
    assert "deploying" in proc.stdout and "done" in proc.stdout
    assert "old run" not in proc.stdout
    assert "AWS_UP_EXIT:3" in proc.stdout
    assert not (tmp_path / ".rodeo" / "logs" / "aws-up.pid").exists()


@pytest.mark.skipif(sys.platform != "linux", reason="GNU tail/stat, as on the lab host")
def test_remote_up_script_refuses_a_second_deploy_while_one_runs(tmp_path):
    """rodeo outlives a lost session now, so a re-run must not race it."""
    logs = tmp_path / ".rodeo" / "logs"
    logs.mkdir(parents=True)
    running = subprocess.Popen(["bash", "-c", "exec -a rodeo-up sleep 30"])
    try:
        (logs / "aws-up.pid").write_text(f"{running.pid}\n")
        proc = _run_script_with_fake_rodeo(tmp_path, "echo SHOULD-NOT-RUN; exit 0")
    finally:
        running.kill()
    assert proc.returncode == 75
    assert "SHOULD-NOT-RUN" not in proc.stdout
    assert "already running" in proc.stderr


@pytest.mark.skipif(sys.platform != "linux", reason="GNU tail/stat, as on the lab host")
def test_remote_up_script_ignores_a_stale_pid_file(tmp_path):
    logs = tmp_path / ".rodeo" / "logs"
    logs.mkdir(parents=True)
    (logs / "aws-up.pid").write_text("999999999\n")
    proc = _run_script_with_fake_rodeo(tmp_path, "echo ran; exit 0")
    assert proc.returncode == 0
    assert "ran" in proc.stdout


def test_remote_up_script_without_a_ref_leaves_an_existing_install_alone():
    """No ref = no version change. Same stance as `clean --refresh`: never move
    a pinned host's rodeo out from under it unasked."""
    script = remote_up_script(lab_dir="/root/lab", profile="test")
    assert "if ! command -v rodeo >/dev/null 2>&1; then" in script
    # The first install asks for main (a checkout between releases), only
    # inside the guard: an existing install is never reset.
    assert "bash -s -- --ref main; fi;" in script
    assert script.count("--ref") == 1


def test_remote_up_script_with_a_ref_always_reinstalls():
    """A ref must reach an *already bootstrapped* host.

    The bootstrap used to be guarded by `command -v rodeo`, so a host
    provisioned before a commit kept running the code it was first installed
    with — pushing to main changed nothing, and the deploy silently tested
    stale code. With a ref the installer runs unconditionally and install.sh
    hard-resets the checkout.
    """
    script = remote_up_script(lab_dir="/root/lab", profile="test", ref="feat/x")
    assert "bash -s -- --ref feat/x" in script
    assert "command -v rodeo >/dev/null 2>&1" not in script
    # The install must still be verified before rodeo is invoked.
    assert script.index("--ref feat/x") < script.index("command -v rodeo >/dev/null")


def test_ref_is_shell_quoted():
    script = remote_up_script(lab_dir="/root/lab", profile="test", ref="v0.15.0")
    assert "; rm -rf" not in script
    with pytest.raises(ConfigError, match="invalid rodeo-cli ref"):
        resolve_install_source({"type": "aws"}, ref="main; rm -rf /")


@pytest.mark.parametrize("bad", ["", "  ", "-x", "a..b", "feat/../../etc"])
def test_resolve_install_source_rejects_hostile_refs(bad, monkeypatch):
    monkeypatch.setattr("rodeo.install_source._local_version", lambda: "0.0.0-dev")
    monkeypatch.setattr("rodeo.install_source._source_checkout", lambda: None)
    if not bad.strip():
        # Blank is "no ref", not an error.
        assert resolve_install_source({"type": "aws"}, ref=bad)[1] is None
        return
    with pytest.raises(ConfigError):
        resolve_install_source({"type": "aws"}, ref=bad)


def test_installer_is_fetched_from_the_same_ref_it_installs():
    """install.sh and the code it checks out must not disagree — fetching the
    installer from main while checking out a branch reintroduces the bug in a
    subtler form."""
    url, ref = resolve_install_source({"type": "aws"}, ref="feat/x")
    assert ref == "feat/x"
    assert url == install_url_for_ref("feat/x")
    assert "/feat/x/install.sh" in url


def test_explicit_install_url_wins_over_the_ref():
    """A configured install_url means a fork or an air-gapped mirror; the ref
    still gets passed to it."""
    url, ref = resolve_install_source(
        {"type": "aws", "install_url": "https://mirror.internal/install.sh"},
        ref="v0.15.0",
    )
    assert url == "https://mirror.internal/install.sh"
    assert ref == "v0.15.0"


def test_rodeo_repo_on_github_moves_the_installer_url(monkeypatch):
    from rodeo.install_source import default_install_url, repo_url

    monkeypatch.setattr("rodeo.install_source._local_version", lambda: "0.0.0-dev")

    monkeypatch.setattr("rodeo.install_source._source_checkout", lambda: None)
    monkeypatch.setenv("RODEO_REPO", "https://github.com/fork/rodeo-cli.git")
    assert repo_url() == "https://github.com/fork/rodeo-cli.git"
    assert install_url_for_ref("dev") == (
        "https://raw.githubusercontent.com/fork/rodeo-cli/dev/install.sh"
    )
    assert resolve_install_source({"type": "aws"}) == (
        "https://raw.githubusercontent.com/fork/rodeo-cli/main/install.sh", None
    )
    assert default_install_url().endswith("/fork/rodeo-cli/main/install.sh")


def test_install_url_template_override(monkeypatch):
    from rodeo.install_source import INSTALL_URL_TEMPLATE

    monkeypatch.setenv("RODEO_REPO", "https://git.internal/rodeo-cli.git")
    assert install_url_for_ref("v1") == INSTALL_URL_TEMPLATE.format(ref="v1")
    monkeypatch.setenv("RODEO_INSTALL_URL_TEMPLATE", "https://mirror.internal/{ref}/install.sh")
    assert install_url_for_ref("v1") == "https://mirror.internal/v1/install.sh"
    monkeypatch.setenv("RODEO_INSTALL_URL_TEMPLATE", "https://mirror.internal/install.sh")
    with pytest.raises(ConfigError):
        install_url_for_ref("v1")


def test_bootstrap_forwards_rodeo_repo(monkeypatch):
    from rodeo.install_source import bootstrap_fragment

    assert "RODEO_REPO" not in bootstrap_fragment(install_url="https://x/install.sh", ref="main")
    monkeypatch.setenv("RODEO_REPO", "https://github.com/fork/rodeo-cli.git")
    frag = bootstrap_fragment(install_url="https://x/install.sh", ref="main")
    assert "| RODEO_REPO=https://github.com/fork/rodeo-cli.git bash -s -- --ref main" in frag
    assert "RODEO_REPO=https://github.com/fork/rodeo-cli.git bash -s -- --ref main;" in bootstrap_fragment(
        install_url="https://x/install.sh"
    )


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("0.25.1", "v0.25.1"),
        ("1.0.0", "v1.0.0"),
        ("0.0.0-dev", None),
        ("0.26.0rc1", None),
        ("0.25.1.dev3+g1234abc", None),
    ],
)
def test_release_ref_only_for_plain_releases(version, expected, monkeypatch):
    from rodeo.install_source import release_ref

    monkeypatch.setattr("rodeo.install_source._local_version", lambda: version)

    monkeypatch.setattr("rodeo.install_source._source_checkout", lambda: None)
    assert release_ref() == expected


def _git(root, *args):
    import subprocess

    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t", "PATH": __import__("os").environ["PATH"],
                        "HOME": str(root)})


def test_a_checkout_pins_only_when_head_is_on_a_release_tag(tmp_path, monkeypatch):
    """An editable install's metadata goes stale after git pull (a checkout at
    0.24.0 reported 0.22.0), so a checkout is judged by git, not by metadata."""
    from rodeo.install_source import release_ref

    _git(tmp_path, "init", "-q")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "one")
    _git(tmp_path, "tag", "v0.25.1")
    monkeypatch.setattr("rodeo.install_source._source_checkout", lambda: tmp_path)
    monkeypatch.setattr("rodeo.install_source._local_version", lambda: "0.22.0")
    assert release_ref() == "v0.25.1"
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "two")
    assert release_ref() is None
    _git(tmp_path, "tag", "v0.26.0-rc1")
    assert release_ref() is None


def test_a_release_pins_the_host_to_its_own_tag(monkeypatch):
    """Without --ref the host used to install main, so a laptop on a tagged
    release deployed whatever main held that day."""
    monkeypatch.setattr("rodeo.install_source._local_version", lambda: "0.25.1")
    monkeypatch.setattr("rodeo.install_source._source_checkout", lambda: None)
    url, ref = resolve_install_source({"type": "aws"})
    assert ref == "v0.25.1"
    assert url == install_url_for_ref("v0.25.1")
    script = remote_up_script(lab_dir="/root/lab", profile="test", install_url=url, ref=ref)
    assert "--ref v0.25.1" in script


def test_an_explicit_ref_beats_the_release_tag(monkeypatch):
    monkeypatch.setattr("rodeo.install_source._local_version", lambda: "0.25.1")
    monkeypatch.setattr("rodeo.install_source._source_checkout", lambda: None)
    assert resolve_install_source({"type": "aws"}, ref="feat/x")[1] == "feat/x"
    assert resolve_install_source({"type": "aws", "ref": "main"})[1] == "main"


def test_provider_ref_is_honoured_and_the_flag_beats_it():
    assert resolve_install_source({"type": "aws", "ref": "v0.15.0"})[1] == "v0.15.0"
    assert resolve_install_source({"type": "aws", "ref": "v0.15.0"}, ref="main")[1] == "main"


def test_execute_aws_up_passes_the_ref_to_the_remote_script(monkeypatch, tmp_path):
    """End of the plumbing: --ref must actually land in the SSH command."""
    from rodeo.providers import remote_up as mod

    seen: dict[str, object] = {}

    def _fake_run_remote(inv, fh, argv, timeout=None):
        seen["argv"] = argv
        return type("R", (), {"ok": True, "rc": 0, "stdout": "AWS_UP_EXIT:0\n", "stderr": ""})()

    monkeypatch.setattr(mod, "run_remote", _fake_run_remote)
    monkeypatch.setattr(mod, "rodeo_state_dir", lambda: tmp_path / "state")
    monkeypatch.setattr(mod, "resolve_ssh_identity", lambda *a, **k: str(tmp_path / "id_ed25519"))

    host = ProvisionedHost(
        id=SINGLE_HOST_ID,
        ssh={"host": "1.2.3.4", "user": "ec2-user"},
        public_ip="1.2.3.4",
        provider_id="i-0abc",
        labels={},
    )
    mod.run_remote_up({"name": "lab", "provider": {"type": "aws"}}, host, ref="feat/x")
    argv = seen["argv"]
    assert argv[:4] == ["sudo", "-n", "bash", "-lc"]
    assert "--ref feat/x" in argv[4]


def test_the_cloud_instance_installs_the_player_for_a_lab_with_chapters(monkeypatch, tmp_path):
    """A cloud lab that carries its own chapters gets the player on the instance, chained
    into the same remote job as `deployment_target: remote` (issue #204)."""
    from rodeo.providers import remote_up as mod

    seen: dict[str, object] = {}
    monkeypatch.setattr(mod, "resolve_install_source", lambda cfg, ref=None: ("https://x", None))
    monkeypatch.setattr(mod, "provision_primary", lambda cfg, **kw: ProvisionedHost(
        id=SINGLE_HOST_ID, ssh={"host": "1.2.3.4", "user": "ec2-user"}, public_ip="1.2.3.4",
        provider_id="i-0abc", labels={}))
    monkeypatch.setattr(mod, "run_remote_up", lambda cfg, host, **kw: seen.update(kw) or None)

    lab = tmp_path / "ride"
    (lab / "story").mkdir(parents=True)
    (lab / "story" / "01-hello.md").write_text("# Hello\n")
    cfg = {"name": "lab", "provider": {"type": "aws", "lab_dir": "/srv/lab"}}
    execute_aws_up(cfg, profile="rancher", plan_dir=lab)
    # The base profile's authored player.yaml wins where it has one; the lab dir named here
    # is the one on the instance, not the operator's copy.
    assert seen["player"] == "rodeo player setup --profile rancher --chapters /srv/lab"

    seen.clear()
    execute_aws_up({"name": "lab", "provider": {"type": "aws"}}, profile="rancher", plan_dir=None)
    assert seen["player"] == ""


def test_a_bad_ref_fails_before_anything_is_provisioned(tmp_path):
    """An i7i costs $1.70/hr. A typo'd ref must be rejected before launch, not
    after the instance is up and billing."""
    lab = _aws_plan(tmp_path)
    cfg = load_config(config_dir=str(lab))
    called: list[str] = []

    def _boom(name):
        called.append(name)
        raise AssertionError("provider must not be reached with an invalid ref")

    with pytest.raises(ConfigError, match="invalid rodeo-cli ref"):
        execute_aws_up(cfg, profile="test", ref="not a ref", get_provider_fn=_boom)
    assert called == []


def test_up_cmd_exposes_ref():
    from rodeo.commands.up_cmd import up_cmd

    params = {p.name for p in up_cmd.params}
    assert "ref" in params, "rodeo up must expose --ref for the AWS remote bootstrap"


def test_on_ec2_imdsv2(monkeypatch):
    from rodeo.providers import remote_up as mod

    calls: list[str] = []

    class _Resp:
        def __init__(self, body: bytes = b"", status: int = 200):
            self._body = body
            self.status = status

        def read(self):
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        calls.append(url)
        if url.endswith("/api/token"):
            return _Resp(b"tok-123")
        if "meta-data" in url:
            assert req.headers.get("X-aws-ec2-metadata-token") == "tok-123"
            return _Resp(b"ami-id\n")
        raise AssertionError(url)

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(mod, "_on_ec2_dmi", lambda: False)
    assert mod.on_ec2(timeout=0.1) is True
    assert any("/api/token" in c for c in calls)


def test_on_ec2_dmi_fallback(monkeypatch):
    from pathlib import Path

    from rodeo.providers import remote_up as mod

    monkeypatch.setattr(mod, "_on_ec2_imds", lambda timeout=0.4: False)

    def fake_read(self, *a, **k):
        if str(self).endswith("product_uuid"):
            return "EC2deadbeef\n"
        raise OSError("missing")

    monkeypatch.setattr(Path, "read_text", fake_read)
    assert mod.on_ec2() is True


def test_provision_primary_and_execute(tmp_path, monkeypatch):
    lab = _aws_plan(tmp_path)
    cfg = load_config(config_dir=str(lab))
    validate_config(cfg)
    fake = _FakeEC2()
    provider = AwsHostProvider(ec2_client=fake, sleep=lambda s: None)
    ssh_dir = tmp_path / "managed-ssh"
    monkeypatch.setattr("rodeo.paths.rodeo_ssh_dir", lambda: ssh_dir)
    monkeypatch.setattr("rodeo.ssh_key.rodeo_ssh_dir", lambda: ssh_dir)
    monkeypatch.setattr(
        "rodeo.providers.aws.AwsHostProvider._wait_ssh",
        lambda *a, **k: None,
    )
    monkeypatch.setattr("rodeo.providers.aws.AwsHostProvider._wait_repos", lambda *a, **k: None)
    monkeypatch.setattr("rodeo.providers.aws.plant_rodeo_ssh_key", lambda *a, **k: None)
    monkeypatch.setattr(
        "rodeo.providers.remote_up.run_remote",
        lambda *a, **k: type(
            "R",
            (),
            {"ok": True, "rc": 0, "stdout": "AWS_UP_EXIT:0\n", "stderr": ""},
        )(),
    )
    # state dir under tmp
    monkeypatch.setattr(
        "rodeo.providers.remote_up.rodeo_state_dir",
        lambda: tmp_path / "state",
    )

    host = execute_aws_up(
        cfg,
        profile="harvester",
        get_provider_fn=lambda name: provider,
    )
    assert host.id == SINGLE_HOST_ID
    assert host.provider_id == "i-00000001"
    assert fake.instances

    # destroy
    results = destroy_primary(cfg, get_provider_fn=lambda name: provider)
    assert results[0].ok
    assert fake.terminated == ["i-00000001"]


def test_destroy_cli_requires_cloud_flag(tmp_path):
    lab = _aws_plan(tmp_path)
    from rodeo.cli import cli

    result = CliRunner().invoke(cli, ["destroy", "--config-dir", str(lab)])
    assert result.exit_code == 2
    assert "--cloud" in result.output


def test_destroy_cli_yes(tmp_path, monkeypatch):
    lab = _aws_plan(tmp_path)
    fake = _FakeEC2()
    provider = AwsHostProvider(ec2_client=fake, sleep=lambda s: None)
    ssh_dir = tmp_path / "managed-ssh"
    monkeypatch.setattr("rodeo.paths.rodeo_ssh_dir", lambda: ssh_dir)
    monkeypatch.setattr("rodeo.ssh_key.rodeo_ssh_dir", lambda: ssh_dir)
    monkeypatch.setattr(
        "rodeo.providers.remote_up.get_provider",
        lambda name: provider,
    )
    # seed a tagged instance via provision
    cfg = load_config(config_dir=str(lab))
    monkeypatch.setattr(
        "rodeo.providers.aws.AwsHostProvider._wait_ssh",
        lambda *a, **k: None,
    )
    monkeypatch.setattr("rodeo.providers.aws.AwsHostProvider._wait_repos", lambda *a, **k: None)
    monkeypatch.setattr("rodeo.providers.aws.plant_rodeo_ssh_key", lambda *a, **k: None)
    monkeypatch.setattr(
        "rodeo.providers.remote_up.rodeo_state_dir",
        lambda: tmp_path / "state",
    )
    provision_primary(cfg, get_provider_fn=lambda name: provider)

    from rodeo.cli import cli

    result = CliRunner().invoke(
        cli,
        ["destroy", "--cloud", "--yes", "--config-dir", str(lab)],
    )
    assert result.exit_code == 0, result.output
    assert fake.terminated == ["i-00000001"]


def test_save_aws_host_state(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "rodeo.providers.remote_up.rodeo_state_dir",
        lambda: tmp_path / "state",
    )
    host = ProvisionedHost(
        id="primary",
        ssh="1.2.3.4",
        public_ip="1.2.3.4",
        provider_id="i-abc",
        labels={"provider": "aws"},
    )
    path = save_aws_host_state("aws-demo", host)
    data = yaml.safe_load(path.read_text())
    assert data["provider_id"] == "i-abc"
    assert data["public_ip"] == "1.2.3.4"


def test_aws_target_needs_no_provider_block_when_on_ec2(monkeypatch):
    """On the EC2 host itself, deployment_target: aws must validate without a
    provider: block.

    The remote deploy keeps target aws so host_context applies the aws
    adaptation (disk_gb floor, storage.backend: nvme). It has no provider block
    — the laptop holds that — and demanding one made the remote deploy fail
    with "deployment_target: aws requires a provider: block" on a host that was
    already provisioned and had nothing left to acquire.
    """
    from rodeo import config as cfgmod

    monkeypatch.setattr("rodeo.providers.remote_up.on_ec2", lambda **_k: True)
    cfgmod._validate_aws_provider({"deployment_target": "aws"})  # must not raise

    # Off EC2 (the laptop control plane) it is still required.
    monkeypatch.setattr("rodeo.providers.remote_up.on_ec2", lambda **_k: False)
    with pytest.raises(cfgmod.ConfigError, match="requires a provider"):
        cfgmod._validate_aws_provider({"deployment_target": "aws"})


# --- the local plan reaches the host -----------------------------------------


def _fake_host() -> ProvisionedHost:
    return ProvisionedHost(
        id=SINGLE_HOST_ID,
        ssh={"host": "1.2.3.4", "user": "ec2-user"},
        public_ip="1.2.3.4",
        provider_id="i-0abc",
        labels={},
    )


def test_remote_up_script_unpacks_the_plan_before_the_bootstrap():
    # install.sh runs from a pipe and may read stdin: the plan must be off
    # stdin before it starts.
    script = remote_up_script(lab_dir="/root/lab", profile="test", ship_plan=True)
    unpack = script.index("base64 -d | tar -C /root/lab")
    assert unpack < script.index("install.sh") < script.index("rodeo up ")


def test_remote_up_script_without_a_plan_reads_no_stdin():
    script = remote_up_script(lab_dir="/root/lab", profile="test")
    assert "base64" not in script and "tar " not in script


def test_run_remote_up_ships_the_local_plan(monkeypatch, tmp_path):
    """Live-caught 2026-10-14: edition: opensource in the local plan, but the
    host seeded the bundled example (edition: product) and failed in vms."""
    import base64
    import io
    import tarfile

    from rodeo.providers import remote_up as mod

    lab = tmp_path / "lab"
    lab.mkdir()
    plan = (
        "name: x\nedition: opensource\ncredentials:\n"
        '  rancher_admin_password: "??rancher_admin_password"\n'
        '  harvester_token: "??harvester_token"\n'
        '  bmc_password: "??bmc_password"\n'
    )
    (lab / "rodeo-plan.yaml").write_text(plan)
    (lab / "definition.yaml").write_text("vms: []\n")
    (lab / ".rodeo-secrets.yaml").write_text("bmc_password: s3cret\n")
    seen: dict[str, object] = {}

    def _fake_run_remote(inv, fh, argv, timeout=None, stdin=None):
        seen["argv"], seen["stdin"] = argv, stdin
        return type("R", (), {"ok": True, "rc": 0, "stdout": "AWS_UP_EXIT:0\n", "stderr": ""})()

    monkeypatch.setattr(mod, "run_remote", _fake_run_remote)
    monkeypatch.setattr(mod, "rodeo_state_dir", lambda: tmp_path / "state")
    monkeypatch.setattr(mod, "rodeo_secrets_path", lambda: tmp_path / "secrets.yaml")
    monkeypatch.setattr(mod, "resolve_ssh_identity", lambda *a, **k: str(tmp_path / "id_ed25519"))
    (tmp_path / "secrets.yaml").write_text(
        'rancher_admin_password: "global"\nharvester_token: t\nscc_regcode: REG-123\n'
    )
    mod.run_remote_up({"name": "lab", "provider": {"type": "aws"}}, _fake_host(), plan_dir=lab)

    assert "base64 -d | tar" in seen["argv"][4]
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode(seen["stdin"]))) as tar:
        members = {m.name: m for m in tar.getmembers()}
        assert set(members) == {"rodeo-plan.yaml", "definition.yaml", ".rodeo-shipped-secrets.yaml"}
        assert all(m.mode == 0o600 and m.uid == 0 for m in members.values())
        assert tar.extractfile("rodeo-plan.yaml").read() == plan.encode()
        shipped = yaml.safe_load(tar.extractfile(".rodeo-shipped-secrets.yaml").read())
    # Referenced global and lab secrets both travel, so laptop and host share
    # one set; scc_regcode is not referenced by the plan and stays home.
    assert shipped == {"rancher_admin_password": "global", "harvester_token": "t",
                       "bmc_password": "s3cret"}


def _packed_secrets(lab) -> dict | None:
    import base64
    import io
    import tarfile

    from rodeo.providers.remote_up import pack_plan_files

    raw = base64.b64decode(pack_plan_files(lab, with_secrets=True))
    with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
        if ".rodeo-shipped-secrets.yaml" not in tar.getnames():
            return None
        return yaml.safe_load(tar.extractfile(".rodeo-shipped-secrets.yaml").read())


def test_only_referenced_secrets_are_shipped(monkeypatch, tmp_path):
    """The whole ~/.rodeo/secrets.yaml (SCC regcode, other labs' passwords,
    cloud keys) must not reach the lab host: only what the plan uses."""
    from rodeo.providers import remote_up as mod

    monkeypatch.setattr(mod, "rodeo_secrets_path", lambda: tmp_path / "secrets.yaml")
    (tmp_path / "secrets.yaml").write_text(
        "scc_regcode: REG-SECRET\nother_lab_password: nope\n"
        "rancher_admin_password: shared\naws_secret_access_key: AKIA\n"
    )
    lab = tmp_path / "lab"
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text(
        "name: x\ncredentials:\n"
        '  rancher_admin_password: "??rancher_admin_password"\n'
        '  harvester_os_password: "??harvester_os_password"\n'
        '  from_env: "??env:HOME"\n'
    )
    (lab / ".rodeo-secrets.yaml").write_text("harvester_os_password: per-lab\nunused_lab_key: x\n")

    assert mod.referenced_secret_keys(lab) == {"rancher_admin_password", "harvester_os_password"}
    assert _packed_secrets(lab) == {"rancher_admin_password": "shared",
                                    "harvester_os_password": "per-lab"}


def test_no_referenced_secrets_ships_no_secrets_file(monkeypatch, tmp_path):
    from rodeo.providers import remote_up as mod

    monkeypatch.setattr(mod, "rodeo_secrets_path", lambda: tmp_path / "secrets.yaml")
    (tmp_path / "secrets.yaml").write_text("scc_regcode: REG-SECRET\n")
    lab = tmp_path / "lab"
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text("name: x\n")
    assert _packed_secrets(lab) is None


def test_placeholder_inside_plan_jinja_is_found(monkeypatch, tmp_path):
    """Keys come from the plan as rendered, like the host will load it."""
    from rodeo.providers import remote_up as mod

    monkeypatch.setattr(mod, "rodeo_secrets_path", lambda: tmp_path / "secrets.yaml")
    (tmp_path / "secrets.yaml").write_text("rancher_admin_password: shared\nscc_regcode: R\n")
    lab = tmp_path / "lab"
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text(
        "name: x\ncredentials:\n"
        "{% for k in ['rancher_admin_password'] %}"
        '  {{ k }}: "??{{ k }}"\n'
        "{% endfor %}"
    )
    assert _packed_secrets(lab) == {"rancher_admin_password": "shared"}


def test_local_secrets_lab_file_wins_over_global(monkeypatch, tmp_path):
    """Same precedence as config.load_config: the lab's own file overrides."""
    from rodeo.providers import remote_up as mod

    monkeypatch.setattr(mod, "rodeo_secrets_path", lambda: tmp_path / "secrets.yaml")
    (tmp_path / "secrets.yaml").write_text("rancher_admin_password: global\nharvester_token: t\n")
    lab = tmp_path / "lab"
    lab.mkdir()
    assert mod.local_secrets(lab) == {"rancher_admin_password": "global", "harvester_token": "t"}
    (lab / ".rodeo-secrets.yaml").write_text("rancher_admin_password: per-lab\n")
    assert mod.local_secrets(lab)["rancher_admin_password"] == "per-lab"


def test_shipped_secrets_become_the_hosts_secrets_file(monkeypatch, tmp_path):
    """Live-caught 2026-11-11: the host generated its own Rancher password, so
    the one in the laptop's ~/.rodeo/secrets.yaml did not log in. Run the
    script's own unpack step and check the host ends up with the laptop's file."""
    import shutil
    import subprocess

    if not all(shutil.which(c) for c in ("base64", "tar", "install")):
        pytest.skip("base64/tar/install not available")
    from rodeo.providers import remote_up as mod

    monkeypatch.setattr(mod, "rodeo_secrets_path", lambda: tmp_path / "secrets.yaml")
    (tmp_path / "secrets.yaml").write_text("rancher_admin_password: from-laptop\n")
    lab = tmp_path / "lab"
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text(
        'name: x\ncredentials:\n  rancher_admin_password: "??rancher_admin_password"\n'
    )
    host_lab, host_home = tmp_path / "host-lab", tmp_path / "host-home"
    host_home.mkdir()
    script = mod.remote_up_script(lab_dir=str(host_lab), profile="rancher", ship_plan=True)
    unpack = script.split(mod.bootstrap_fragment(install_url=mod._DEFAULT_INSTALL, ref=None))[0]
    unpack = unpack.removeprefix("set -euo pipefail; ")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(host_home)}
    subprocess.run(["bash", "-c", "set -eu; " + unpack + "true"],
                   input=mod.pack_plan_files(lab, with_secrets=True),
                   text=True, check=True, env=env)
    got = host_home / ".rodeo" / "secrets.yaml"
    assert yaml.safe_load(got.read_text()) == {"rancher_admin_password": "from-laptop"}
    assert oct(got.stat().st_mode & 0o777) == "0o600"
    assert not (host_lab / ".rodeo-shipped-secrets.yaml").exists()
    assert (host_lab / "rodeo-plan.yaml").exists()


def test_packed_plan_unpacks_with_the_scripts_own_commands(tmp_path):
    import shutil
    import subprocess

    if not (shutil.which("base64") and shutil.which("tar")):
        pytest.skip("base64/tar not available")
    from rodeo.providers.remote_up import pack_plan_files

    lab = tmp_path / "lab"
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text("edition: opensource\n")
    dest = tmp_path / "host-lab"
    dest.mkdir()
    # GNU coreutils spells decode -d; macOS base64 accepts -d too.
    subprocess.run(
        ["bash", "-c", f"base64 -d | tar -C {dest} --no-same-owner -xf -"],
        input=pack_plan_files(lab), text=True, check=True,
    )
    assert (dest / "rodeo-plan.yaml").read_text() == "edition: opensource\n"
    assert not (dest / "definition.yaml").exists()


def test_up_cmd_hands_its_lab_to_the_remote():
    import inspect

    from rodeo.commands import up_cmd

    assert "plan_dir=lab" in inspect.getsource(up_cmd)


def test_remote_up_trusts_the_shipped_lab_before_up():
    """The laptop only ships a lab it trusts; the host trusts that copy, then runs up."""
    from rodeo.providers.remote_up import remote_up_script

    script = remote_up_script(lab_dir="/root/lab", profile="test", ship_plan=True)
    assert "rodeo trust --yes --config-dir /root/lab" in script
    assert script.index("rodeo trust --yes") < script.index("rodeo up --yes")


def test_aws_laptop_path_refuses_untrusted_lab(tmp_path, monkeypatch, capsys):
    """up --target aws on the laptop loads the lab with secrets="all" before provisioning."""
    import pytest as _pytest

    from rodeo.commands import up_cmd

    lab = tmp_path / "clone"
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text("deployment_target: aws\n")
    with _pytest.raises(SystemExit):
        up_cmd._aws_control_plane_deploy(lab, profile=None, instance_tier=None, assume_yes=True)
    assert "not trusted" in " ".join(capsys.readouterr().out.split())
