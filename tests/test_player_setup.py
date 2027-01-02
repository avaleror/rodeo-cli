"""rodeo player setup: rendered files and the install script (no root, no cloud)."""
from __future__ import annotations

import json
import re
import shlex
import subprocess

import pytest
from click.testing import CliRunner

from rodeo.player import setup as s
from rodeo.player.profile import PlayerProfile, PlayerUI

SHA = "77022fd" + "0" * 33


def _opts(**kw) -> s.SetupOptions:
    return s.SetupOptions(base="13-61-184-227.sslip.io", track_ref=SHA, **kw)


def test_sslip_base():
    assert s.sslip_base("13.61.184.227") == "13-61-184-227.sslip.io"
    with pytest.raises(ValueError):
        s.sslip_base("example.com")


def test_route_ipv4_reads_the_address_of_the_default_route(monkeypatch):
    out = "8.8.8.8 via 192.168.1.1 dev eth0 src 192.168.1.20 uid 0 \ncache\n"
    monkeypatch.setattr(s.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a[0], 0, out, ""))
    assert s.route_ipv4() == "192.168.1.20"


@pytest.mark.parametrize("result", [
    subprocess.CompletedProcess([], 2, "", "connect: Network is unreachable"),
    subprocess.CompletedProcess([], 0, "8.8.8.8 dev eth0 src\n", ""),
])
def test_route_ipv4_refuses_a_host_with_no_route_address(monkeypatch, result):
    monkeypatch.setattr(s.subprocess, "run", lambda *a, **k: result)
    with pytest.raises(ValueError, match="no IPv4 default route"):
        s.route_ipv4()


def test_route_ipv4_reports_a_host_where_ip_cannot_run(monkeypatch):
    def boom(*a, **k):
        raise FileNotFoundError("ip")

    monkeypatch.setattr(s.subprocess, "run", boom)
    with pytest.raises(ValueError, match="own address"):
        s.route_ipv4()


# A cloud that publishes an address 1:1 NAT keeps it off the instance's own interface, so
# each metadata server is asked before the host's own routing table.
@pytest.mark.parametrize("published", ["aws_public_ip", "gce_public_ip"])
def test_local_base_takes_the_cloud_public_ip_when_there_is_one(monkeypatch, published):
    def no_metadata():
        raise OSError("no metadata")

    for name in ("aws_public_ip", "gce_public_ip"):
        monkeypatch.setattr(s, name, no_metadata)
    monkeypatch.setattr(s, published, lambda: "13.49.73.246")
    monkeypatch.setattr(s, "route_ipv4", lambda: "192.168.1.20")
    assert s.local_base() == "13-49-73-246.sslip.io"


@pytest.mark.parametrize("failure", [OSError("no metadata"), ValueError("not an IPv4 address")])
def test_local_base_falls_back_to_this_hosts_own_address(monkeypatch, failure):
    def no_metadata():
        raise failure

    monkeypatch.setattr(s, "aws_public_ip", no_metadata)
    monkeypatch.setattr(s, "gce_public_ip", no_metadata)
    monkeypatch.setattr(s, "route_ipv4", lambda: "192.168.1.20")
    assert s.local_base() == "192-168-1-20.sslip.io"


@pytest.mark.parametrize("kw,match", [
    ({"track_ref": "main"}, "40-character"),
    ({"base": "Bad_Name"}, "DNS name"),
    ({"track_repo": "git@github.com:x/y.git"}, "https"),
    ({"profile": PlayerProfile("x", "X", "https://example.com/t.git",
                               (PlayerUI("hv", "HV", "evil.example:443", 8443),))}, "IP:port"),
])
def test_validation_refuses_bad_input(kw, match):
    base = {"base": "13-61-184-227.sslip.io", "track_ref": SHA}
    with pytest.raises(ValueError, match=match):
        s.SetupOptions(**{**base, **kw}).validate()


def test_the_player_config_is_what_the_player_reads():
    """The whole file: the player refuses a key it does not know, so none may slip in here."""
    student = "http://127.0.0.1:7682/healthz"
    assert s.player_config(_opts(sandbox_id="lab1")) == {
        "track_dir": "/var/lib/rodeo-player/track",
        "state_dir": "/var/lib/rodeo-player/state",
        "title": "SUSE Virtualization Rodeo",
        "listen": "127.0.0.1",
        "port": 8680,
        "sandbox_id": "lab1",
        "public_name": "13-61-184-227.sslip.io",
        "sites": {"8443": {"host": "hv.13-61-184-227.sslip.io", "upstream": "https://192.168.122.10:443"},
                  "30002": {"host": "rancher.13-61-184-227.sslip.io",
                            "upstream": "https://192.168.122.9:30002"}},
        "front": {"data_dir": "/var/lib/rodeo-player-front", "student_port": 7682},
        "check_timeout": 120,
        "probes": {"terminal": student, "editor": student},
        "track": True,
        "guide_url": "",
        "lab_tabs": [{"title": "SUSE Virtualization (Harvester)", "type": "service", "port": 8443},
                     {"title": "SUSE Rancher Prime", "type": "service", "port": 30002},
                     {"title": "Terminal", "type": "terminal"}],
        "credentials_file": "/var/lib/rodeo-player/credentials.json",
        "auth_file": "/var/lib/rodeo-player/auth.json",
        "kubeconfig": "/var/lib/rodeo-player/lab-kubeconfig",
        "root_tabs": False,
        "troubleshoot": False,
    }


def test_the_terminal_runs_as_the_student_on_loopback():
    unit = s.student_unit()
    assert "User=student" in unit.splitlines()
    # The program listens on loopback only; it takes no other address.
    assert f"ExecStart={s.PLAYER_BIN} student --port {s.STUDENT_PORT}" in unit.splitlines()
    assert "Restart=always" in unit  # the student can stop it


def test_the_front_door_is_unprivileged():
    unit = s.front_unit()
    assert "User=rodeo-player-front" in unit
    assert "AmbientCapabilities=CAP_NET_BIND_SERVICE" in unit and "NoNewPrivileges=yes" in unit


def test_install_script_verifies_pins_and_protects_the_track():
    text = s.install_script(_opts(), "/usr/local/bin/rodeo")
    assert re.fullmatch("[0-9a-f]{64}", s.PLAYER_SHA256)
    assert (f"/releases/download/v{s.PLAYER_VERSION}/suse-rodeo-player_{s.PLAYER_VERSION}_linux_amd64\n"
            f'  echo "{s.PLAYER_SHA256}  $WORK/player" | sha256sum -c') in text
    assert f"fetch -q --depth 1 https://github.com/SUSE-Technical-Marketing/suse-virt-rodeo.git {SHA}" in text
    assert f'[ "$(git -C {s.TRACK_DIR} rev-parse HEAD)" = {SHA} ]' in text
    assert f"chmod 700 {s.TRACK_DIR}" in text
    assert "student can read the rodeo key" in text
    assert f"install -m 640 -o root -g rodeo-student {s.PLAYER_KUBECONFIG}" in text
    assert s.player_config(_opts())["kubeconfig"] == str(s.PLAYER_KUBECONFIG)
    assert text.rstrip().endswith("echo PLAYER_INSTALLED") and "systemctl restart" not in text
    start = s.start_script(_opts())
    assert "systemctl restart $UNITS" in start and start.rstrip().endswith("echo PLAYER_UP")
    assert subprocess.run(["bash", "-n"], input=start, text=True).returncode == 0
    # A firewalld reload breaks the lab's DNAT access to :8443/:30002.
    assert not any("firewall-cmd" in ln and "--reload" in ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    assert "firewall-cmd -q --add-service=https && firewall-cmd -q --permanent --add-service=https" in text
    assert subprocess.run(["bash", "-n"], input=text, text=True).returncode == 0


def test_lab_passwords_reads_secrets_without_printing(tmp_path, monkeypatch):
    sec = tmp_path / "secrets.yaml"
    sec.write_text("rancher_admin_password: r-pw\nharvester_admin_password: h-pw\nother: x\n")
    monkeypatch.setattr(s, "_secrets_files", lambda user: [tmp_path / "missing.yaml", sec])
    assert s.lab_passwords("ec2-user") == {"RANCHER_PASSWORD": "r-pw", "HARVESTER_PASSWORD": "h-pw"}


def test_setup_needs_root(monkeypatch):
    from rodeo.commands.player_cmd import player_cmd

    monkeypatch.setattr("os.geteuid", lambda: 1000)
    res = CliRunner().invoke(player_cmd, ["setup", "--track-ref", SHA, "--base", "a.example.com"])
    assert res.exit_code != 0 and "sudo" in res.output


def test_player_is_a_registered_command():
    from click import Context

    from rodeo.cli import cli

    player = cli.get_command(Context(cli), "player")
    assert player is not None
    assert set(player.commands) == {"setup", "test", "link"}


def test_config_is_valid_json():
    json.loads(json.dumps(s.player_config(_opts())))


def test_player_unit_is_sandboxed_but_can_run_chapters():
    unit = s.player_unit()
    for line in ("ProtectSystem=strict", "NoNewPrivileges=yes", "CapabilityBoundingSet=",
                 "PrivateTmp=yes", "ProtectKernelModules=yes", "RestrictSUIDSGID=yes"):
        assert line in unit.splitlines(), line
    # Chapters need root's home (kubectl cache, ssh known_hosts) and the player state.
    assert f"ReadWritePaths={s.VAR} /root" in unit


def test_student_gets_the_lab_vm_key_never_roots():
    text = s.install_script(_opts(), "/usr/local/bin/rodeo")
    assert 'install -m 600 -o student -g "$SG" "$LABKEY" /home/student/.ssh/id_ed25519' in text
    assert 'cmp -s "$LABKEY" /root/.ssh/id_ed25519' in text
    assert "/root/.ssh/id_ed25519 /home/student" not in text


# ---------------------------------------------------------------- owned zone

PEM = ("-----BEGIN CERTIFICATE-----\nAAA\n-----END CERTIFICATE-----\n"
       "-----BEGIN CERTIFICATE-----\nBBB\n-----END CERTIFICATE-----\n"
       "-----BEGIN EC PRIVATE KEY-----\nKKK\n-----END EC PRIVATE KEY-----\n")  # gitleaks:allow (fake test key)


def _zone_opts(**kw) -> s.SetupOptions:
    return s.SetupOptions(base=s.domain_base("k7q2mx9a", "rodeocli.com"), track_ref=SHA,
                          domain="rodeocli.com", tls_pem=PEM, **kw)


def test_owned_zone_uses_flat_names_and_the_pushed_cert():
    opts = _zone_opts()
    opts.validate()
    assert opts.names == {"player": "k7q2mx9a.rodeocli.com", "hv": "hv-k7q2mx9a.rodeocli.com",
                          "rancher": "rancher-k7q2mx9a.rodeocli.com"}
    cfg = s.player_config(opts)
    assert "KKK" not in json.dumps(cfg) and "KKK" not in repr(opts)
    assert cfg["sites"]["8443"]["host"] == "hv-k7q2mx9a.rodeocli.com"
    # systemd's own copies, which only the front door's account can read.
    assert cfg["front"]["certificate"] == "/run/credentials/rodeo-player-front.service/cert"
    assert cfg["front"]["key"] == "/run/credentials/rodeo-player-front.service/key"
    unit = s.front_unit(opts)
    assert f"LoadCredential=key:{s.TLS_KEY}" in unit and f"LoadCredential=cert:{s.TLS_CERT}" in unit
    assert "LoadCredential" not in s.front_unit(_opts())
    script = s.install_script(opts, "/usr/local/bin/rodeo")
    assert "KKK" not in script
    assert subprocess.run(["bash", "-n"], input=script, text=True).returncode == 0


def test_install_tls_is_root_only(tmp_path):
    d = tmp_path / "tls"
    s.install_tls(PEM, d)
    assert (d / "cert").read_text().count("BEGIN CERTIFICATE") == 2
    assert "KKK" in (d / "key").read_text() and "CERTIFICATE" not in (d / "key").read_text()
    assert oct(d.stat().st_mode & 0o777) == "0o700"
    assert {oct((d / n).stat().st_mode & 0o777) for n in ("cert", "key")} == {"0o600"}


_CERT = "-----BEGIN CERTIFICATE-----\nAAA\n-----END CERTIFICATE-----\n"
_KEY = "-----BEGIN EC PRIVATE KEY-----\nKKK\n-----END EC PRIVATE KEY-----\n"  # gitleaks:allow (fake test key)


@pytest.mark.parametrize("pem", ["junk", _CERT, _KEY, _CERT + _KEY + _KEY])
def test_bad_tls_bundles_are_refused(pem):
    with pytest.raises(ValueError, match="TLS bundle"):
        s.split_pem(pem)


def test_label_and_domain_must_be_clean():
    with pytest.raises(ValueError):
        s.domain_base("Bad_Label", "rodeocli.com")
    with pytest.raises(ValueError, match="not under"):
        s.SetupOptions(base="x.other.com", track_ref=SHA, domain="rodeocli.com").validate()


def test_setup_cli_domain_needs_label_and_cert(monkeypatch):
    from rodeo.cli import cli

    monkeypatch.setattr("os.geteuid", lambda: 0)
    r = CliRunner().invoke(cli, ["player", "setup", "--track-ref", SHA, "--domain", "rodeocli.com"])
    assert r.exit_code != 0 and "--label" in r.output
    r = CliRunner().invoke(cli, ["player", "setup", "--track-ref", SHA, "--domain", "rodeocli.com",
                                 "--label", "k7q2mx9a"])
    assert r.exit_code != 0 and "--tls-stdin" in r.output


def test_lab_kubeconfig_prefers_the_invoking_users_home(tmp_path, monkeypatch):
    import pwd
    from types import SimpleNamespace

    fleet_home = tmp_path / "ec2-user"
    (fleet_home / ".rodeo").mkdir(parents=True)
    (fleet_home / ".rodeo" / "harvester-kubeconfig").write_text("apiVersion: v1\n")
    monkeypatch.setattr(pwd, "getpwnam", lambda u: SimpleNamespace(pw_dir=str(fleet_home)))
    root_home = tmp_path / "root"
    assert s.lab_kubeconfig("ec2-user", root_home) == fleet_home / ".rodeo" / "harvester-kubeconfig"
    monkeypatch.setattr(pwd, "getpwnam", lambda u: SimpleNamespace(pw_dir=str(tmp_path / "nobody")))
    with pytest.raises(RuntimeError, match="has rodeo up finished"):
        s.lab_kubeconfig("ec2-user", root_home)
    (root_home / ".rodeo").mkdir(parents=True)
    (root_home / ".rodeo" / "harvester-kubeconfig").write_text("root\n")
    assert s.lab_kubeconfig("ec2-user", root_home) == root_home / ".rodeo" / "harvester-kubeconfig"
    dest = tmp_path / "copy"
    s.install_kubeconfig(fleet_home / ".rodeo" / "harvester-kubeconfig", dest)
    assert dest.read_text() == "apiVersion: v1\n" and oct(dest.stat().st_mode & 0o777) == "0o600"


def test_root_gets_the_track_kubeconfig_only_when_missing(tmp_path):
    src = tmp_path / "ec2" / "kc"
    src.parent.mkdir()
    src.write_text("lab\n")
    dest = tmp_path / "root" / ".rodeo" / "harvester-kubeconfig"
    assert s.ensure_root_kubeconfig(src, dest) is True
    assert dest.read_text() == "lab\n" and oct(dest.stat().st_mode & 0o777) == "0o600"
    assert oct(dest.parent.stat().st_mode & 0o777) == "0o700"
    dest.write_text("root's own\n")
    assert s.ensure_root_kubeconfig(src, dest) is False
    assert dest.read_text() == "root's own\n"
    assert s.ensure_root_kubeconfig(dest, dest) is False


# ---------------------------------------------------------------- profiles without a track
def test_a_profile_without_a_track_installs_no_track_and_lists_its_tabs():
    from rodeo.player.profile import load

    opts = s.SetupOptions(base="13-61-184-227.sslip.io", track_ref="", profile=load("virt-workshop"))
    opts.validate()
    script = s.install_script(opts, "/usr/local/bin/rodeo")
    assert "git -C" not in script and f"install -d -m 700 {s.TRACK_DIR}" in script
    cfg = s.player_config(opts)
    assert cfg["track"] is False and cfg["guide_url"].startswith("https://")
    assert cfg["credentials_file"] == str(s.CREDENTIALS_FILE)
    assert [t["title"] for t in cfg["lab_tabs"]] == [
        "SUSE Virtualization (Harvester)", "SUSE Rancher Prime", "Terminal"]


def test_track_ref_rules_follow_the_profile():
    from rodeo.player.profile import load

    with pytest.raises(ValueError, match="drop --track-ref"):
        s.SetupOptions(base="13-61-184-227.sslip.io", track_ref=SHA, profile=load("virt-workshop")).validate()
    with pytest.raises(ValueError, match="40-character"):
        s.SetupOptions(base="13-61-184-227.sslip.io", track_ref="", profile=load("virt-rodeo")).validate()


def test_an_http_ui_is_reached_without_tls():
    from rodeo.player.profile import parse

    prof = parse("t", {"title": "T", "uis": [
        {"key": "rancher", "upstream": "192.168.122.10:30002", "tab_port": 30002},
        {"key": "console", "upstream": "192.168.122.21:30080", "tab_port": 30080, "scheme": "http"}]})
    sites = s.player_config(s.SetupOptions(base="13-61-184-227.sslip.io", track_ref="", profile=prof))["sites"]
    assert sites["30080"]["upstream"] == "http://192.168.122.21:30080"
    assert sites["30002"]["upstream"] == "https://192.168.122.10:30002"


def test_a_ui_with_lobby_false_is_not_probed():
    """A console the student brings up later must not hold the lobby."""
    from rodeo.player.profile import parse

    prof = parse("t", {"title": "T", "uis": [
        {"key": "rancher", "upstream": "192.168.122.10:30002", "tab_port": 30002},
        {"key": "console", "upstream": "192.168.122.21:30080", "tab_port": 30080, "scheme": "http",
         "lobby": False}]})
    opts = s.SetupOptions(base="13-61-184-227.sslip.io", track_ref="", profile=prof)
    cfg = s.player_config(opts)
    assert cfg["probes"]["30080"] == "", "the player probes every site that has no other probe"
    assert "30002" not in cfg["probes"]
    assert any(t.get("port") == 30080 for t in cfg["lab_tabs"])
    assert "30080" in cfg["sites"]


def test_credentials_come_from_secrets_and_are_written_root_only(tmp_path, monkeypatch):
    from rodeo.player.profile import load

    secrets = tmp_path / "secrets.yaml"
    secrets.write_text("harvester_admin_password: hv-pw\nrancher_admin_password: r-pw\n")
    monkeypatch.setattr(s, "_secrets_files", lambda sudo_user: [secrets])
    creds = s.lab_credentials(None, load("virt-workshop"))
    assert creds == [{"label": "SUSE Virtualization (Harvester)", "user": "admin", "password": "hv-pw"},
                     {"label": "SUSE Rancher Prime", "user": "admin", "password": "r-pw"}]
    dest = tmp_path / "credentials.json"
    s.write_credentials(creds, dest)
    assert oct(dest.stat().st_mode & 0o777) == "0o600"
    assert json.loads(dest.read_text()) == creds


def _vm_profile(**extra):
    from rodeo.player.profile import parse

    return parse("t", {"title": "T", "uis": [{"key": "rancher", "upstream": "192.168.122.9:30002",
                                               "tab_port": 30002}], **extra})


def test_student_libvirt_joins_the_group_and_sets_the_system_uri():
    opts = s.SetupOptions(base="13-61-184-227.sslip.io", track_ref="", profile=_vm_profile(student_libvirt=True))
    script = s.install_script(opts, "/usr/local/bin/rodeo")
    assert "usermod -a -G libvirt student" in script and "exit 4" in script
    assert "LIBVIRT_DEFAULT_URI=qemu:///system" in s.student_unit(opts)
    plain = s.SetupOptions(base="13-61-184-227.sslip.io", track_ref="", profile=_vm_profile())
    assert "usermod -a -G libvirt" not in s.install_script(plain, "/usr/local/bin/rodeo")
    assert "LIBVIRT_DEFAULT_URI" not in s.student_unit(plain)


def test_student_vm_access_gives_the_student_its_own_key_never_roots():
    opts = s.SetupOptions(base="13-61-184-227.sslip.io", track_ref="",
                          profile=_vm_profile(student_vm_access=["192.168.122.9", "192.168.122.20"]))
    script = s.install_script(opts, "/usr/local/bin/rodeo")
    assert f"VMKEY={s.STUDENT_VM_KEY}" in script and "the student VM key is root's key" in script
    assert "for ip in 192.168.122.9 192.168.122.20; do" in script
    assert "ssh -i /root/.ssh/id_ed25519 -o BatchMode=yes" in script  # root's key installs it, stays root's
    assert "install -m 600 -o student" in script and "StrictHostKeyChecking accept-new" in script


def test_student_rodeo_commands_get_a_sudoers_rule_for_exactly_those():
    opts = s.SetupOptions(base="13-61-184-227.sslip.io", track_ref="",
                          profile=_vm_profile(student_libvirt=True,
                                              student_rodeo_commands=["pull-edge-image", "eject-iso"]))
    script = s.install_script(opts, "/usr/local/bin/rodeo")
    root = s.STUDENT_ROOT_RODEO
    assert (f"student ALL=(root) NOPASSWD: {root} pull-edge-image, {root} pull-edge-image *, "
            f"{root} eject-iso, {root} eject-iso *") in script
    # Root's own ~/.rodeo (trust, secrets), not the student's: SUDO_USER is cleared.
    assert "unset SUDO_UID SUDO_GID SUDO_COMMAND\nunset SUDO_USER\nexec /usr/local/bin/rodeo" in script
    # On a fleet host the lab's ~/.rodeo is the deploy user's (ec2-user), never the student's.
    fleet = s.install_script(opts, "/usr/local/bin/rodeo", "ec2-user")
    assert "unset SUDO_UID SUDO_GID SUDO_COMMAND\nexport SUDO_USER=ec2-user\nexec /usr/local/bin/rodeo" in fleet
    assert "export SUDO_USER=student" not in s.install_script(opts, "/usr/local/bin/rodeo", "student")
    assert 'case "$1" in pull-edge-image|eject-iso) ;; *)' in script
    assert f'case "$1" in pull-edge-image|eject-iso) exec sudo -n {root} "$@" ;; esac' in script
    assert f"PATH={s.STUDENT_RODEO_DIR}/bin:$PATH" in script
    assert 'visudo -cqf "$WORK/sudoers"' in script
    assert f"install -m 440 \"$WORK/sudoers\" {s.STUDENT_SUDOERS}" in script
    assert "NoNewPrivileges=no" in s.student_unit(opts)
    # sudo applies the last matching rule: ours must sort after the student's deny.
    assert sorted(["zz-rodeo-student", s.STUDENT_SUDOERS.name])[-1] == s.STUDENT_SUDOERS.name
    plain = s.SetupOptions(base="13-61-184-227.sslip.io", track_ref="", profile=_vm_profile())
    assert f"rm -f {s.STUDENT_SUDOERS} {s.STUDENT_PROFILE_D}" in s.install_script(plain, "/usr/local/bin/rodeo")
    assert "NOPASSWD" not in s.install_script(plain, "/usr/local/bin/rodeo")
    assert "NoNewPrivileges=yes" in s.student_unit(plain)


@pytest.mark.parametrize("extra,match", [
    ({"student_vm_access": ["vm1"]}, "lab VM addresses"),
    ({"student_vm_access": ["192.168.122.9"], "student_ssh_key": "/opt/k"}, "pick one"),
    ({"student_rodeo_commands": ["eject-iso"]}, "needs student_libvirt"),
    ({"student_libvirt": True, "student_rodeo_commands": ["eject-iso; id"]}, "rodeo subcommands"),
])
def test_student_access_fields_are_validated(extra, match):
    from rodeo.player.profile import ProfileError

    with pytest.raises(ProfileError, match=match):
        _vm_profile(**extra)


def test_credentials_also_come_from_the_lab_secrets(tmp_path, monkeypatch):
    """suse-telco keeps mgmt_root_password in the lab's own .rodeo-secrets.yaml,
    which wins over the global file (as in rodeo up). Seen live: it was missing."""
    from rodeo.player.profile import parse

    glob = tmp_path / "secrets.yaml"
    glob.write_text("rancher_admin_password: r-pw\nmgmt_root_password: old\n")
    lab = tmp_path / "lab"
    lab.mkdir()
    (lab / ".rodeo-secrets.yaml").write_text("mgmt_root_password: m-pw\n")
    monkeypatch.setattr(s, "_secrets_files", lambda sudo_user: [glob])
    monkeypatch.setattr(s, "_last_lab", lambda sudo_user: lab)
    prof = parse("t", {"title": "T", "uis": [{"key": "r", "upstream": "192.168.122.10:30002",
                                              "tab_port": 30002}],
                       "credentials": [{"label": "R", "user": "admin", "password": "??rancher_admin_password"},
                                       {"label": "M", "user": "root", "password": "??mgmt_root_password"}]})
    assert s.lab_credentials(None, prof) == [{"label": "R", "user": "admin", "password": "r-pw"},
                                             {"label": "M", "user": "root", "password": "m-pw"}]


# ── a lab's own chapters as the track (issue #204) ──────────────────────────
# --chapters plays what the lab carries in story/, so a rodeo built in the
# Rodeo Builder needs no git repository and nothing leaves the host.

def _local(**kw) -> s.SetupOptions:
    """Options with no git track: the lab's own chapters instead."""
    return s.SetupOptions(base="13-61-184-227.sslip.io", track_ref="", **kw)


def _lab(tmp_path, name="lab", *, plan=None):
    lab = tmp_path / name
    (lab / "story").mkdir(parents=True)
    (lab / "story" / "01-welcome.md").write_text("# Welcome\n\nRide on.\n")
    if plan is not None:
        (lab / "rodeo-plan.yaml").write_text(plan)
    return lab


def test_chapters_replaces_the_git_track():
    assert _local(chapters="/srv/lab").repo == "", "a local chapter source leaves nothing to fetch"


def test_chapters_keeps_the_profiles_track_from_being_fetched():
    prof = PlayerProfile("x", "X", "https://example.com/t.git",
                         (PlayerUI("hv", "HV", "192.168.122.10:443", 8443),))
    assert _local(chapters="/srv/lab", profile=prof).repo == ""


def test_chapters_with_a_git_track_is_refused(tmp_path):
    lab = _lab(tmp_path)
    with pytest.raises(ValueError, match="drop --track-repo and --track-ref"):
        _local(chapters=str(lab), track_repo="https://example.com/t.git").validate()
    with pytest.raises(ValueError, match="drop --track-repo and --track-ref"):
        _opts(chapters=str(lab)).validate()


def test_chapters_must_be_a_directory_that_has_chapters(tmp_path):
    with pytest.raises(ValueError, match="not a directory"):
        _local(chapters=str(tmp_path / "nope")).validate()
    (tmp_path / "empty").mkdir()
    with pytest.raises(ValueError, match="no chapters"):
        _local(chapters=str(tmp_path / "empty")).validate()


def test_a_lab_with_chapters_validates(tmp_path):
    opts = _local(chapters=str(_lab(tmp_path)))
    opts.validate()
    assert s.player_config(opts)["track"] is True, "a lab whose chapters are missing must say so"


def test_the_install_script_keeps_the_chapters_instead_of_fetching_or_wiping(tmp_path):
    text = s.install_script(_local(chapters=str(_lab(tmp_path))), "/usr/local/bin/rodeo")
    assert "git -C" not in text, "a local chapter source must not fetch a git track"
    assert f"rm -rf {s.TRACK_DIR}" not in text, "the chapters were written before this script ran"
    assert f"chmod 700 {s.TRACK_DIR}" in text, "the track holds solve scripts: root-only"


def test_the_install_script_still_fetches_a_pinned_git_track():
    text = s.install_script(_opts(track_repo="https://example.com/t.git"), "/usr/local/bin/rodeo")
    assert f"git -C {s.TRACK_DIR} fetch -q --depth 1 https://example.com/t.git {SHA}" in text
    assert f"rev-parse HEAD)\" = {SHA} ]" in text, "the fetched commit is still verified"


def test_lab_plan_is_read_for_the_chapters_facts(tmp_path):
    cfg = s.lab_plan(_lab(tmp_path, plan="name: my-rodeo\ntype: rancher\n"))
    assert cfg is not None and cfg["name"] == "my-rodeo"


def test_lab_plan_without_a_plan_is_none(tmp_path):
    assert s.lab_plan(_lab(tmp_path)) is None


def test_lab_plan_with_an_unreadable_plan_is_none(tmp_path):
    assert s.lab_plan(_lab(tmp_path, plan=": not : yaml :\n")) is None


def test_install_local_track_writes_a_root_only_track_the_player_can_load(tmp_path, monkeypatch):
    """The track holds the solve scripts, so it is 0700; the player must be able to load it."""
    track = tmp_path / "track"
    monkeypatch.setattr(s, "TRACK_DIR", track)
    lab = _lab(tmp_path, plan="name: my-rodeo\ntype: rancher\n")
    assert s.install_local_track(lab) == ["01-welcome"]
    assert track.stat().st_mode & 0o777 == 0o700
    assert "title: Welcome" in (track / "01-welcome" / "assignment.md").read_text()


def test_install_local_track_replaces_what_an_earlier_run_left(tmp_path, monkeypatch):
    track = tmp_path / "track"
    monkeypatch.setattr(s, "TRACK_DIR", track)
    lab = _lab(tmp_path)
    s.install_local_track(lab)
    (lab / "story" / "02-extra.md").write_text("# Extra\n\nMore.\n")
    assert s.install_local_track(lab) == ["01-welcome", "02-extra"]
    (lab / "story" / "01-welcome.md").unlink()
    assert s.install_local_track(lab) == ["02-extra"]
    assert not (track / "01-welcome").exists()


def test_install_local_track_brings_a_ready_tracks_languages(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "TRACK_DIR", tmp_path / "track")
    src = tmp_path / "src"
    for text in ("01-one/assignment.md", "languages/es/01-one/assignment.md"):
        (src / text).parent.mkdir(parents=True)
        (src / text).write_text("Hi\n")
    assert s.install_local_track(src) == ["01-one"]  # a language is no chapter
    assert (tmp_path / "track" / "languages" / "es" / "01-one" / "assignment.md").is_file()


# --- what setup does with the installed player ---

def test_variables_reach_the_player_on_stdin_never_in_the_process_list(monkeypatch):
    seen = {}

    def run(argv, **kw):
        seen.update(argv=argv, **kw)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(s.subprocess, "run", run)
    s.set_variables({"RANCHER_PASSWORD": "hunter2"})
    assert seen["argv"] == ["/usr/local/bin/suse-rodeo-player", "set", "--config", str(s.CONFIG)]
    assert json.loads(seen["input"]) == {"RANCHER_PASSWORD": "hunter2"}


def test_variables_the_player_refuses_fail_the_setup(monkeypatch):
    monkeypatch.setattr(s.subprocess, "run",
                        lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "no such track\n"))
    with pytest.raises(RuntimeError, match="no such track"):
        s.set_variables({"A": "b"})


def test_chapter_count_is_the_players(tmp_path):
    for name in ("01-one", "02-two", "assets", "03-no-text"):
        (tmp_path / name).mkdir()
    for name in ("01-one", "02-two", "assets"):
        (tmp_path / name / "assignment.md").write_text("Hi\n")
    assert s.chapter_count(tmp_path) == 2


def _migrate(tmp_path):
    """Run the script's step for a lab of an older rodeo, on a host below *tmp_path*."""
    host = tmp_path / "host"
    text = s.MIGRATE_SCRIPT
    for path in ("/etc", "/var/lib", "/usr/local/bin"):
        text = text.replace(f"{path}/", f"{host}{path}/")
    text = "systemctl() { :; }; userdel() { :; }; chown() { :; }\n" + text
    subprocess.run(["bash", "-euo", "pipefail", "-c", text], check=True)
    return host


def _old_lab(tmp_path):
    host = tmp_path / "host"
    pki = host / "var/lib/rodeo-player-caddy/caddy/pki/authorities/local"
    for d in (host / "etc/systemd/system", host / "etc/rodeo-player", host / "usr/local/bin", pki):
        d.mkdir(parents=True)
    (pki / "root.crt").write_text("the CA a tester trusts")
    for name in ("rodeo-player-ttyd.service", "rodeo-player-caddy.service"):
        (host / "etc/systemd/system" / name).write_text("")
    for name in ("ttyd", "caddy"):
        (host / "usr/local/bin" / name).write_text("")
    (host / "etc/rodeo-player/Caddyfile").write_text("")
    return host


def test_an_older_rodeos_player_goes_and_its_ca_stays(tmp_path):
    host = _old_lab(tmp_path)
    _migrate(tmp_path)
    ca = host / str(s.CA_ROOT).lstrip("/")
    assert ca.read_text() == "the CA a tester trusts"
    left = {str(f.relative_to(host)) for f in host.rglob("*") if f.is_file()}
    # A claim portal may run on the same caddy program.
    assert left == {str(ca.relative_to(host)), "usr/local/bin/caddy"}
    ca.write_text("the new player's own")
    _migrate(tmp_path)
    assert ca.read_text() == "the new player's own", "a second run changes nothing"


# --- which player config a lab plays with: authored player.yaml, else the lab itself ---

def _run_setup_opts(monkeypatch, lab, *extra):
    """The SetupOptions the CLI builds for *lab*, with nothing installed."""
    from rodeo.commands.player_cmd import player_cmd

    seen = {}

    def fake_run_setup(opts, sudo_user=None):
        seen["opts"] = opts
        return {}

    monkeypatch.setattr("os.geteuid", lambda: 0)
    monkeypatch.setattr(s, "run_setup", fake_run_setup)
    res = CliRunner().invoke(player_cmd, ["setup", "--base", "a.example.com", "--json",
                                          "--chapters", str(lab), *extra])
    assert res.exit_code == 0, res.output
    return seen["opts"]


def test_setup_reads_the_lab_when_its_profile_has_no_player_yaml(tmp_path, monkeypatch):
    lab = _lab(tmp_path, plan="name: ride\ntype: rancher\n")
    prof = _run_setup_opts(monkeypatch, lab).profile
    assert prof.name == "ride", "the lab's own plan, not virt-rodeo"
    assert prof.uis[0].upstream == "192.168.122.9:30002"


def test_setup_prefers_an_authored_player_yaml_over_the_lab(tmp_path, monkeypatch):
    lab = _lab(tmp_path, plan="name: ride\ntype: rancher\n")
    prof = _run_setup_opts(monkeypatch, lab, "--profile", "rancher").profile
    assert prof.name == "rancher"
    assert prof.uis[0].label == "SUSE Rancher Prime", "the authored label, not the firewall's"


def test_setup_reads_the_player_yaml_the_lab_itself_carries(tmp_path, monkeypatch):
    # A lab seeded from a profile keeps that profile's authored file and travels with it, so
    # the lab's own player.yaml is read before its plan and without naming a profile.
    lab = _lab(tmp_path, plan="name: ride\ntype: rancher\n")
    (lab / "player.yaml").write_text(
        "title: Ride along\nuis:\n  - key: hv\n    label: Harvester\n"
        "    upstream: 192.168.122.10:443\n    tab_port: 8443\n")
    prof = _run_setup_opts(monkeypatch, lab).profile
    assert prof.title == "Ride along"
    assert [u.key for u in prof.uis] == ["hv"], "the authored UI, not the one the plan exposes"


# --- the install command a deploy runs, and the names it asks for -------------------

def test_setup_command_installs_the_player_for_a_lab_on_the_host():
    assert shlex.split(s.setup_command("/srv/lab")) == [
        "rodeo", "player", "setup", "--chapters", "/srv/lab"]
    assert shlex.split(s.setup_command("/srv/lab", "rancher", "/usr/local/bin/rodeo")) == [
        "/usr/local/bin/rodeo", "player", "setup", "--profile", "rancher",
        "--chapters", "/srv/lab"]


def test_setup_command_asks_for_flat_names_when_a_proxy_serves_the_zone():
    command = s.setup_command("/srv/lab", domain="a1.instruqt.io", label="ride")
    assert shlex.split(command) == [
        "rodeo", "player", "setup", "--domain", "a1.instruqt.io", "--label", "ride",
        "--behind-proxy", "--chapters", "/srv/lab"]
    # A zone with no label names the lab player, the same default the plan reader uses.
    assert "--label player" in s.setup_command("/srv/lab", domain="a1.instruqt.io")


def test_behind_proxy_keeps_the_players_own_ca_and_gives_every_name_its_own_label(tmp_path, monkeypatch):
    """A lab reached only through a proxy that terminates TLS: an Instruqt track's service
    tabs are flat labels in the sandbox zone, so no name may sit under another."""
    from rodeo.commands.player_cmd import player_cmd

    lab = _lab(tmp_path, plan="name: ride\ntype: rancher\n")
    seen = {}
    monkeypatch.setattr("os.geteuid", lambda: 0)
    monkeypatch.setattr(s, "run_setup", lambda opts, sudo_user=None: seen.setdefault("opts", opts) and {})
    res = CliRunner().invoke(player_cmd, ["setup", "--chapters", str(lab), "--json",
                                          "--domain", "a1.instruqt.io", "--label", "ride",
                                          "--behind-proxy"])
    assert res.exit_code == 0, res.output
    opts = seen["opts"]
    assert opts.base == "ride.a1.instruqt.io"
    assert opts.tls_pem == "" and "certificate" not in s.player_config(opts)["front"], "the proxy's certificate"
    names = opts.names
    assert names["player"] == "ride.a1.instruqt.io"
    assert len(names) > 1, "the lab's UI takes a name of its own"
    for key, name in names.items():
        assert name.endswith(".a1.instruqt.io")
        others = [n for k, n in names.items() if k != key]
        assert not any(n.endswith("." + name) for n in others), f"{name} is above another name"


@pytest.mark.parametrize(("extra", "says"), [
    (["--behind-proxy"], "pass --domain and --label"),
    (["--domain", "a1.instruqt.io", "--label", "ride"], "--tls-stdin"),
    (["--domain", "a1.instruqt.io", "--label", "ride", "--behind-proxy", "--tls-stdin"],
     "two answers to the same question"),
])
def test_names_without_a_certificate_to_serve_them_are_refused(tmp_path, monkeypatch, extra, says):
    from rodeo.commands.player_cmd import player_cmd

    monkeypatch.setattr("os.geteuid", lambda: 0)
    lab = _lab(tmp_path, plan="name: ride\ntype: rancher\n")
    res = CliRunner().invoke(player_cmd, ["setup", "--chapters", str(lab), *extra])
    assert res.exit_code != 0 and says in res.output


def test_setup_prefers_a_named_profile_over_the_one_the_lab_carries(tmp_path, monkeypatch):
    lab = _lab(tmp_path, plan="name: ride\ntype: rancher\n")
    (lab / "player.yaml").write_text("title: Ride along\n")
    assert _run_setup_opts(monkeypatch, lab, "--profile", "rancher").profile.name == "rancher"


def test_the_lab_can_be_on_another_port():
    from rodeo.player.profile import parse

    prof = parse("t", {"title": "T", "port": 8443, "uis": [
        {"key": "rancher", "upstream": "192.168.122.10:443", "tab_port": 443}]})
    opts = s.SetupOptions(base="1-2-3-4.sslip.io", track_ref="", profile=prof)
    front = s.player_config(opts)["front"]
    assert front["listen"] == ":8443" and front["public_port"] == 8443
    assert opts.origin(opts.names["rancher"]) == "https://rancher.1-2-3-4.sslip.io:8443"
    script = s.install_script(opts, "/usr/local/bin/rodeo")
    assert "--add-port=8443/tcp" in script and "--add-service=https" not in script
    assert "1-2-3-4.sslip.io:8443:127.0.0.1 https://1-2-3-4.sslip.io:8443/" in s.start_script(opts)
    assert subprocess.run(["bash", "-n"], input=script, text=True).returncode == 0
    # A proxy has its own port, whatever the player listens on behind it.
    proxied = s.SetupOptions(base="player.zone.example", track_ref="", profile=prof, domain="zone.example")
    front = s.player_config(proxied)["front"]
    assert front["listen"] == ":8443" and "public_port" not in front
    assert proxied.origin("player.zone.example") == "https://player.zone.example"


@pytest.mark.parametrize("front,port", [({}, ""), ({"public_port": 8443}, ":8443")])
def test_the_link_has_the_labs_port(front, port, tmp_path, monkeypatch):
    from rodeo.commands import player_cmd
    from rodeo.player import auth

    token = auth.ensure(tmp_path / "auth.json").token
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"public_name": "lab.example", "auth_file": str(tmp_path / "auth.json"), "front": front}))
    monkeypatch.setattr(player_cmd.os, "geteuid", lambda: 0)
    res = CliRunner().invoke(player_cmd.player_cmd, ["link", "--config", str(config)])
    assert res.output.strip() == f"https://lab.example{port}/enter?t={token}"


# --- values of the machines, for the guide ---

def _hosts(tmp_path, monkeypatch, **raw):
    """A lab host and one other machine, whose ssh is a bash with a login message."""
    from rodeo.player.profile import parse

    here, there = tmp_path / "here.sh", tmp_path / "there.sh"
    here.write_text("REGION=eu\nexport NAME=manager\n")
    there.write_text("URL=https://harbor.${_SANDBOX_ID}.example\nPW='it'\"'\"'s $5'\nNAME=production\necho noise\n")
    ssh = tmp_path / "bin" / "ssh"
    ssh.parent.mkdir()
    ssh.write_text(f'#!/bin/bash\necho "$@" >> {tmp_path}/calls\necho Welcome to production\nexec bash -s\n')
    ssh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{ssh.parent}:/usr/bin:/bin")
    return parse("t", {"title": "T", "lab_host": "manager", "env_file": str(here),
                       "machines": {"production": {"scripts": "root@10.0.1.12", "env_file": str(there),
                                                   "environment": {"TIER": "gold"}}}, **raw})


def test_host_variables_come_from_the_machine_they_name(tmp_path, monkeypatch):
    prof = _hosts(tmp_path, monkeypatch, host_variables={
        "REGION": "manager", "URL": "production", "PW": "production", "NAME": "production", "TIER": "production"})
    assert s.host_variables(prof, "lab1") == {
        "REGION": "eu", "URL": "https://harbor.lab1.example", "PW": "it's $5", "NAME": "production", "TIER": "gold"}
    calls = (tmp_path / "calls").read_text().splitlines()
    assert len(calls) == 1 and "BatchMode=yes" in calls[0] and calls[0].endswith("root@10.0.1.12 bash -s")


def test_a_host_variable_that_is_not_there_is_an_error_not_another_machines(tmp_path, monkeypatch):
    prof = _hosts(tmp_path, monkeypatch, host_variables={"REGION": "production"})
    with pytest.raises(RuntimeError, match="production has no value for REGION"):
        s.host_variables(prof)


def test_a_machine_that_cannot_be_read_says_why(tmp_path, monkeypatch):
    prof = _hosts(tmp_path, monkeypatch, host_variables={"URL": "production"})
    (tmp_path / "there.sh").write_text("hunter2\nexit 0\n")
    with pytest.raises(RuntimeError, match="on production: .*ends the shell") as err:
        s.host_variables(prof)
    assert "hunter2" not in str(err.value)
    (tmp_path / "there.sh").unlink()
    with pytest.raises(RuntimeError, match="on production: cannot read .*there.sh"):
        s.host_variables(prof)


def test_setup_changes_nothing_when_a_host_variable_is_missing(tmp_path, monkeypatch):
    prof = _hosts(tmp_path, monkeypatch, host_variables={"NOPE": "manager"})
    monkeypatch.setattr(s, "VAR", tmp_path / "var")
    with pytest.raises(RuntimeError, match="no value for NOPE"):
        s.run_setup(_local(profile=prof), sudo_user=None)
    assert not (tmp_path / "var").exists()


def _fake_setup(tmp_path, monkeypatch, fails=""):
    """run_setup without a lab host: the order of what it runs."""
    ran = []
    for name in ("VAR", "AUTH_FILE", "CREDENTIALS_FILE", "TRACK_DIR"):
        monkeypatch.setattr(s, name, tmp_path / "var" / name.lower() if name != "VAR" else tmp_path / "var")
    (tmp_path / "var" / "track_dir").mkdir(parents=True)

    def run(argv, **kw):
        step = "set" if "set" in argv else next(
            w for w in ("STUDENT_OK", "PLAYER_INSTALLED", "PLAYER_UP") if w in argv[-1])
        ran.append(step)
        return subprocess.CompletedProcess(argv, int(step == fails), f"VM_ACCESS 10.0.1.12 ok\n{step}\n", "why")

    monkeypatch.setattr(s.subprocess, "run", run)
    monkeypatch.setattr(s, "write_credentials", lambda *a: None)
    monkeypatch.setattr(s, "lab_credentials", lambda *a: [])
    monkeypatch.setattr(s, "lab_passwords", lambda *a: {"RANCHER_PASSWORD": "r-pw"})
    return ran


def test_the_player_starts_last_because_the_tracks_setup_starts_with_it(tmp_path, monkeypatch):
    from rodeo.player.profile import parse

    ran = _fake_setup(tmp_path, monkeypatch)
    opts = s.SetupOptions(base="1-2-3-4.sslip.io", track_ref="", profile=parse("t", {"title": "T"}))
    result = s.run_setup(opts, sudo_user=None)
    assert ran == ["STUDENT_OK", "PLAYER_INSTALLED", "set", "PLAYER_UP"]
    assert result["vm_access"] == {"10.0.1.12": "ok"} and result["variables_seeded"] == ["RANCHER_PASSWORD"]


@pytest.mark.parametrize("fails, says", [("PLAYER_INSTALLED", "install failed"), ("set", "variables: why"),
                                         ("PLAYER_UP", "start failed")])
def test_a_step_that_fails_stops_the_setup(fails, says, tmp_path, monkeypatch):
    from rodeo.player.profile import parse

    ran = _fake_setup(tmp_path, monkeypatch, fails)
    opts = s.SetupOptions(base="1-2-3-4.sslip.io", track_ref="", profile=parse("t", {"title": "T"}))
    with pytest.raises(RuntimeError, match=says):
        s.run_setup(opts, sudo_user=None)
    assert ran[-1] == fails


# --- a folder that is a track already ---

def _ready_track(tmp_path):
    src = tmp_path / "my-track"
    for d in ("01-one", "02-two", "track_scripts", ".git"):
        (src / d).mkdir(parents=True)
    for d in ("01-one", "02-two"):
        (src / d / "assignment.md").write_text(f"---\ntitle: {d}\n---\nHi\n")
    (src / "01-one" / "check-ops").write_text("exit 0\n")
    (src / "01-one" / "check-ops").chmod(0o755)
    (src / "config.yml").write_text("virtualbrowsers: []\n")
    return src


def test_a_ready_track_is_copied_whole_and_root_only(tmp_path, monkeypatch):
    track = tmp_path / "var" / "track"
    monkeypatch.setattr(s, "TRACK_DIR", track)
    src = _ready_track(tmp_path)
    src.chmod(0o755)
    _local(chapters=str(src)).validate()
    assert s.install_local_track(src, "manager") == ["01-one", "02-two"]
    assert track.stat().st_mode & 0o777 == 0o700
    assert (track / "01-one" / "check-ops").stat().st_mode & 0o100
    assert sorted(p.name for p in track.iterdir()) == ["01-one", "02-two", "config.yml", "track_scripts"]
    # The next lab's chapters take its place, all of it.
    s.install_local_track(_lab(tmp_path))
    assert [p.name for p in track.iterdir()] == ["01-welcome"]
    assert [p.name for p in track.parent.iterdir()] == ["track"]


def test_a_track_that_cannot_be_copied_leaves_the_old_one(tmp_path, monkeypatch):
    track = tmp_path / "track"
    monkeypatch.setattr(s, "TRACK_DIR", track)
    s.install_local_track(_lab(tmp_path))
    src = _ready_track(tmp_path)

    def full(*a, **kw):
        raise OSError("No space left on device")

    monkeypatch.setattr(s.shutil, "copytree", full)
    with pytest.raises(RuntimeError, match="No space left"):
        s.install_local_track(src)
    assert (track / "01-welcome" / "assignment.md").is_file()


def test_a_git_track_after_local_chapters_leaves_none_of_them(tmp_path, monkeypatch):
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    repo = tmp_path / "repo"
    (repo / "01-git").mkdir(parents=True)
    (repo / "01-git" / "assignment.md").write_text("Hi\n")
    subprocess.run([*git, "init", "-q", repo], check=True)
    subprocess.run([*git, "-C", repo, "add", "."], check=True)
    subprocess.run([*git, "-C", repo, "commit", "-qm", "x"], check=True)
    sha = subprocess.run([*git, "-C", repo, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    track = tmp_path / "track"
    monkeypatch.setattr(s, "TRACK_DIR", track)
    s.install_local_track(_ready_track(tmp_path))
    text = s.install_script(s.SetupOptions(base="1-2-3-4.sslip.io", track_ref=sha, track_repo=f"file://{repo}"), "rodeo")
    step = text[text.index("# The track at a pinned commit"):text.index("getent group")]
    subprocess.run(["bash", "-euo", "pipefail", "-c", step], check=True)
    assert s._chapters(track) == ["01-git"] and not (track / "track_scripts").exists()


def test_a_ready_track_brings_its_own_player_yaml(tmp_path, monkeypatch):
    from rodeo.commands.player_cmd import player_cmd

    src = _ready_track(tmp_path)
    res = CliRunner().invoke(player_cmd, ["setup", "--chapters", str(src)])
    assert res.exit_code != 0 and "player.yaml" in res.output and "--profile" in res.output
    (src / "player.yaml").write_text("title: Mine\n")
    assert _run_setup_opts(monkeypatch, src).profile.title == "Mine"
