"""Rodeo Builder: starting a fleet of labs (rodeo/builder/fleetwork.py)."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
import yaml

from rodeo.builder import fleetwork

# Prints what it was asked to do, writes the per-lab states `rodeo fleet` keeps, and fails or
# hangs when the workshop's name says to, so a test can watch a fleet end every way it can.
FAKE_RODEO = '''import os, signal, sys, time, pathlib
args = sys.argv[1:]
print("rodeo " + " ".join(args), flush=True)
inventory = pathlib.Path(args[args.index("-f") + 1])
name = inventory.parent.name
job = inventory.parent / (inventory.stem + ".job.yaml")
job.write_text("hosts:\\n  lab-01:\\n    state: ok\\n  lab-02:\\n    state: failed\\n    last_error: no capacity\\n")
signal.signal(signal.SIGINT, lambda *a: (print("interrupted", flush=True), sys.exit(130)))
for i in range(300 if name.startswith("slow") else 2):
    print("step", i, flush=True)
    time.sleep(0.1)
sys.exit(1 if name.startswith("fail") else 0)
'''

ANSWERS: dict[str, Any] = {"name": "spring-workshop", "confirm": "spring-workshop", "profile": "rancher",
                           "count": 2, "region": "eu-west-1", "ttl_hours": 6}


def build(**kw: Any) -> dict[str, Any]:
    """A build_inventory that asks no provider anything, keeping what it was given."""
    return {"name": kw["name"],
            "lab": {"dir": "~/lab", "profile": kw["profile"], "target": "baremetal"},
            "provider": {"type": "aws", "count": kw["count"], "region": kw["region"] or "us-east-1",
                         "ttl_hours": kw["ttl_hours"], "instance_tier": kw["instance_tier"] or "recommended"},
            "portal": {"enabled": kw["portal"]},
            "hosts": [{"id": "lab-01", "ssh": "ec2-user@1.2.3.4", "public_ip": "1.2.3.4"},
                      {"id": "lab-02", "ssh": "ec2-user@5.6.7.8", "public_ip": "5.6.7.8"}]}


@pytest.fixture
def fake_fleet(tmp_path, monkeypatch):
    script = tmp_path / "fake-rodeo"
    script.write_text("#!{}\n{}".format(sys.executable, FAKE_RODEO))
    script.chmod(0o755)
    monkeypatch.setattr(fleetwork, "find_rodeo_bin", lambda: str(script))
    monkeypatch.setattr(fleetwork, "capability", lambda session=None: {"available": True, "reason": ""})
    monkeypatch.setattr(fleetwork, "fleets_root", lambda: tmp_path / "fleets")
    return script


def _wait_log(fleeter, text, timeout=20.0):
    """Wait for *text* in the log: the fleet is a subprocess, so it starts writing a moment
    after start() returns."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if text in (fleeter.status() or {}).get("log", ""):
            return
        time.sleep(0.05)
    raise AssertionError("{!r} never reached the log: {}".format(text, fleeter.status()))


def _wait(fleeter, until=("succeeded", "failed", "stopped"), timeout=20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = fleeter.status()
        if state["status"] in until:
            return state
        time.sleep(0.1)
    raise AssertionError("the fleet did not finish: {}".format(fleeter.status()))


def test_capability_asks_for_the_cloud_credentials_a_fleet_spends_with():
    class NoKeys:
        def get_credentials(self):
            return None

    class Keys:
        def get_credentials(self):
            return object()

    class Broken:
        def get_credentials(self):
            raise RuntimeError("profile not found")

    assert fleetwork.capability(session=Keys()) == {"available": True, "reason": ""}
    for session in (NoKeys(), Broken()):
        refused = fleetwork.capability(session=session)
        assert not refused["available"] and "no cloud credentials" in refused["reason"]


def test_a_fleet_writes_the_inventory_and_runs_fleet_up_on_it(fake_fleet, tmp_path):
    fleeter = fleetwork.Fleeter()
    assert fleeter.status() is None
    state = fleeter.start(ANSWERS, build=build)
    assert state["status"] == "running" and state["name"] == "spring-workshop"
    inventory = Path(state["inventory"])
    assert inventory == tmp_path / "fleets" / "spring-workshop" / "workshop.yaml"
    written = yaml.safe_load(inventory.read_text())
    assert written["provider"]["count"] == 2 and written["provider"]["ttl_hours"] == 6
    assert written["lab"]["profile"] == "rancher"
    done = _wait(fleeter)
    assert done["status"] == "succeeded" and done["rc"] == 0
    assert "fleet up -f {}".format(inventory) in done["log"]


def test_the_page_is_asked_to_type_the_name_before_a_fleet_spends_anything(fake_fleet):
    fleeter = fleetwork.Fleeter()
    for confirm in ("", "spring", "Spring-Workshop", " "):
        with pytest.raises(ValueError, match="type the workshop's name"):
            fleeter.start({**ANSWERS, "confirm": confirm}, build=build)
    assert fleeter.status() is None, "nothing started"


@pytest.mark.parametrize(("field", "value", "says"), [
    ("name", "Spring Workshop", "workshop name"),
    ("name", "", "workshop name"),
    ("count", 0, "between 1 and 100"),
    ("count", 101, "between 1 and 100"),
    ("count", "many", "whole number"),
    ("ttl_hours", 0.5, "between 1 and 168"),
    ("ttl_hours", 200, "between 1 and 168"),
    ("ttl_hours", "off", "give a number"),
    ("profile", "", "which profile"),
])
def test_an_answer_a_fleet_cannot_use_is_refused_before_anything_is_written(fake_fleet, field, value, says):
    """"off" among them: the dead-man switch is not something the page can turn off."""
    fleeter = fleetwork.Fleeter()
    answers = {**ANSWERS, field: value}
    if field == "name":
        answers["confirm"] = value
    with pytest.raises(ValueError, match=says):
        fleeter.start(answers, build=build)


def test_a_profile_that_plays_a_track_needs_the_commit_it_is_pinned_to(fake_fleet):
    fleeter = fleetwork.Fleeter()
    with pytest.raises(ValueError, match="pinned to"):
        fleeter.start({**ANSWERS, "profile": "suse-edge"}, build=build)
    sha = "a" * 40
    state = fleeter.start({**ANSWERS, "profile": "suse-edge", "track_ref": sha}, build=build)
    assert "--track-ref {}".format(sha) in _wait(fleeter)["log"]
    assert state["status"] == "running"


def test_a_profile_without_a_track_is_not_asked_for_one(fake_fleet):
    fleeter = fleetwork.Fleeter()
    fleeter.start({**ANSWERS, "track_ref": "not-a-sha"}, build=build)
    assert "--track-ref" not in _wait(fleeter)["log"]


def test_a_host_with_no_cloud_credentials_cannot_start_a_fleet(monkeypatch, tmp_path):
    monkeypatch.setattr(fleetwork, "fleets_root", lambda: tmp_path / "fleets")
    monkeypatch.setattr(fleetwork, "capability",
                        lambda session=None: {"available": False, "reason": fleetwork.NO_CREDENTIALS})
    with pytest.raises(PermissionError, match="no cloud credentials"):
        fleetwork.Fleeter().start(ANSWERS, build=build)
    assert not (tmp_path / "fleets").exists()


def test_one_fleet_runs_at_a_time(fake_fleet):
    fleeter = fleetwork.Fleeter()
    fleeter.start({**ANSWERS, "name": "slow-workshop", "confirm": "slow-workshop"}, build=build)
    with pytest.raises(RuntimeError, match="already running"):
        fleeter.start(ANSWERS, build=build)
    fleeter.stop()
    assert _wait(fleeter)["status"] == "stopped"


def test_an_inventory_that_exists_is_resumed_rather_than_overwritten(fake_fleet, tmp_path):
    fleeter = fleetwork.Fleeter()
    inventory = tmp_path / "fleets" / "spring-workshop" / "workshop.yaml"
    inventory.parent.mkdir(parents=True)
    inventory.write_text(yaml.safe_dump({"name": "spring-workshop", "provider": {"count": 9}, "hosts": []}))
    with pytest.raises(ValueError, match="already exists"):
        fleeter.start(ANSWERS, build=build)
    fleeter.start({**ANSWERS, "resume": True}, build=build)
    _wait(fleeter)
    assert yaml.safe_load(inventory.read_text())["provider"]["count"] == 9, "the fleet in flight is not rewritten"


def test_a_fleet_that_fails_says_so_and_keeps_its_log(fake_fleet):
    fleeter = fleetwork.Fleeter()
    fleeter.start({**ANSWERS, "name": "fail-workshop", "confirm": "fail-workshop"}, build=build)
    done = _wait(fleeter)
    assert done["status"] == "failed" and done["rc"] == 1
    assert "step 0" in done["log"]
    assert fleeter.status(log_from=done["log_next"])["log"] == "", "read from the end, nothing new"


def test_every_lab_has_its_own_state_rather_than_one_for_the_fleet(fake_fleet):
    fleeter = fleetwork.Fleeter()
    fleeter.start(ANSWERS, build=build)
    done = _wait(fleeter)
    labs = {lab["id"]: lab for lab in done["labs"]}
    assert sorted(labs) == ["lab-01", "lab-02"]
    assert labs["lab-01"]["state"] == "ok" and labs["lab-01"]["address"] == "1.2.3.4"
    assert labs["lab-02"]["state"] == "failed" and labs["lab-02"]["error"] == "no capacity"
    assert fleeter.labs() == done["labs"]


def test_a_lab_the_fleet_has_not_reached_yet_is_pending(fake_fleet, tmp_path):
    fleeter = fleetwork.Fleeter()
    fleeter.start(ANSWERS, build=build)
    _wait(fleeter)
    (tmp_path / "fleets" / "spring-workshop" / "workshop.job.yaml").unlink()
    assert [lab["state"] for lab in fleeter.labs()] == ["pending", "pending"]


def test_no_fleet_has_no_labs_and_no_status():
    fleeter = fleetwork.Fleeter()
    assert fleeter.status() is None and fleeter.labs() == []


def test_the_inventory_is_written_by_the_same_code_fleet_up_writes_it_with(fake_fleet, monkeypatch):
    """The page's answers go to build_inventory, so the file is the one the CLI would write."""
    from rodeo.commands import fleet_up_cmd

    seen = {}

    def spy(**kw):
        seen.update(kw)
        return build(**kw)

    monkeypatch.setattr(fleet_up_cmd, "build_inventory", spy)
    fleeter = fleetwork.Fleeter()
    fleeter.start({**ANSWERS, "title": "Spring", "guide_url": "https://example.com/guide",
                   "player_domain": "labs.example.com", "instance_tier": "large", "geo": "eu",
                   "placement": "auto", "portal": True, "player": True})
    _wait(fleeter)
    assert seen["profile"] == "rancher" and seen["count"] == 2 and seen["ttl_hours"] == 6.0
    assert seen["title"] == "Spring" and seen["guide_url"] == "https://example.com/guide"
    assert seen["player_domain"] == "labs.example.com" and seen["instance_tier"] == "large"
    assert seen["geo"] == "eu" and seen["placement"] == "auto"


def test_stopping_a_fleet_leaves_the_hosts_it_paid_for(fake_fleet):
    """SIGINT reaches the whole group, as a deploy's stop does; deprovision is a fleet command."""
    fleeter = fleetwork.Fleeter()
    fleeter.start({**ANSWERS, "name": "slow-workshop", "confirm": "slow-workshop"}, build=build)
    _wait_log(fleeter, "step 0")
    assert fleeter.status()["status"] == "running"
    fleeter.stop()
    done = _wait(fleeter)
    assert done["status"] == "stopped" and "interrupted" in done["log"]
    assert Path(done["inventory"]).exists()


def test_a_request_that_is_not_an_object_is_refused(fake_fleet):
    with pytest.raises(ValueError, match="JSON object"):
        fleetwork.Fleeter().start("spring-workshop", build=build)


def test_the_log_is_read_in_pieces_so_the_page_can_follow_it(fake_fleet):
    fleeter = fleetwork.Fleeter()
    fleeter.start(ANSWERS, build=build)
    first = fleeter.status(log_from=0)
    assert first["log_from"] == 0
    _wait(fleeter)
    later = fleeter.status(log_from=first["log_next"])
    assert later["log_from"] == first["log_next"]
    assert first["log"] + later["log"] == fleeter.status()["log"]


def test_the_fake_rodeo_is_run_through_a_shell_with_its_own_session(fake_fleet, monkeypatch):
    """start_new_session, so stop() interrupts the fleet and not the builder."""
    seen = {}

    def popen(cmd, **kw):
        seen.update({"cmd": cmd, **kw})
        return subprocess.Popen([sys.executable, "-c", "pass"], **{k: v for k, v in kw.items() if k != "cwd"})

    fleetwork.Fleeter().start(ANSWERS, popen=popen, build=build)
    assert seen["cmd"][:2] == ["/bin/sh", "-c"] and seen["start_new_session"] is True
    assert seen["stdin"] == subprocess.DEVNULL


# ── the page's side of it: GET fleet, POST fleet, POST fleet-stop ──────────────


def _api(**kw):
    from rodeo.builder.api import Api

    return Api("", "http://127.0.0.1:9/lab-builder/", "1.0.0", {}, **kw)


def test_a_builder_anyone_can_reach_does_not_start_fleets():
    """The same rule as deploying: the fleet actions need a builder on loopback only."""
    api = _api()
    get = api.dispatch("fleet", "GET")[1]
    assert get["available"] is False and "listens on this machine only" in get["reason"]
    assert get["current"] is None and get["limits"]["labs"] == fleetwork.MAX_LABS
    for action in ("fleet", "fleet-stop"):
        status, body = api.dispatch(action, "POST", body=b"{}")
        assert status == 403 and "needs the rodeo builder server" in body["error"]


def test_the_page_is_told_the_limits_and_the_track_the_profile_it_picked_needs(monkeypatch):
    monkeypatch.setattr(fleetwork, "capability", lambda session=None: {"available": True, "reason": ""})
    api = _api(can_save=True, can_deploy=True)
    body = api.dispatch("fleet", "GET", {"profile": ["suse-edge"]})[1]
    assert body["available"] is True and body["track"].endswith("suse-edge-rodeo.git")
    assert body["limits"] == {"labs": fleetwork.MAX_LABS,
                              "ttl_hours": [fleetwork.MIN_TTL_HOURS, fleetwork.MAX_TTL_HOURS]}
    assert api.dispatch("fleet", "GET", {"profile": ["rancher"]})[1]["track"] == ""
    assert api.dispatch("fleet", "GET")[1]["track"] == ""


def test_a_host_without_credentials_says_so_rather_than_offering_a_fleet(monkeypatch):
    monkeypatch.setattr(fleetwork, "capability",
                        lambda session=None: {"available": False, "reason": fleetwork.NO_CREDENTIALS})
    api = _api(can_save=True, can_deploy=True)
    assert api.dispatch("fleet", "GET")[1]["available"] is False
    status, body = api.dispatch("fleet", "POST", body=json.dumps(ANSWERS).encode())
    assert status == 403 and body["error"] == fleetwork.NO_CREDENTIALS


def test_the_page_starts_and_stops_the_fleet_through_the_api(monkeypatch):
    api = _api(can_save=True, can_deploy=True)
    seen = {}

    def start(req):
        seen["req"] = req
        return {"status": "running"}

    monkeypatch.setattr(api.fleeter, "start", start)
    monkeypatch.setattr(api.fleeter, "stop", lambda: {"status": "stopping"})
    status, body = api.dispatch("fleet", "POST", body=json.dumps(ANSWERS).encode())
    assert status == 200 and body["current"]["status"] == "running"
    assert seen["req"]["confirm"] == "spring-workshop"
    assert api.dispatch("fleet-stop", "POST", body=b"{}")[1]["current"]["status"] == "stopping"


@pytest.mark.parametrize(("raises", "status", "key"), [
    (ValueError("type the workshop's name"), 400, "error"),
    (RuntimeError("a fleet is already running"), 409, "running"),
    (PermissionError("no cloud credentials"), 403, "error"),
    (OSError("disk full"), 500, "error"),
])
def test_a_refusal_reaches_the_page_as_the_status_it_means(monkeypatch, raises, status, key):
    api = _api(can_save=True, can_deploy=True)

    def start(req):
        raise raises

    monkeypatch.setattr(api.fleeter, "start", start)
    code, body = api.dispatch("fleet", "POST", body=json.dumps(ANSWERS).encode())
    assert code == status and key in body


def test_an_exposed_builder_asks_for_a_login_before_a_fleet(monkeypatch):
    monkeypatch.setattr(fleetwork, "capability", lambda session=None: {"available": True, "reason": ""})
    api = _api(can_save=True, can_deploy=True, need_login=True)
    get = api.dispatch("fleet", "GET")[1]
    assert get["login"] is True and get["current"] is None
    assert api.dispatch("fleet", "POST", body=json.dumps(ANSWERS).encode())[0] in (401, 501)


# ── the published rodeo as the labs' content (lab.source) ─────────────────────


def test_a_published_rodeo_is_what_the_hosts_clone(fake_fleet, monkeypatch, tmp_path):
    """The page's own workshop reaches the labs as a git source; the profile then only sizes
    the instances. Naming the repository on the page approves it for the hosts to run."""
    from rodeo.commands import fleet_up_cmd

    trusted = []
    monkeypatch.setattr(fleetwork, "trust_source", lambda url, ref: trusted.append((url, ref)))
    seen = {}

    def spy(**kw):
        seen.update(kw)
        return {**build(**kw), "lab": {"profile": kw["profile"], "source": kw["lab_source"],
                                      "branch": kw["lab_branch"]}}

    monkeypatch.setattr(fleet_up_cmd, "build_inventory", spy)
    fleeter = fleetwork.Fleeter()
    fleeter.start({**ANSWERS, "lab_source": "https://github.com/me/my-rodeo.git", "lab_branch": "main"})
    _wait(fleeter)
    assert seen["lab_source"] == "https://github.com/me/my-rodeo.git" and seen["lab_branch"] == "main"
    assert trusted == [("https://github.com/me/my-rodeo.git", "main")]
    written = yaml.safe_load(Path(fleeter.status()["inventory"]).read_text())
    assert written["lab"]["source"] == "https://github.com/me/my-rodeo.git"


def test_labs_seeded_from_a_profile_trust_nothing_and_name_no_source(fake_fleet, monkeypatch):
    trusted = []
    monkeypatch.setattr(fleetwork, "trust_source", lambda url, ref: trusted.append((url, ref)))
    fleeter = fleetwork.Fleeter()
    fleeter.start(ANSWERS, build=build)
    _wait(fleeter)
    assert trusted == [], "a bundled profile is already trusted"


@pytest.mark.parametrize(("field", "value", "says"), [
    ("lab_source", "http://github.com/me/x.git", "https URL"),
    ("lab_source", "git@github.com:me/x.git", "https URL"),
    ("lab_branch", "-nope", "branch"),
])
def test_a_source_the_hosts_could_not_clone_is_refused(fake_fleet, field, value, says):
    answers = {**ANSWERS, "lab_source": "https://github.com/me/my-rodeo.git", field: value}
    with pytest.raises(ValueError, match=says):
        fleetwork.Fleeter().start(answers, build=build)


def test_a_cloned_lab_is_not_asked_for_the_profiles_track(fake_fleet, monkeypatch):
    """The chapters come with the lab, so a profile that plays a track pins nothing here.
    rodeo.fleet.player.from_git is the same rule where fleet up checks it."""
    monkeypatch.setattr(fleetwork, "trust_source", lambda url, ref: None)
    fleeter = fleetwork.Fleeter()
    fleeter.start({**ANSWERS, "profile": "suse-edge",
                   "lab_source": "https://github.com/me/my-rodeo.git"}, build=build)
    assert "--track-ref" not in _wait(fleeter)["log"]


# ── the page: one dialog for one lab and for many ─────────────────────────────

HTDOCS = Path(__file__).resolve().parents[1] / "rodeo" / "builder" / "htdocs"


def test_the_fleet_is_a_branch_of_the_deploy_dialog_rather_than_a_second_one():
    html, app = (HTDOCS / "index.html").read_text(), (HTDOCS / "app.js").read_text()
    deploy = html[html.index('id="deployModal"'):html.index('id="publishModal"')]
    for field in ('id="dpCount"', 'id="flName"', 'id="flContent"', 'id="flSource"', 'id="flRegion"',
                  'id="flTtl"', 'id="flPlayerDomain"', 'id="flTrack"', 'id="flConfirm"'):
        assert field in deploy, field + " belongs in the deploy dialog"
    assert 'id="fleetModal"' not in html, "one dialog deploys, whether one lab or many"
    submit = app[app.index('$("#deployForm").addEventListener'):]
    assert "if (fleetCount() > 1) startFleet(); else startDeploy(false);" in submit[:submit.index("});")]


def test_the_page_says_what_a_fleet_costs_before_it_asks_to_start_one():
    html = (HTDOCS / "index.html").read_text()
    app = (HTDOCS / "app.js").read_text()
    assert 'id="flCost"' in html and 'class="alert warn-row"' in html
    cost = app[app.index('$("#flCost").textContent'):]
    assert "paid cloud hosts" in cost[:300] and "destroy themselves" in cost[:300]
    assert "Type the workshop's name to start it" in html


def test_the_page_checks_the_answers_with_the_same_rules_as_the_server():
    """RB.fleetError holds them; fleetwork checks them again, so the page is never the guard."""
    app = (HTDOCS / "app.js").read_text()
    logic = (HTDOCS / "logic.js").read_text()
    assert "function fleetError(answers, limits)" in logic
    assert "RB.fleetError(answers, fleetLimits())" in app
    assert "limits" in logic[logic.index("function fleetError"):logic.index("function fleetTally")]


def test_every_lab_of_a_fleet_gets_its_own_row_in_the_banner():
    html, app, css = ((HTDOCS / f).read_text() for f in ("index.html", "app.js", "style.css"))
    assert 'id="fleetLabs"' in html and 'id="fleetBanner"' in html
    render = app[app.index("function renderFleet()"):]
    assert "RB.fleetTally(cur.labs)" in render
    assert 'el("li", { class: "fleet-lab " + lab.state' in render
    assert ".fleet-lab.failed .v" in css and "var(--coral)" in css


def test_a_fleet_is_followed_the_way_a_deploy_is():
    """Same log folding and the same banner shape, so the page has one way of following a job."""
    app = (HTDOCS / "app.js").read_text()
    assert "RB.deployLog(state.fleetLog" in app
    assert 'apiGet("fleet", params)' in app and 'apiPost("fleet-stop", {})' in app
    assert 'startupGet("fleet")' in app, "a fleet still running is picked up on reload"
    assert "function renderFleetLog()" in app


def test_stopping_a_fleet_says_the_hosts_keep_costing():
    app = (HTDOCS / "app.js").read_text()
    stop = app[app.index("async function stopFleet()"):]
    assert "keep costing" in stop[:400] and "deprovision" in stop[:400]
