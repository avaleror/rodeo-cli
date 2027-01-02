"""The player's view of a lab read from the lab itself (rodeo/player/fromplan.py)."""
from __future__ import annotations

import pytest
import yaml

from rodeo.player import fromplan as f
from rodeo.player.profile import MAX_UIS, ProfileError

PLAN = {
    "name": "ride",
    "type": "rancher",
    "deployment_target": "baremetal",
    "network": {"mode": "nat", "vip": "192.168.122.10", "rancher_ip": "192.168.122.9"},
    "credentials": {"rancher_admin_password": "??rancher_admin_password"},
}

DEFINITION = {
    "apiVersion": 1.0,
    "definition": {
        "name": "ride",
        "start_order": ["app"],
        "network": {"name": "default", "mode": "nat", "cidr": "192.168.122.0/24",
                    "gateway": "192.168.122.1", "domain": "rodeo.lab"},
        "nodes": [{"name": "app", "template": "rancher", "index": 0, "ip": "192.168.122.9",
                   "ssh_user": "root", "interfaces": [{"role": "mgmt", "mac": "02:00:00:0D:62:E9"}]}],
        "node_templates": {"rancher": {"flavor": "rancher", "ssh_user": "root",
                                       "interfaces": [{"role": "mgmt", "model": "virtio"}]}},
        "exposed_services": [{"name": "app-ui", "description": "The app console",
                              "host_port": 8443, "guest_port": 443, "target": "app", "proto": "tcp"}],
    },
}


def _lab(tmp_path, *, plan=None, definition=None, chapters=None, name="lab"):
    lab = tmp_path / name
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text(yaml.safe_dump({**PLAN, **(plan or {})}))
    topology = {**DEFINITION["definition"], **(definition or {})}
    (lab / "definition.yaml").write_text(yaml.safe_dump({**DEFINITION, "definition": topology}))
    if chapters is not None:
        (lab / "story").mkdir()
        (lab / "story" / "chapters.yaml").write_text(yaml.safe_dump(chapters))
    return lab


def test_a_lab_without_a_player_yaml_describes_itself(tmp_path):
    prof = f.derive(_lab(tmp_path))
    assert prof.name == "ride" and prof.title == "ride" and prof.track_repo == ""
    assert [(u.key, u.label, u.upstream, u.tab_port, u.scheme) for u in prof.uis] == [
        ("appui", "The app console", "192.168.122.9:443", 8443, "https")]


def test_the_chapters_own_title_is_the_labs_title(tmp_path):
    lab = _lab(tmp_path, chapters={"title": "Your first ride", "chapters": [{"file": "01-hello.md"}]})
    assert f.derive(lab).title == "Your first ride"


def test_a_cluster_vip_service_points_at_the_plans_vip(tmp_path):
    lab = _lab(tmp_path, definition={"exposed_services": [
        {"name": "harvester-ui", "host_port": 8443, "guest_port": 443, "target": "vip"}]})
    assert f.derive(lab).uis[0].upstream == "192.168.122.10:443"


def test_a_service_the_lab_has_no_address_for_is_refused(tmp_path):
    lab = _lab(tmp_path, definition={"exposed_services": [
        {"name": "ghost", "host_port": 80, "guest_port": 80, "target": "nowhere"}]})
    with pytest.raises(ProfileError, match="points at 'nowhere'"):
        f.derive(lab)


def test_a_plan_that_moves_the_network_moves_the_ui(tmp_path):
    # The reason to read the lab: an authored player.yaml carries one lab's addresses, and a
    # rodeo whose plan puts the lab elsewhere needs its own.
    lab = _lab(tmp_path,
               plan={"network": {"mode": "nat", "vip": "10.10.0.5", "rancher_ip": "10.10.0.9"}},
               definition={"exposed_services": [{"name": "harvester-ui", "host_port": 8443,
                                                 "guest_port": 443, "target": "vip"}]})
    assert f.derive(lab).uis[0].upstream == "10.10.0.5:443"


def test_a_lab_with_no_web_ui_still_gets_a_player(tmp_path):
    prof = f.derive(_lab(tmp_path, definition={"exposed_services": []}))
    assert prof.uis == () and prof.title == "ride"


def test_a_udp_service_is_not_a_ui(tmp_path):
    lab = _lab(tmp_path, definition={"exposed_services": [
        {"name": "vpn", "host_port": 1194, "guest_port": 1194, "target": "app", "proto": "udp"},
        {"name": "app-ui", "host_port": 8443, "guest_port": 443, "target": "app"}]})
    assert [u.key for u in f.derive(lab).uis] == ["appui"]


@pytest.mark.parametrize("port,scheme", [(443, "https"), (8443, "https"), (30002, "https"),
                                         (3000, "http"), (80, "http"), (30080, "http")])
def test_the_scheme_follows_the_port(port, scheme):
    assert f.ui_scheme({"guest_port": port}) == scheme


def test_an_exposed_service_can_say_its_own_scheme(tmp_path):
    lab = _lab(tmp_path, definition={"exposed_services": [
        {"name": "app-ui", "host_port": 8443, "guest_port": 443, "target": "app", "scheme": "http"}]})
    assert f.derive(lab).uis[0].scheme == "http"


@pytest.mark.parametrize("name,key", [("harvester-ui", "harvesterui"), ("smlm-web", "smlmweb"),
                                      ("Rancher", "rancher"), ("app_2", "app2")])
def test_a_service_name_becomes_a_ui_key(name, key):
    assert f.ui_key(name) == key


@pytest.mark.parametrize("name", ["", "---", "the-one-that-is-far-too-long", "player", "9lives"])
def test_a_name_that_cannot_be_a_ui_key_is_refused(name):
    with pytest.raises(ProfileError, match="does not give a UI name"):
        f.ui_key(name)


def test_only_admin_passwords_reach_the_student(tmp_path):
    lab = _lab(tmp_path, plan={"credentials": {
        "rancher_admin_password": "??rancher_admin_password",
        "harvester_admin_password": "??harvester_admin_password",
        "harvester_os_password": "??harvester_os_password",
        "rancher_vm_password": "??rancher_vm_password",
        "harvester_token": "??harvester_token",
    }})
    prof = f.derive(lab)
    assert [(c.label, c.user, c.secret) for c in prof.credentials] == [
        ("Harvester", "admin", "harvester_admin_password"),
        ("Rancher", "admin", "rancher_admin_password")]
    assert prof.variables == {"HARVESTER_PASSWORD": "harvester_admin_password",
                              "RANCHER_PASSWORD": "rancher_admin_password"}


def test_a_password_written_into_the_plan_is_never_carried(tmp_path):
    # Only a ??reference names a secret; a literal in the plan is not a credential the
    # player hands on.
    lab = _lab(tmp_path, plan={"credentials": {"rancher_admin_password": "hunter2"}})
    prof = f.derive(lab)
    assert prof.credentials == () and prof.variables == {}


def test_a_derived_profile_grants_the_student_nothing_on_the_host(tmp_path):
    prof = f.derive(_lab(tmp_path))
    assert prof.student_libvirt is False
    assert prof.student_vm_access == () and prof.student_rodeo_commands == ()
    assert prof.troubleshoot is False


def test_a_lab_with_no_plan_is_refused(tmp_path):
    bare = tmp_path / "bare"
    bare.mkdir()
    with pytest.raises(ProfileError, match="has no rodeo-plan.yaml"):
        f.derive(bare)


def test_a_plan_that_does_not_load_is_refused(tmp_path):
    lab = _lab(tmp_path)
    (lab / "rodeo-plan.yaml").write_text("name: [unclosed\n")
    with pytest.raises(ProfileError):
        f.derive(lab)


def test_too_many_uis_are_refused(tmp_path):
    services = [{"name": f"svc{i}", "host_port": 400 + i, "guest_port": 443, "target": "app"}
                for i in range(MAX_UIS + 1)]
    lab = _lab(tmp_path, definition={"exposed_services": services})
    with pytest.raises(ProfileError, match="at most"):
        f.derive(lab)


def test_every_shipped_lab_describes_itself(tmp_path):
    # The bundled examples are the labs this has to read: each one derives a profile the
    # player can serve, whether or not it also ships an authored player.yaml.
    from rodeo.player.profile import EXAMPLES

    for lab in sorted(EXAMPLES.iterdir()):
        if (lab / "rodeo-plan.yaml").is_file():
            f.derive(lab)
