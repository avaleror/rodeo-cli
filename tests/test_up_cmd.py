"""rodeo up — the on-ramp flow (engine + host mocked)."""
from __future__ import annotations

import atexit

import pytest
import yaml
from click.testing import CliRunner

from rodeo.commands import up_cmd as up_mod

from tests._util import plain_output


@pytest.fixture(autouse=True)
def _mocked_host_is_a_kvm_host(monkeypatch):
    """The mocked host below is a SLES 16 KVM host, whatever runs the tests
    (macOS, Ubuntu CI). The OS check itself is covered in test_hostos.py."""
    monkeypatch.setattr("rodeo.hostos.kvm_host_problem", lambda **kw: "")


def _ready_host():
    return {
        "is_root": True, "pkg_mgr": "zypper", "has_kvm": True, "nested": True,
        "ram_total_gib": 64, "ram_avail_gib": 64, "cpus": 32,
        "image_dir": "/var/lib/libvirt/images", "disk_free_gib": 900,
        "core_tools": {"ansible-playbook": True, "ansible-galaxy": True, "kubectl": True},
        "optional_tools": {"virsh": True, "ssh": True},
    }


def test_up_no_deploy_seeds_and_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(up_mod, "detect_host", _ready_host)
    lab = tmp_path / "labs" / "demo"

    result = CliRunner().invoke(
        up_mod.up_cmd,
        ["--no-deploy", "--yes", "--profile", "test", "--dir", str(lab)],
    )
    assert result.exit_code == 0, result.output

    plan = lab / "rodeo-plan.yaml"
    assert plan.exists()
    data = yaml.safe_load(plan.read_text())
    assert data["deployment_target"] == "baremetal"
    assert data["credentials"]["harvester_os_password"].startswith("??")
    assert not data["credentials"]["harvester_os_password"].startswith("??env:")

    # Secrets generated silently in the (isolated) home — no env/source needed.
    assert (tmp_path / ".rodeo" / "secrets.yaml").exists()
    assert "Ready" in result.output


def test_up_target_instruqt_written_to_plan(tmp_path, monkeypatch):
    monkeypatch.setattr(up_mod, "detect_host", _ready_host)
    lab = tmp_path / "labs" / "iq"

    result = CliRunner().invoke(
        up_mod.up_cmd,
        ["--no-deploy", "--yes", "--profile", "test", "--dir", str(lab), "--target", "instruqt"],
    )
    assert result.exit_code == 0, result.output
    data = yaml.safe_load((lab / "rodeo-plan.yaml").read_text())
    assert data["deployment_target"] == "instruqt"


def test_up_target_auto_detect_baremetal(tmp_path, monkeypatch):
    monkeypatch.setattr(up_mod, "detect_host", _ready_host)
    monkeypatch.setattr(up_mod, "_detect_target", lambda: "baremetal")
    lab = tmp_path / "labs" / "bm"

    result = CliRunner().invoke(
        up_mod.up_cmd,
        ["--no-deploy", "--yes", "--profile", "test", "--dir", str(lab)],
    )
    assert result.exit_code == 0, result.output
    data = yaml.safe_load((lab / "rodeo-plan.yaml").read_text())
    assert data["deployment_target"] == "baremetal"


def test_up_uses_existing_lab(tmp_path, monkeypatch):
    monkeypatch.setattr(up_mod, "detect_host", _ready_host)
    from rodeo.labseed import seed_lab
    lab = seed_lab("test", tmp_path / "existing")

    result = CliRunner().invoke(
        up_mod.up_cmd, ["--no-deploy", "--yes", "--dir", str(lab)]
    )
    assert result.exit_code == 0, result.output
    assert "Using existing lab" in result.output


def test_up_existing_lab_target_written_back(tmp_path, monkeypatch):
    """--target on a re-run of an existing lab must be persisted to the plan."""
    monkeypatch.setattr(up_mod, "detect_host", _ready_host)
    from rodeo.labseed import seed_lab
    lab = seed_lab("test", tmp_path / "existing", deployment_target="baremetal")

    result = CliRunner().invoke(
        up_mod.up_cmd,
        ["--no-deploy", "--yes", "--dir", str(lab), "--target", "instruqt"],
    )
    assert result.exit_code == 0, result.output
    data = yaml.safe_load((lab / "rodeo-plan.yaml").read_text())
    assert data["deployment_target"] == "instruqt"


def test_up_existing_lab_no_prompt_for_known_target(tmp_path, monkeypatch):
    """Re-running on an existing lab must not prompt for target (avoids EOFError)."""
    monkeypatch.setattr(up_mod, "detect_host", _ready_host)
    from rodeo.labseed import seed_lab
    lab = seed_lab("test", tmp_path / "existing", deployment_target="instruqt")

    # No --yes and no input — if a prompt fires it would cause an error.
    result = CliRunner().invoke(
        up_mod.up_cmd,
        ["--no-deploy", "--dir", str(lab)],
        input="",
    )
    assert result.exit_code == 0, result.output
    assert "Where is this running?" not in result.output


def test_up_deploys_when_root(tmp_path, monkeypatch):
    monkeypatch.setattr(up_mod, "detect_host", _ready_host)
    monkeypatch.setattr(up_mod, "is_root", lambda: True)
    monkeypatch.setattr(up_mod, "run_preflight", lambda cfg, root: True)

    captured = {}

    def fake_exec(cfg, root, **kwargs):
        captured["name"] = cfg["name"]
        captured["reconcile"] = kwargs.get("reconcile", True)
        return 0

    monkeypatch.setattr(up_mod, "execute_deploy", fake_exec)
    lab = tmp_path / "labs" / "deployme"

    result = CliRunner().invoke(
        up_mod.up_cmd, ["--yes", "--no-tmux", "--profile", "test", "--dir", str(lab)]
    )
    assert result.exit_code == 0, result.output
    assert captured.get("name") == "deployme"
    assert captured.get("reconcile") is True


def test_infer_lab_profile_prefers_longest_match(tmp_path):
    """Live-caught 2026-09-14: a plan named 'virt-workshop-2n-rodeo'
    must infer 'virt-workshop-2n', not 'virt-workshop' — the shorter
    name is also a substring of the longer one, and dict insertion order
    used to pick it first, silently provisioning the wrong (more expensive)
    instance type on any resume that doesn't pass --profile explicitly."""
    lab = tmp_path / "some-dir-name"
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text("name: virt-workshop-2n-rodeo\n")
    assert up_mod._infer_lab_profile(lab) == "virt-workshop-2n"


def test_infer_lab_profile_single_match_unaffected(tmp_path):
    lab = tmp_path / "some-dir-name"
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text("name: virt-workshop-rodeo\n")
    assert up_mod._infer_lab_profile(lab) == "virt-workshop"


def test_infer_lab_profile_dir_name_exact_match_wins_immediately(tmp_path):
    lab = tmp_path / "virt-workshop-2n"
    lab.mkdir()
    assert up_mod._infer_lab_profile(lab) == "virt-workshop-2n"


def test_up_registers_ownership_fixup_when_already_root_via_sudo_user(tmp_path, monkeypatch):
    """AWS remote deploy enters up_cmd already root via an outer `sudo -n bash
    -lc "rodeo up ..."` (see providers/remote_up.py) — rodeo itself is never
    the process sudo launched, so ensure_root()'s own relaunch (and the
    ownership-fixup atexit it would register) never runs. up_cmd must
    register the same hook directly in this case, or ~/.rodeo stays
    root-owned forever after an AWS deploy."""
    monkeypatch.setattr(up_mod, "detect_host", _ready_host)
    monkeypatch.setattr(up_mod, "is_root", lambda: True)
    monkeypatch.setattr(up_mod, "run_preflight", lambda cfg, root: True)
    monkeypatch.setattr(up_mod, "execute_deploy", lambda cfg, root, **kwargs: 0)
    monkeypatch.setenv("SUDO_USER", "ec2-user")

    registered = []
    monkeypatch.setattr(atexit, "register", lambda fn: registered.append(fn))

    lab = tmp_path / "labs" / "aws-style"
    result = CliRunner().invoke(
        up_mod.up_cmd, ["--yes", "--no-tmux", "--profile", "test", "--dir", str(lab)]
    )
    assert result.exit_code == 0, result.output
    assert up_mod.fix_invoking_ownership in registered


def test_up_no_fixup_when_already_root_no_sudo_user(tmp_path, monkeypatch):
    """Genuinely root with no invoking user (no SUDO_USER) — nothing to hand
    back, so no hook should be registered."""
    monkeypatch.setattr(up_mod, "detect_host", _ready_host)
    monkeypatch.setattr(up_mod, "is_root", lambda: True)
    monkeypatch.setattr(up_mod, "run_preflight", lambda cfg, root: True)
    monkeypatch.setattr(up_mod, "execute_deploy", lambda cfg, root, **kwargs: 0)
    monkeypatch.delenv("SUDO_USER", raising=False)

    registered = []
    monkeypatch.setattr(atexit, "register", lambda fn: registered.append(fn))

    lab = tmp_path / "labs" / "plain-root"
    result = CliRunner().invoke(
        up_mod.up_cmd, ["--yes", "--no-tmux", "--profile", "test", "--dir", str(lab)]
    )
    assert result.exit_code == 0, result.output
    assert registered == []


def test_up_no_reconcile_opt_out(tmp_path, monkeypatch):
    monkeypatch.setattr(up_mod, "detect_host", _ready_host)
    monkeypatch.setattr(up_mod, "is_root", lambda: True)
    monkeypatch.setattr(up_mod, "run_preflight", lambda cfg, root: True)

    captured = {}

    def fake_exec(cfg, root, **kwargs):
        captured["reconcile"] = kwargs.get("reconcile")
        return 0

    monkeypatch.setattr(up_mod, "execute_deploy", fake_exec)
    lab = tmp_path / "labs" / "norec"

    result = CliRunner().invoke(
        up_mod.up_cmd,
        ["--yes", "--no-tmux", "--no-reconcile", "--profile", "test", "--dir", str(lab)],
    )
    assert result.exit_code == 0, result.output
    assert captured.get("reconcile") is False


def test_up_with_custom_profile_deploys_in_place(tmp_path, monkeypatch):
    monkeypatch.setattr(up_mod, "detect_host", _ready_host)
    from rodeo.labseed import scaffold_profile
    scaffold_profile("mycustom", from_base="rancher")

    result = CliRunner().invoke(
        up_mod.up_cmd, ["--no-deploy", "--yes", "--profile", "mycustom"]
    )
    assert result.exit_code == 0, result.output
    out = plain_output(result.output)
    assert "custom profile 'mycustom'" in out
    # In-place: the profile dir under ~/.rodeo/profiles is the lab.
    unwrapped = out.replace("\n", "")
    assert str(tmp_path / ".rodeo" / "profiles" / "mycustom") in unwrapped


def test_up_unknown_profile_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(up_mod, "detect_host", _ready_host)
    result = CliRunner().invoke(
        up_mod.up_cmd, ["--no-deploy", "--yes", "--profile", "ghost"]
    )
    assert result.exit_code == 1
    assert "rodeo new ghost" in result.output


def test_up_offers_install_when_deps_missing(tmp_path, monkeypatch):
    host = _ready_host()
    host["has_kvm"] = False
    host["core_tools"]["kubectl"] = False
    monkeypatch.setattr(up_mod, "detect_host", lambda *a, **k: host)

    # Decline the install prompt -> command stops with guidance.
    result = CliRunner().invoke(
        up_mod.up_cmd, ["--no-deploy", "--dir", str(tmp_path / "l"), "--target", "baremetal"],
        input="n\n",
    )
    assert result.exit_code == 1
    assert "install-deps" in result.output


def test_infer_lab_profile_maps_old_plan_names(tmp_path):
    """Labs seeded before the 2026-11-13 rename keep the old plan name."""
    lab = tmp_path / "some-dir-name"
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text("name: virt-workshop-aws-2n-rodeo\n")
    assert up_mod._infer_lab_profile(lab) == "virt-workshop-2n"
    (lab / "rodeo-plan.yaml").write_text("name: virt-workshop-aws-rodeo\n")
    assert up_mod._infer_lab_profile(lab) == "virt-workshop"


def test_aws_host_adds_profile_extras_to_a_shipped_plan(tmp_path, monkeypatch):
    """On the EC2 host the laptop ships only rodeo-plan.yaml: the bundled
    profile's custom/ and checks/ must still reach the lab, and the lab must
    stay trusted (the remote script trusts it before rodeo up)."""
    from rodeo.config import is_lab_trusted, trust_lab
    from rodeo.labseed import example_dir

    monkeypatch.setattr(up_mod, "detect_host", _ready_host)
    monkeypatch.setattr(up_mod, "on_cloud_host", lambda *a, **k: True)
    lab = tmp_path / "rodeo-lab"
    lab.mkdir()
    plan = (example_dir("virt-workshop") / "rodeo-plan.yaml").read_text()
    (lab / "rodeo-plan.yaml").write_text(plan)
    trust_lab(lab)

    result = CliRunner().invoke(
        up_mod.up_cmd,
        ["--no-deploy", "--yes", "--profile", "virt-workshop", "--dir", str(lab), "--target", "aws"],
    )
    assert result.exit_code == 0, result.output
    assert (lab / "custom" / "scripts" / "70-webserver-prod.sh").is_file()
    assert (lab / "checks" / "check-exercise-1.sh").is_file()
    assert is_lab_trusted(lab)


def test_up_profile_again_keeps_an_existing_lab_trusted(tmp_path, monkeypatch):
    """Re-running rodeo up --profile <name> on a trusted lab must not cost it
    its trust when rodeo itself adds a file the profile gained since."""
    from rodeo.config import is_lab_trusted, trust_lab

    monkeypatch.setattr(up_mod, "detect_host", _ready_host)
    monkeypatch.setattr(up_mod, "_default_labs_root", lambda: tmp_path / "rodeo-labs")
    args = ["--no-deploy", "--yes", "--profile", "rancher", "--name", "again"]
    assert CliRunner().invoke(up_mod.up_cmd, args).exit_code == 0
    lab = tmp_path / "rodeo-labs" / "again"
    (lab / "player.yaml").unlink()
    trust_lab(lab)

    result = CliRunner().invoke(up_mod.up_cmd, args)
    assert result.exit_code == 0, result.output
    assert (lab / "player.yaml").is_file()
    assert is_lab_trusted(lab)


# --- the lab player: a deploy of a lab that carries its own chapters ends with it -----

def _player_runs(monkeypatch):
    """What `rodeo up` runs to install the player, as argv lists."""
    ran: list[list[str]] = []
    monkeypatch.setattr(up_mod.subprocess, "call", lambda argv: ran.append(argv) or 0)
    monkeypatch.setattr(up_mod, "find_rodeo_bin", lambda: "/usr/local/bin/rodeo")
    return ran


def _said(capsys):
    """What the deploy printed, as one line: rich wraps at the console width."""
    return " ".join(plain_output(capsys.readouterr().out).split())


def _chapters(lab):
    (lab / "story").mkdir(parents=True, exist_ok=True)
    (lab / "story" / "01-hello.md").write_text("# Hello\n\nRide on.\n")
    return lab


def test_a_deploy_of_a_lab_with_chapters_ends_with_the_player(tmp_path, monkeypatch):
    monkeypatch.setattr(up_mod, "detect_host", _ready_host)
    monkeypatch.setattr(up_mod, "is_root", lambda: True)
    monkeypatch.setattr(up_mod, "run_preflight", lambda cfg, root: True)
    monkeypatch.setattr(up_mod, "execute_deploy", lambda cfg, root, **kwargs: 0)
    ran = _player_runs(monkeypatch)
    lab = tmp_path / "labs" / "ride"

    seeded = CliRunner().invoke(
        up_mod.up_cmd, ["--no-deploy", "--yes", "--profile", "test", "--dir", str(lab)])
    assert seeded.exit_code == 0, seeded.output
    from rodeo.config import trust_lab

    _chapters(lab)
    trust_lab(lab)  # the chapters are the operator's own edit to a seeded lab
    result = CliRunner().invoke(up_mod.up_cmd, ["--yes", "--no-tmux", "--dir", str(lab)])

    assert result.exit_code == 0, result.output
    assert ran == [["/usr/local/bin/rodeo", "player", "setup", "--chapters", str(lab)]]


def test_a_lab_with_no_chapters_of_its_own_installs_no_player(tmp_path, monkeypatch):
    ran = _player_runs(monkeypatch)
    bare = tmp_path / "bare"
    bare.mkdir()
    up_mod._install_player({"name": "ride"}, bare)
    assert ran == []


def test_a_plan_that_asks_for_no_player_gets_none(tmp_path, monkeypatch):
    ran = _player_runs(monkeypatch)
    up_mod._install_player({"name": "ride", "player": False}, _chapters(tmp_path / "ride"))
    assert ran == []


def test_a_player_block_the_plan_got_wrong_does_not_fail_the_deploy(tmp_path, monkeypatch, capsys):
    ran = _player_runs(monkeypatch)
    up_mod._install_player({"name": "ride", "player": {"domian": "a1.instruqt.io"}},
                           _chapters(tmp_path / "ride"))
    assert ran == []
    assert "unknown key" in _said(capsys)


def test_a_player_install_that_fails_leaves_the_lab_up(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(up_mod.subprocess, "call", lambda argv: 1)
    monkeypatch.setattr(up_mod, "find_rodeo_bin", lambda: "rodeo")
    up_mod._install_player({"name": "ride"}, _chapters(tmp_path / "ride"))
    out = _said(capsys)
    assert "not installed (exit 1)" in out and "player setup --chapters" in out


def test_an_instruqt_lab_is_told_what_its_track_config_still_needs(tmp_path, monkeypatch, capsys):
    # A student there reaches only the ports the track config declares as services, and a
    # name under the sandbox zone is the only one its proxy can serve.
    ran = _player_runs(monkeypatch)
    lab = _chapters(tmp_path / "ride")
    cfg = {"name": "ride", "deployment_target": "instruqt",
           "player": {"domain": "a1b2c3d4.instruqt.io"}}
    up_mod._install_player(cfg, lab)
    assert ran[0][3:6] == ["--domain", "a1b2c3d4.instruqt.io", "--label"]
    assert "declare one service per name above on host port 443" in _said(capsys)

    up_mod._install_player({"name": "ride", "deployment_target": "instruqt"}, lab)
    out = _said(capsys)
    assert "reachable from inside the sandbox only" in out
    assert "set player.domain in the plan to the sandbox zone" in out
