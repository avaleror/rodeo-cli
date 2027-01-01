"""The contract with suse-rodeo-player: the real player reads what rodeo writes.

The player refuses a key it does not know, so a mistake here only shows on a lab host.
These tests need the player itself, and are skipped without one of:

    RODEO_PLAYER_REQUIRED=1    download the pinned release (CI's player-contract job)
    RODEO_PLAYER_BIN=/a/path   use this one, such as a build that is not released yet
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import shlex
import socket
import subprocess
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

import pytest

from rodeo.player import auth
from rodeo.player import setup as s
from rodeo.player.profile import EXAMPLES, has_profile, load, parse

BASE = "13-61-184-227.sslip.io"
SHA = "77022fd" + "0" * 33
PEM = ("-----BEGIN CERTIFICATE-----\nAAA\n-----END CERTIFICATE-----\n"
       "-----BEGIN EC PRIVATE KEY-----\nKKK\n-----END EC PRIVATE KEY-----\n")  # gitleaks:allow (fake test key)
PROFILES = sorted(d.name for d in EXAMPLES.iterdir() if has_profile(d.name))


@pytest.fixture(scope="session")
def player(tmp_path_factory) -> Path:
    if own := os.environ.get("RODEO_PLAYER_BIN"):
        return Path(own).resolve(strict=True)
    if not os.environ.get("RODEO_PLAYER_REQUIRED"):
        pytest.skip("needs the player: set RODEO_PLAYER_REQUIRED or RODEO_PLAYER_BIN")
    path = tmp_path_factory.mktemp("player") / "suse-rodeo-player"
    with urllib.request.urlopen(s.PLAYER_URL, timeout=120) as res:
        path.write_bytes(res.read())
    assert hashlib.sha256(path.read_bytes()).hexdigest() == s.PLAYER_SHA256
    path.chmod(0o755)
    return path


def _install(cfg: dict, tmp_path: Path, player: Path, monkeypatch) -> dict:
    """Put the lab's files below tmp_path, where the installer would use /var/lib and /etc."""
    var = tmp_path / "var"
    (var / "state").mkdir(parents=True)
    chapter = var / "track" / "01-hello"
    chapter.mkdir(parents=True)
    (chapter / "assignment.md").write_text("---\ntitle: Hello\n---\nHello\n")
    cfg = json.loads(json.dumps(cfg).replace(f'"{s.VAR}/', f'"{var}/'))
    config = tmp_path / "config.json"
    config.write_text(json.dumps(cfg))
    monkeypatch.setattr(s, "PLAYER_BIN", player)
    monkeypatch.setattr(s, "CONFIG", config)
    return cfg


def _profile(name: str) -> s.SetupOptions:
    profile = load(name)
    return s.SetupOptions(base=BASE, track_ref=SHA if profile.track_repo else "", profile=profile)


# A track on three machines, on a host where something else has port 443.
MACHINES = {
    "title": "Three machines", "lab_host": "manager", "port": 8443, "track_scripts": True,
    "env_file": "/etc/profile.d/lab.sh", "environment": {"REGION": "eu"},
    "machines": {"ops": {"scripts": "root@10.0.1.11"},
                 "production": {"scripts": "root@10.0.1.12", "student": "root@10.0.1.12",
                                "env_file": "/etc/lab.sh", "environment": {"KUBECONFIG": "/etc/k3s.yaml"}}},
    "uis": [{"key": "harbor", "upstream": "10.0.1.12:443", "tab_port": 443, "tab_host": "harbor.production",
             "upstream_host": "harbor.lab.local"},
            {"key": "app", "upstream": "10.0.1.12:8080", "tab_port": 80, "tab_host": "production", "scheme": "http"}],
}


def _shapes() -> dict[str, s.SetupOptions]:
    """Every shipped profile, and the options that change the file."""
    uis = [{"key": "rancher", "upstream": "192.168.122.10:30002", "tab_port": 30002},
           {"key": "console", "upstream": "192.168.122.21:30080", "tab_port": 30080, "scheme": "http",
            "lobby": False}]
    return {
        **{name: _profile(name) for name in PROFILES},
        "own certificate": s.SetupOptions(base=s.domain_base("k7q2mx9a", "rodeocli.com"), track_ref=SHA,
                                          domain="rodeocli.com", tls_pem=PEM),
        "http and no lobby": s.SetupOptions(base=BASE, track_ref="", profile=parse("t", {"title": "T", "uis": uis})),
        "a student's lab with troubleshooting": s.SetupOptions(base=BASE, track_ref="", profile=parse(
            "t", {"title": "T", "root_tabs": False, "troubleshoot": True})),
        "several machines": s.SetupOptions(base=BASE, track_ref="", profile=parse("t", MACHINES)),
        "sign-ins from variables": s.SetupOptions(base=BASE, track_ref="", profile=parse("t", {
            **MACHINES, "credential_variables": [
                {"label": "Rancher", "user": "ADMIN", "password": "ADMIN_PW"},
                {"label": "Harbor", "machine": "production", "user": "ADMIN", "password": "ADMIN_PW"}]})),
        "a student's lab on several machines": s.SetupOptions(
            base=BASE, track_ref="", profile=parse("t", {**MACHINES, "root_tabs": False})),
        "terminals with a command": s.SetupOptions(base=BASE, track_ref="", profile=parse(
            "t", {**MACHINES, "cmd": "su - student", "uis": [], "machines": {"ops": {"scripts": "root@10.0.1.11", "cmd": "k9s"}}})),
        "every option": s.SetupOptions(base=BASE, track_ref=SHA, sandbox_id="lab1", check_timeout=600),
    }


def test_there_are_profiles_to_test():
    assert "virt-rodeo" in PROFILES and "virt-workshop" in PROFILES


@pytest.mark.parametrize("shape", _shapes())
def test_the_player_reads_our_config(shape, player, tmp_path, monkeypatch):
    opts = _shapes()[shape]
    opts.validate()
    _install(s.player_config(opts), tmp_path, player, monkeypatch)
    s.set_variables({"RANCHER_PASSWORD": "it's \"a\" $ecret"})  # raises what the player says


def test_the_player_refuses_a_key_it_does_not_know(player, tmp_path, monkeypatch):
    """What makes the test above worth something."""
    _install({**s.player_config(_profile("virt-rodeo")), "no_such_key": 1}, tmp_path, player, monkeypatch)
    with pytest.raises(RuntimeError, match="no_such_key"):
        s.set_variables({})


def test_the_units_start_commands_the_player_has(player):
    for unit in (s.player_unit(), s.student_unit(), s.front_unit()):
        line = re.search(r"^ExecStart=(.*)$", unit, re.M)
        assert line, unit
        program, *args = shlex.split(line[1])
        assert program == str(s.PLAYER_BIN)
        # Options are read in order, so an unknown one fails before -h ends it well.
        res = subprocess.run([player, *args, "-h"], capture_output=True, text=True, timeout=30)
        assert res.returncode == 0, f"{line[1]}: {res.stderr}"


@contextmanager
def _running(cfg: dict, opts: s.SetupOptions, player: Path, tmp_path: Path):
    """A started player, and get(path, cookie) -> status, cookie, body."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        cfg["port"] = sock.getsockname()[1]
    s.CONFIG.write_text(json.dumps(cfg))

    def get(path: str, cookie: str = "") -> tuple[int, str, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", cfg["port"], timeout=10)
        try:
            conn.request("GET", path, headers={"Host": opts.names["player"], "Cookie": cookie})
            res = conn.getresponse()
            return res.status, res.getheader("Set-Cookie", "").split(";")[0], res.read()
        finally:
            conn.close()

    log = tmp_path / "log"
    with log.open("w") as out:
        running = subprocess.Popen([player, "serve", "--config", s.CONFIG], stdout=out, stderr=out)
    try:
        for _ in range(100):
            try:
                get("/healthz")
                break
            except OSError:
                assert running.poll() is None, log.read_text()
                time.sleep(0.1)
        yield get
    finally:
        running.kill()
        running.wait()


def test_the_lab_is_what_we_configured(player, tmp_path, monkeypatch):
    """The link, the tabs and the logins, asked of a running player."""
    opts = _profile("virt-workshop")
    cfg = _install(s.player_config(opts), tmp_path, player, monkeypatch)
    token = auth.ensure(cfg["auth_file"]).token
    logins = [{"label": "SUSE Rancher Prime", "user": "admin", "password": "r-pw"}]
    s.write_credentials(logins, Path(cfg["credentials_file"]))
    with _running(cfg, opts, player, tmp_path) as get:
        assert get("/api/state")[0] == 401
        assert get("/enter?t=wrong")[0] == 401
        status, cookie, _ = get(f"/enter?t={token}")
        assert status == 302 and cookie
        state = json.loads(get("/api/state", cookie)[2])
        assert state["title"] == opts.title and state["guide_url"] == opts.profile.guide_url
        tabs = {t["title"]: t["url"] for t in state["tabs"]}
        # The student's: root's would be the player's own, below /api.
        assert tabs.pop("Terminal") == "/terminal"
        assert tabs == {ui.label: f"https://{opts.names[ui.key]}/" for ui in opts.profile.uis}
        assert json.loads(get("/api/credentials", cookie)[2]) == {"credentials": logins}


@pytest.mark.parametrize("root_tabs", [True, False])
def test_a_track_finds_its_other_machines(root_tabs, player, tmp_path, monkeypatch):
    opts = s.SetupOptions(base=BASE, track_ref=SHA, track_repo="https://example.com/t.git",
                          profile=parse("t", {**MACHINES, "root_tabs": root_tabs}))
    cfg = _install(s.player_config(opts), tmp_path, player, monkeypatch)
    chapter = Path(cfg["track_dir"]) / "01-hello"
    # A machine or script name the player does not know stops it here.
    for name in ("setup-manager", "check-ops", "check-production"):
        (chapter / name).write_text("exit 0\n")
    (chapter / "assignment.md").write_text("""---
title: Hello
tabs:
- {title: Harbor, type: website, url: "https://harbor.production.${_SANDBOX_ID}.instruqt.io/x"}
- {title: App, type: service, hostname: production, port: 80}
- {title: Shell, type: terminal, hostname: production}
---
Hello
""")
    token = auth.ensure(cfg["auth_file"]).token
    with _running(cfg, opts, player, tmp_path) as get:
        cookie = get(f"/enter?t={token}")[1]
        tabs = {t["title"]: t["url"] for t in json.loads(get("/api/state", cookie)[2])["tabs"]}
    assert tabs["Harbor"] == f"https://harbor.{BASE}:8443/x" and tabs["App"] == f"https://app.{BASE}:8443/"
    # Root's shell comes from the player itself, the student's from their own service.
    assert tabs["Shell"].startswith("/api/terminal") if root_tabs else "10.0.1.12" in tabs["Shell"]


def test_the_guide_shows_a_value_of_another_machine(player, tmp_path, monkeypatch):
    """host_variables end up where a track asks for them, by machine."""
    raw = {**MACHINES, "host_variables": {"KUBECONFIG": "production"}}
    opts = s.SetupOptions(base=BASE, track_ref=SHA, track_repo="https://example.com/t.git", profile=parse("t", raw))
    cfg = _install(s.player_config(opts), tmp_path, player, monkeypatch)
    (Path(cfg["track_dir"]) / "01-hello" / "assignment.md").write_text(
        '---\ntitle: Hello\n---\nIt is [[ Instruqt-Var key="KUBECONFIG" hostname="production" ]]\n')
    s.set_variables(s.host_variables(opts.profile))
    token = auth.ensure(cfg["auth_file"]).token
    with _running(cfg, opts, player, tmp_path) as get:
        cookie = get(f"/enter?t={token}")[1]
        status, _, body = get("/api/chapter/0", cookie)
    assert status == 200 and "/etc/k3s.yaml" in body.decode(), body
