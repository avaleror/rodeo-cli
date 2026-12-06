"""_deploy_gitea's git dependency on Leap Micro 6.2 (transactional, no zypper installs)."""
from __future__ import annotations

import subprocess

from rodeo.engine.rancher import RancherPhase


def _cfg():
    return {
        "network": {"vip": "10.0.0.10", "rancher_ip": "10.0.0.9",
                    "gateway": "10.0.0.1", "dns_domain": "lab.example"},
        "credentials": {
            "harvester_admin_password": "x",
            "rancher_admin_password": "x",
            "gitea_admin_password": "gitea-x",
        },
        "vms": {"rancher": {}},
    }


def _captured_gitea_script():
    phase = RancherPhase(_cfg())
    captured = {}

    def fake_run(cmd, **kw):
        captured["script"] = kw.get("input", "")
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    phase._run = fake_run
    gen = phase._deploy_gitea()
    try:
        while True:
            next(gen)
    except StopIteration:
        pass
    return captured["script"]


def test_no_zypper_install_git_on_transactional_leap_micro():
    """Regression: `zypper install git` silently no-ops on Leap Micro 6.2's
    transactional-update image (exit 0, "please use transactional-update...",
    git still absent) — confirmed live. Every subsequent bare `git` call must
    not depend on git being installed on the host."""
    script = _captured_gitea_script()
    assert "zypper install" not in script


def test_git_wrapper_runs_containerized_with_host_networking():
    """git must run via a throwaway container (podman is already required/working
    for Gitea itself) with --network host — the git push targets
    http://localhost:3000/..., which only resolves to the host's Gitea container
    if the git container shares the host's network namespace."""
    script = _captured_gitea_script()
    assert "git() {" in script
    wrapper_line = next(line for line in script.splitlines() if "docker.io/alpine/git" in line)
    assert "--network host" in wrapper_line


def test_git_wrapper_does_not_double_up_the_entrypoint():
    """Regression: docker.io/alpine/git's own image config sets
    ENTRYPOINT ["git"] (confirmed live via the registry API) — passing "git" a
    second time as the first arg makes the container run `git git -C ... init`,
    which fails ("'git' is not a git command. See 'git --help'.")."""
    script = _captured_gitea_script()
    wrapper_line = next(line for line in script.splitlines() if "docker.io/alpine/git" in line)
    assert wrapper_line.rstrip().endswith('docker.io/alpine/git:latest "$@"')


def test_git_dash_c_calls_reference_the_same_mounted_path():
    """The EIB_REPO volume must be mounted at the identical host path so the
    existing `git -C "$EIB_REPO" ...` calls need no changes to work inside
    the wrapper's container."""
    script = _captured_gitea_script()
    assert 'podman run --rm --network host -v "$EIB_REPO:$EIB_REPO:Z"' in script
    assert 'git -C "$EIB_REPO" init' in script
    assert 'git -C "$EIB_REPO" push -u origin HEAD:main' in script


def test_gitea_container_replace_and_idempotent_setup_calls():
    """Regression: a retry after a later step fails (e.g. the git push) leaves
    the gitea container running under the same name — confirmed live
    ("container name 'gitea' is already in use"). gitea-data is a named
    volume, so a --replace'd container keeps prior state (admin user, migrated
    repos), meaning admin-user-create and the two repo-creation calls also
    need to tolerate "already exists" rather than aborting the whole script."""
    script = _captured_gitea_script()
    assert "podman run -d --name gitea --replace" in script
    assert 'admin user create \\\n  --username "$GITEA_USER" --password "$GITEA_PASS" \\\n  --email gitea@rodeo.local --admin --must-change-password=false \\\n  || echo' in script
    assert '"repo_name":"alien-geeko"' in script
    lines = script.splitlines()
    migrate_idx = next(i for i, line in enumerate(lines) if "repos/migrate" in line)
    migrate_block = "\n".join(lines[migrate_idx:migrate_idx + 12])
    assert 'if [ "$RC" = "409" ]' in migrate_block
    assert "exit 1" in migrate_block
    eib_idx = next(i for i, line in enumerate(lines) if '"name":"eib-config"' in line)
    eib_block = "\n".join(lines[eib_idx:eib_idx + 10])
    assert 'if [ "$RC" = "409" ]' in eib_block
    assert "exit 1" in eib_block


def test_repo_creation_only_tolerates_409_not_every_error():
    """Regression: the blanket `|| echo "already exists"` on eib-config
    creation masked a real 403 (missing write:user token scope) as if it were
    a harmless conflict — the actual error only surfaced several steps later
    as a confusing git-push 403 instead of at its real source. Both
    repo-creation calls must check the HTTP status explicitly and exit 1 on
    anything that isn't 200/201/409 — not just any nonzero curl exit."""
    script = _captured_gitea_script()
    assert "write:user" in script
    assert script.count('if [ "$RC" = "409" ]') == 2


def test_edge_nodes_also_trust_the_students_own_vm_key(monkeypatch):
    """edge3/edge4 are built by the student from these definitions: the player
    terminal cannot read root's host key, so the student's VM key goes in too."""
    from rodeo.engine.rancher import content

    monkeypatch.setattr(content, "student_vm_pubkey", lambda key=None: "ssh-ed25519 AAAA student@lab-vms")
    script = _captured_gitea_script()
    assert "STUDENTKEY='ssh-ed25519 AAAA student@lab-vms'" in script
    assert script.index("HOSTKEY=") < script.index("STUDENTKEY=") < script.index('git -C "$EIB_REPO" init')


def test_student_vm_pubkey_is_read_never_made(tmp_path):
    """Instruqt and self-serve labs have no player key: nothing is made, so
    their edge3/edge4 definitions keep only the host key."""
    from rodeo.engine.rancher.content import student_vm_pubkey

    key = tmp_path / "student-vm-key"
    assert student_vm_pubkey(key) == ""
    assert not key.exists() and not tmp_path.joinpath("student-vm-key.pub").exists()


def test_student_vm_pubkey_is_type_and_key_only(tmp_path):
    from rodeo.engine.rancher.content import student_vm_pubkey

    key = tmp_path / "k"
    key.with_name("k.pub").write_text("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIB+x/y= student@lab-vms\n")
    assert student_vm_pubkey(key) == "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIB+x/y="
    key.with_name("k.pub").write_text('ssh-ed25519 AAAA"; rm -rf / #\n')
    assert student_vm_pubkey(key) == "ssh-ed25519 AAAA"


def test_no_player_key_leaves_the_definitions_alone(monkeypatch):
    from rodeo.engine.rancher import content

    monkeypatch.setattr(content, "student_vm_pubkey", lambda key=None: "")
    assert "STUDENTKEY=''" in _captured_gitea_script()


def test_gitea_admin_never_shares_rancher_password():
    """Gitea is a player tab: a resolved Rancher password without a distinct
    gitea_admin_password fails closed (no silent share, no fixed gitea-lab)."""
    from rodeo.config import ConfigError

    cfg = _cfg()
    cfg["credentials"]["rancher_admin_password"] = "Generated-Rancher-Pw-9"  # gitleaks:allow
    del cfg["credentials"]["gitea_admin_password"]
    try:
        RancherPhase(cfg)
        raise AssertionError("expected ConfigError")
    except ConfigError as exc:
        assert "gitea_admin_password" in str(exc)
    cfg["credentials"]["gitea_admin_password"] = "Own-Gitea-Pw-7"  # gitleaks:allow
    assert RancherPhase(cfg).gitea_password == "Own-Gitea-Pw-7"
    cfg["credentials"]["gitea_admin_password"] = "Generated-Rancher-Pw-9"  # gitleaks:allow
    try:
        RancherPhase(cfg)
        raise AssertionError("expected ConfigError for shared password")
    except ConfigError as exc:
        assert "must differ" in str(exc)


def test_existing_gitea_admin_gets_this_labs_password():
    """An admin kept in gitea-data from an older deploy still has its old
    password: the script sets the current one before asking for a token."""
    script = _captured_gitea_script()
    change = script.index("gitea admin user change-password")
    assert "--must-change-password=false" in script[change:script.index("\n", change + 200)]
    assert change < script.index("/tokens")
    assert "gitea-lab" not in script
