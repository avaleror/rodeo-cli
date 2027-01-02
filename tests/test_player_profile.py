"""Player profiles: what the player shows comes from the lab profile's player.yaml."""
from __future__ import annotations

import json
import subprocess

import pytest
import yaml

from rodeo.player import profile as p
from rodeo.player import setup as s

SHA = "a" * 40

EDGE = {
    "title": "SUSE Edge Rodeo",
    "track_repo": "https://github.com/example/edge-rodeo.git",
    "uis": [
        {"key": "rancher", "label": "SUSE Rancher Prime", "upstream": "192.168.122.9:443", "tab_port": 443},
        {"key": "gitea", "label": "Gitea", "upstream": "192.168.122.20:3000", "tab_port": 3000},
        {"key": "eib", "label": "Image builder", "upstream": "192.168.122.30:8443", "tab_port": 8443},
    ],
    "variables": {"RANCHER_PASSWORD": "??rancher_admin_password"},
}


@pytest.fixture
def examples(tmp_path):
    (tmp_path / "suse-edge").mkdir()
    (tmp_path / "suse-edge" / "player.yaml").write_text(yaml.safe_dump(EDGE))
    (tmp_path / "virt-rodeo").mkdir()
    (tmp_path / "virt-rodeo" / "player.yaml").write_text((p.EXAMPLES / "virt-rodeo" / "player.yaml").read_text())
    (tmp_path / "no-player").mkdir()
    return tmp_path


def test_shipped_virt_rodeo_profile_is_what_the_player_did_before():
    prof = p.load("virt-rodeo")
    assert prof.title == "SUSE Virtualization Rodeo"
    assert prof.track_repo == "https://github.com/SUSE-Technical-Marketing/suse-virt-rodeo.git"
    assert [(u.key, u.upstream, u.tab_port) for u in prof.uis] == [
        ("hv", "192.168.122.10:443", 8443), ("rancher", "192.168.122.9:30002", 30002)]
    assert prof.kubeconfig == "harvester-kubeconfig"
    assert prof.variables == {"RANCHER_PASSWORD": "rancher_admin_password",
                              "HARVESTER_PASSWORD": "harvester_admin_password"}
    assert p.load(None) == prof


def test_a_profile_without_player_yaml_is_an_error_never_virt_rodeo(examples):
    with pytest.raises(p.ProfileError, match="has no player.yaml"):
        p.load("no-player", examples)
    assert not p.has_profile("no-player", examples) and p.has_profile("suse-edge", examples)
    assert p.load(None, examples).name == "virt-rodeo"  # hosts set up before profiles existed


def test_a_profile_without_a_track_shows_a_guide_and_credentials():
    prof = p.load("virt-workshop")
    assert prof.track_repo == "" and prof.guide_url.startswith("https://")
    assert [(c.label, c.user, c.secret) for c in prof.credentials] == [
        ("SUSE Virtualization (Harvester)", "admin", "harvester_admin_password"),
        ("SUSE Rancher Prime", "admin", "rancher_admin_password")]


@pytest.mark.parametrize("raw,match", [
    ({"credentials": [{"label": "R", "user": "admin", "password": "plain-text"}]}, "secrets.yaml key"),
    ({"credentials": [{"label": "", "user": "admin", "password": "??k"}]}, "credentials need"),
    ({"guide_url": "http://insecure.example/"}, "guide_url"),
    ({"uis": [{"key": "x", "upstream": "10.0.0.1:80", "tab_port": 80, "scheme": "ftp"}]}, "scheme"),
])
def test_new_fields_are_validated(raw, match):
    base = {"title": "T", "uis": [{"key": "x", "upstream": "10.0.0.1:443", "tab_port": 443}]}
    with pytest.raises(p.ProfileError, match=match):
        p.parse("t", {**base, **raw})


def test_a_lab_with_no_web_ui_is_allowed():
    # Its chapters, a terminal and the credentials: a lab need not serve a product UI, and
    # the player is still the only public listener on it.
    prof = p.parse("t", {**EDGE, "uis": []})
    assert prof.uis == ()


def test_http_ui_is_allowed():
    prof = p.parse("t", {"title": "T", "uis": [{"key": "app", "upstream": "192.168.122.21:30080",
                                                "tab_port": 30080, "scheme": "http"}]})
    assert prof.uis[0].scheme == "http"


def test_every_shipped_player_yaml_is_valid():
    found = sorted(p.EXAMPLES.glob(f"*/{p.FILE}"))
    assert found
    for path in found:
        p.load(path.parent.name)


@pytest.mark.parametrize("change,match", [
    ({"track_repo": "git@github.com:x/y.git"}, "https"),
    ({"uis": [{"key": f"u{i}", "upstream": f"1.2.3.{i}:443", "tab_port": 400 + i}
              for i in range(p.MAX_UIS + 1)]}, "at most"),
    ({"uis": [{"key": "player", "upstream": "1.2.3.4:443", "tab_port": 443}]}, "short lowercase"),
    ({"uis": [{"key": "Bad", "upstream": "1.2.3.4:443", "tab_port": 443}]}, "short lowercase"),
    ({"uis": [{"key": "a", "upstream": "evil.example:443", "tab_port": 443}]}, "IP:port"),
    ({"uis": [{"key": "a", "upstream": "1.2.3.4:443", "tab_port": 443},
              {"key": "a", "upstream": "1.2.3.5:443", "tab_port": 444}]}, "unique"),
    ({"uis": [{"key": "a", "upstream": "1.2.3.4:443", "tab_port": "x"}]}, "number"),
    ({"kubeconfig": "../../etc/shadow"}, "file name"),
    ({"student_ssh_key": "relative/key"}, "absolute"),
    ({"variables": {"bad var": "??k"}}, "TRACK_VAR"),
    ({"variables": {"RANCHER_PASSWORD": "hunter2"}}, "never the value"),
])
def test_bad_player_yaml_is_refused(change, match):
    with pytest.raises(p.ProfileError, match=match):
        p.parse("t", {**EDGE, **change})


def test_profile_name_cannot_walk_out_of_the_examples(examples):
    with pytest.raises(p.ProfileError):
        p.load("../etc", examples)


def test_upstream_override_only_for_known_uis():
    prof = p.load("virt-rodeo").with_upstreams({"hv": "10.0.0.5:443"})
    assert prof.ui("hv").upstream == "10.0.0.5:443" and prof.ui("rancher").upstream == "192.168.122.9:30002"
    with pytest.raises(p.ProfileError, match="no UI"):
        p.load("virt-rodeo").with_upstreams({"gitea": "10.0.0.5:443"})


def test_a_second_product_gets_its_own_names_tabs_and_proxies(examples):
    prof = p.load("suse-edge", examples)
    opts = s.SetupOptions(base=s.domain_base("k7q2mx9a", "rodeocli.com"), track_ref=SHA, profile=prof,
                          domain="rodeocli.com", tls_pem="")
    opts.validate()
    assert opts.names == {"player": "k7q2mx9a.rodeocli.com", "rancher": "rancher-k7q2mx9a.rodeocli.com",
                          "gitea": "gitea-k7q2mx9a.rodeocli.com", "eib": "eib-k7q2mx9a.rodeocli.com"}
    cfg = s.player_config(opts)
    assert cfg["title"] == "SUSE Edge Rodeo"
    assert cfg["sites"] == {
        "443": {"host": "rancher-k7q2mx9a.rodeocli.com", "upstream": "https://192.168.122.9:443"},
        "3000": {"host": "gitea-k7q2mx9a.rodeocli.com", "upstream": "https://192.168.122.20:3000"},
        "8443": {"host": "eib-k7q2mx9a.rodeocli.com", "upstream": "https://192.168.122.30:8443"}}
    assert cfg["kubeconfig"] == ""  # this profile names none
    # The fleet's DNS names are the same ones setup serves.
    from rodeo.fleet.dns import lab_names
    assert lab_names("rodeocli.com", "k7q2mx9a", tuple(u.key for u in prof.uis)) == opts.names


def test_install_script_skips_kubeconfig_and_key_when_the_profile_has_none(examples):
    opts = s.SetupOptions(base="1-2-3-4.sslip.io", track_ref=SHA, profile=p.load("suse-edge", examples))
    text = s.install_script(opts, "/usr/local/bin/rodeo")
    assert str(s.PLAYER_KUBECONFIG) not in text and "/home/student/.rodeo" not in text
    assert "LABKEY" not in text
    assert "fetch -q --depth 1 https://github.com/example/edge-rodeo.git" in text
    assert "student can read the rodeo key" in text  # that proof runs for every profile
    assert subprocess.run(["bash", "-n"], input=text, text=True).returncode == 0
    virt = s.install_script(s.SetupOptions(base="1-2-3-4.sslip.io", track_ref=SHA), "/usr/local/bin/rodeo")
    assert ".rodeo/harvester-kubeconfig" in virt and "LABKEY=/opt/suse-virt-workshop/lab-vm-key" in virt


def test_track_variables_follow_the_profile(tmp_path, monkeypatch):
    sec = tmp_path / "secrets.yaml"
    sec.write_text("rancher_admin_password: r-pw\nharvester_admin_password: h-pw\ngitea_password: g\n")
    monkeypatch.setattr(s, "_secrets_files", lambda user: [sec])
    assert s.lab_passwords(None, {"GITEA_PASSWORD": "gitea_password"}) == {"GITEA_PASSWORD": "g"}
    assert s.lab_passwords(None) == {"RANCHER_PASSWORD": "r-pw", "HARVESTER_PASSWORD": "h-pw"}


def test_fleet_names_the_profile_only_when_it_is_not_the_default(monkeypatch):
    from types import SimpleNamespace

    from rodeo.fleet import player as fp

    host = SimpleNamespace(id="s1", labels={})
    for lab_profile, expect in (("virt-rodeo", None), (None, None), ("suse-edge", "suse-edge")):
        monkeypatch.setattr("rodeo.player.profile.has_profile", lambda n, *a: n in ("virt-rodeo", "suse-edge"))
        inv = SimpleNamespace(player=None, lab_profile=lab_profile)
        argv = fp.setup_argv(inv, host, SHA)
        assert (argv[argv.index("--profile") + 1] if "--profile" in argv else None) == expect


def test_a_lab_reads_the_player_yaml_it_carries(tmp_path):
    lab = tmp_path / "ride"
    lab.mkdir()
    assert p.has_lab_profile(lab) is False
    (lab / "player.yaml").write_text(yaml.safe_dump(EDGE))
    assert p.has_lab_profile(lab) is True
    prof = p.load_lab(lab)
    assert prof.name == "ride" and prof.title == "SUSE Edge Rodeo"
    assert [u.key for u in prof.uis] == ["rancher", "gitea", "eib"]


def test_a_player_yaml_a_lab_carries_is_held_to_the_same_rules(tmp_path):
    lab = tmp_path / "ride"
    lab.mkdir()
    (lab / "player.yaml").write_text(yaml.safe_dump({"uis": [{"key": "player"}]}))
    with pytest.raises(p.ProfileError, match="player"):
        p.load_lab(lab)
    (lab / "player.yaml").write_text("uis: [\n")
    with pytest.raises(p.ProfileError, match="player.yaml"):
        p.load_lab(lab)


def test_setup_command_refuses_an_unknown_profile(monkeypatch):
    from click.testing import CliRunner

    from rodeo.commands.player_cmd import player_cmd

    monkeypatch.setattr("os.geteuid", lambda: 0)
    res = CliRunner().invoke(player_cmd, ["setup", "--track-ref", SHA, "--base", "1-2-3-4.sslip.io",
                                          "--profile", "nothing-here"])
    assert res.exit_code != 0 and "has no player.yaml" in res.output
    res = CliRunner().invoke(player_cmd, ["setup", "--track-ref", SHA, "--base", "1-2-3-4.sslip.io",
                                          "--upstream", "gitea=1.2.3.4:443"])
    assert res.exit_code != 0 and "no UI 'gitea'" in res.output


@pytest.fixture
def player_test(tmp_path, monkeypatch):
    """Run ``rodeo player test`` with an installed player that only says how it was called."""
    from click.testing import CliRunner

    from rodeo.commands import player_cmd

    called = tmp_path / "called"
    program = tmp_path / "suse-rodeo-player"
    program.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {called}\nexit 3\n')
    program.chmod(0o755)
    monkeypatch.setattr(s, "PLAYER_BIN", program)
    conf = tmp_path / "config.json"
    conf.write_text("{}")

    def run(*args):
        r = CliRunner().invoke(player_cmd.test_cmd, ["--config", str(conf), *args])
        return r, called.read_text().splitlines()[3:] if called.exists() else None

    return run


def test_player_test_runs_the_installed_player_and_gives_its_result(player_test):
    r, args = player_test("--keep-going")
    assert r.exit_code == 3
    assert args[0] == "--expect" and args[1].endswith("suse-virt-rodeo.expect.yaml")
    assert args[2:] == ["--keep-going"]


def test_player_test_accepts_expect_none(player_test, tmp_path):
    """`--expect none` judges nothing, as its help says (it used to demand a file)."""
    r, args = player_test("--expect", str(tmp_path / "missing.yaml"))
    assert r.exit_code not in (0, 3) and "not a file" in r.output and args is None
    assert player_test("--expect", "none")[1] == []


def test_player_test_without_a_player_says_what_to_do(player_test, tmp_path):
    (tmp_path / "suse-rodeo-player").unlink()
    r, _ = player_test()
    assert r.exit_code == 1 and "rodeo player setup" in r.output


@pytest.mark.parametrize("cfg", [{"public_name": "lab.example"}, {"hosts": {"player": "lab.example"}}])
def test_link_reads_the_config_of_this_player_and_of_the_older_one(cfg, tmp_path, monkeypatch):
    from click.testing import CliRunner

    from rodeo.commands import player_cmd
    from rodeo.player import auth

    monkeypatch.setattr("os.geteuid", lambda: 0)
    conf, access = tmp_path / "config.json", tmp_path / "auth.json"
    conf.write_text(json.dumps({**cfg, "auth_file": str(access)}))
    token = auth.ensure(access).token
    r = CliRunner().invoke(player_cmd.link_cmd, ["--config", str(conf)])
    assert r.output == f"https://lab.example/enter?t={token}\n"


def test_the_bundled_expectations_are_ones_the_player_accepts():
    path = p.EXAMPLES.parent / "player" / "suse-virt-rodeo.expect.yaml"
    first = yaml.safe_load(path.read_text())["first_check"]
    assert first["01-the-arrival-welcome"] == "pass" and first["03-the-flash-crash-first-vm"] == "fail"
    assert set(first.values()) <= {"pass", "fail", "any"}


def test_only_labs_built_around_the_student_keep_root_to_themselves():
    students = {"virt-rodeo", "virt-workshop", "virt-workshop-2n", "suse-edge", "suse-telco"}
    from rodeo.player.profile import EXAMPLES, has_profile, load, parse

    names = [d.name for d in EXAMPLES.iterdir() if has_profile(d.name)]
    assert {n for n in names if not load(n).root_tabs} == students
    assert not any(load(n).troubleshoot for n in names)
    assert parse("t", {"title": "T"}).root_tabs is True


@pytest.mark.parametrize("key", ["root_tabs", "troubleshoot"])
def test_a_switch_in_quotes_is_refused(key):
    from rodeo.player.profile import ProfileError, parse

    with pytest.raises(ProfileError, match=f"{key} must be true or false"):
        parse("t", {"title": "T", key: "false"})


MULTI = {
    "title": "Rancher Prime Rodeo", "lab_host": "manager", "port": 8443, "track_scripts": True,
    "env_file": "/etc/profile.d/lab.sh", "environment": {"REGION": "eu", "COUNT": 3},
    "machines": {"ops": {"scripts": "root@10.0.1.11"},
                 "production": {"scripts": "root@10.0.1.12", "student": "root@10.0.1.12",
                                "env_file": "/etc/lab.sh", "environment": {"KUBECONFIG": "/etc/k3s.yaml"}}},
    "uis": [{"key": "rancher", "upstream": "10.0.1.10:443", "tab_port": 443, "tab_host": "rancher.manager"},
            {"key": "harbor", "upstream": "10.0.1.12:443", "tab_port": 443, "tab_host": "harbor.production",
             "upstream_host": "harbor.lab.local", "lobby": False},
            {"key": "app", "upstream": "10.0.1.12:8080", "tab_port": 443, "tab_host": "production", "scheme": "http"},
            {"key": "local", "upstream": "127.0.0.1:9000", "tab_port": 9000, "tab_host": "manager"}],
}
BASE = "1-2-3-4.sslip.io"


def test_a_lab_with_several_machines():
    opts = s.SetupOptions(base=BASE, track_ref="", profile=p.parse("t", MULTI))
    opts.validate()
    cfg = s.player_config(opts)
    assert cfg["host"] == "manager" and cfg["track_scripts"] is True
    assert cfg["env_file"] == "/etc/profile.d/lab.sh" and cfg["environment"] == {"REGION": "eu", "COUNT": "3"}
    assert cfg["machines"] == {
        "ops": {"scripts": "root@10.0.1.11"},
        "production": {"scripts": "root@10.0.1.12", "student": "root@10.0.1.12", "env_file": "/etc/lab.sh",
                       "environment": {"KUBECONFIG": "/etc/k3s.yaml"}}}
    assert cfg["sites"] == {
        "rancher.manager:443": {"host": f"rancher.{BASE}", "upstream": "https://10.0.1.10:443"},
        "harbor.production:443": {"host": f"harbor.{BASE}", "upstream": "https://10.0.1.12:443",
                                  "upstream_host": "harbor.lab.local"},
        "production:443": {"host": f"app.{BASE}", "upstream": "http://10.0.1.12:8080"},
        "9000": {"host": f"local.{BASE}", "upstream": "https://127.0.0.1:9000"}}
    assert cfg["probes"]["harbor.production:443"] == ""
    assert cfg["probes"]["production:terminal"] == cfg["probes"]["production:editor"] == "tcp://10.0.1.12:22"
    assert cfg["probes"]["ops:terminal"] == "tcp://10.0.1.11:22"  # root's, so scripts is enough
    assert [(t["title"], t.get("hostname")) for t in cfg["lab_tabs"]] == [
        ("app", "production"), ("local", None), ("Terminal", None), ("Terminal (ops)", "ops"),
        ("Terminal (production)", "production")]
    # Pointing one elsewhere keeps the rest.
    moved = opts.profile.with_upstreams({"harbor": "10.0.1.13:443"})
    assert moved.ui("harbor").upstream_host == "harbor.lab.local" and moved.machines == opts.profile.machines


def test_sign_ins_that_the_tracks_scripts_make_up():
    names = {"user": "ADMIN", "password": "ADMIN_PW"}
    prof = p.parse("t", {**MULTI, "credential_variables": [
        {"label": "Rancher", "machine": "manager", **names}, {"label": "Harbor", "machine": "production", **names},
        {"label": "Other", **names}]})
    cfg = s.player_config(s.SetupOptions(base=BASE, track_ref="", profile=prof))
    assert cfg["credential_variables"] == [
        {"label": "Rancher", "machine": "manager", **names}, {"label": "Harbor", "machine": "production", **names},
        {"label": "Other", **names}]
    assert "credential_variables" not in s.player_config(
        s.SetupOptions(base=BASE, track_ref="", profile=p.parse("t", MULTI)))


@pytest.mark.parametrize("change,match", [
    ({"label": ""}, "need a label"), ({"user": ""}, "names of the variables"),
    ({"password": "??rancher_admin_password"}, "names of the variables"), ({"password": "my-pw"}, "names of the"),
    ({"machine": "nowhere"}, "must name a machine"), ({"hostname": "ops"}, "unknown key 'hostname'"),
])
def test_bad_credential_variables_are_refused(change, match):
    entry = {"label": "Rancher", "user": "ADMIN", "password": "ADMIN_PW", **change}
    with pytest.raises(p.ProfileError, match=match):
        p.parse("t", {**MULTI, "credential_variables": [entry]})


def test_a_students_lab_has_terminals_only_where_the_student_can_log_in():
    prof = p.parse("t", {**MULTI, "root_tabs": False})
    cfg = s.player_config(s.SetupOptions(base=BASE, track_ref="", profile=prof))
    assert "ops:terminal" not in cfg["probes"] and "production:terminal" in cfg["probes"]
    assert [t["title"] for t in cfg["lab_tabs"] if t["type"] == "terminal"] == ["Terminal", "Terminal (production)"]


def test_the_labs_own_terminals_can_start_a_command():
    machines = {"ops": {"scripts": "root@10.0.1.11"}, "production": {"scripts": "root@10.0.1.12", "cmd": "k9s"}}
    prof = p.parse("t", {"title": "T", "cmd": "su - student", "machines": machines})
    cfg = s.player_config(s.SetupOptions(base=BASE, track_ref="", profile=prof))
    assert [t.get("cmd") for t in cfg["lab_tabs"]] == ["su - student", None, "k9s"]


@pytest.mark.parametrize("change,match", [
    ({"cmd": "su - student", "root_tabs": False}, "cmd needs root_tabs"),
    ({"machines": {"ops": {"scripts": "root@10.0.1.11", "cmd": "k9s"}}, "root_tabs": False}, "ops: cmd needs"),
    ({"cmd": "a\nb"}, "one line"),
    ({"lab_host": "a.b"}, "lab_host"),
    ({"port": 0}, "port"), ({"port": 8680}, "port"), ({"port": "8443"}, "number"), ({"port": True}, "number"),
    ({"env_file": "lab.sh"}, "absolute"),
    ({"environment": {"A B": "x"}}, "bad name"),
    ({"environment": {"A": "??rancher_admin_password"}}, "no \\?\\?secrets"),
    ({"environment": {"A": True}}, "quotes"), ({"environment": {"A": 1.10}}, "quotes"),
    ({"environment": ["A=1"]}, "mapping"),
    ({"machines": ["ops"]}, "mapping"), ({"machines": {"ops": "root@10.0.1.11"}}, "mapping"),
    ({"machines": {"ops": {"script": "root@10.0.1.11"}}}, "unknown key 'script'"),
    ({"machines": {"ops": {"scripts": "-oProxyCommand=x"}}}, "address"),
    ({"machines": {"ops": {"env_file": "x"}}}, "machines.ops: env_file"),
    ({"machines": {"kvm-host": {}}}, "lab host itself"), ({"machines": {"a.b": {}}}, "letters"),
    ({"uis": [{"key": "a", "upstream": "1.2.3.4:443", "tab_port": 443, "tab_host": "a.nowhere"}]}, "tab_host"),
    ({"host_variables": ["A"]}, "maps a variable"), ({"host_variables": {"A": "ops"}}, "must name a machine"),
    ({"host_variables": {"A B": "kvm-host"}}, "not a variable name"),
    ({"host_variables": {"A": "kvm-host"}}, "no env_file"),
    ({"host_variables": {"A": "ops"}, "machines": {"ops": {"env_file": "/x"}}}, "no scripts address"),
    ({"host_variables": {"A": "kvm-host"}, "env_file": "/x", "variables": {"A": "??a"}}, "pick one"),
    ({"uis": [{"key": "a", "upstream": "1.2.3.4:443", "tab_port": 443, "upstream_host": "A:1"}]}, "upstream_host"),
])
def test_bad_machines_and_ports_are_refused(change, match):
    with pytest.raises(p.ProfileError, match=match):
        p.parse("t", {**EDGE, **change})
