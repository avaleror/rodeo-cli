"""A rodeo's own story/ laid out as a track the player reads (issue #204).

The assertion that matters is the round trip: what build_track() writes must read
back, the way the player does it, as the chapters the rodeo had.
"""
from __future__ import annotations

import stat
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

from rodeo.player.fromstory import StoryError, build_track, has_story, title_of
from rodeo.player.track import CHAPTER_DIR


@dataclass
class Chapter:
    dirname: str
    slug: str
    title: str
    body: str
    scripts: set[str]


def load_track(track: Path) -> list[Chapter]:
    """The chapters in *track*, by the player's rules: directory order, front matter, scripts."""
    out = []
    for d in sorted(p for p in track.iterdir() if CHAPTER_DIR.match(p.name)):
        _, front, body = (d / "assignment.md").read_text().split("---\n", 2)
        meta = yaml.safe_load(front)
        scripts = {f.name.removesuffix("-kvm-host") for f in d.iterdir() if f.name.endswith("-kvm-host")}
        out.append(Chapter(d.name, meta["slug"], meta["title"], body.lstrip("\n"), scripts))
    return out


WELCOME = """# Welcome to the rodeo

<span lang="en" id="welcome.intro">Saddle up.</span>
Open <span no id="welcome.url">{{ rancher_url }}</span> and log in.
"""

SECOND = """# Second chapter

<span lang="en" id="second.body">More riding.</span>
"""


def _rodeo(tmp_path: Path, *, checks: bool = True, chapters_yaml: bool = True) -> Path:
    lab = tmp_path / "lab"
    story = lab / "story"
    story.mkdir(parents=True)
    (story / "01-welcome.md").write_text(WELCOME)
    (story / "02-second.md").write_text(SECOND)
    if chapters_yaml:
        (story / "chapters.yaml").write_text(yaml.safe_dump({
            "title": "First ride",
            "chapters": [{"file": "02-second.md", "mins": 5, "needs": []},
                         {"file": "01-welcome.md", "mins": 10, "needs": ["rancher"]}],
        }))
    if checks:
        (lab / "checks").mkdir()
        script = lab / "checks" / "check-welcome.sh"
        script.write_text("#!/bin/sh\nexit 0\n")
        script.chmod(0o755)
    return lab


def test_a_lab_with_chapters_is_recognised(tmp_path):
    assert has_story(_rodeo(tmp_path)) is True
    assert has_story(tmp_path) is False


def test_the_track_it_writes_is_one_the_player_can_load(tmp_path):
    lab = _rodeo(tmp_path)
    out = tmp_path / "track"
    made = build_track(lab, out)
    assert made == ["02-second", "01-welcome"], "chapters.yaml sets the play order"
    chapters = load_track(out)
    assert [c.dirname for c in chapters] == ["01-welcome", "02-second"], "the player orders by directory name"
    assert [c.slug for c in chapters] == ["welcome", "second"]
    assert [c.title for c in chapters] == ["Welcome to the rodeo", "Second chapter"]
    assert "Saddle up." in chapters[0].body
    assert not chapters[0].body.startswith("---"), "the front matter is not part of the body"


def test_without_chapters_yaml_the_file_names_set_the_order(tmp_path):
    lab = _rodeo(tmp_path, chapters_yaml=False)
    assert build_track(lab, tmp_path / "track") == ["01-welcome", "02-second"]


def test_a_chapters_check_script_becomes_the_players_check(tmp_path):
    lab = _rodeo(tmp_path)
    out = tmp_path / "track"
    build_track(lab, out)
    check = out / "01-welcome" / "check-kvm-host"
    assert check.is_file()
    assert check.read_text() == "#!/bin/sh\nexit 0\n"
    assert check.stat().st_mode & stat.S_IXUSR, "the player runs it: it must stay executable"
    assert "check" in load_track(out)[0].scripts
    assert "check" not in load_track(out)[1].scripts, "a chapter without a script gets none"


def test_deployment_facts_are_filled_in_before_the_student_sees_them(tmp_path):
    lab = _rodeo(tmp_path)
    out = tmp_path / "track"
    cfg = {"network": {"rancher_ip": "192.168.122.9", "rancher_nodeport": 30002}}
    build_track(lab, out, cfg)
    body = load_track(out)[0].body
    assert "{{" not in body, "an unrendered placeholder must never reach a chapter"
    assert "192.168.122.9" in body


def test_an_unknown_fact_is_an_error_naming_the_chapter(tmp_path):
    lab = _rodeo(tmp_path)
    (lab / "story" / "01-welcome.md").write_text("# Welcome\n\n{{ no_such_fact }}\n")
    with pytest.raises(StoryError, match="01-welcome.md"):
        build_track(lab, tmp_path / "track", {"network": {}})


def test_without_a_plan_the_text_is_written_as_authored(tmp_path):
    lab = _rodeo(tmp_path)
    build_track(lab, tmp_path / "track")
    assert "{{ rancher_url }}" in (tmp_path / "track" / "01-welcome" / "assignment.md").read_text()


def test_a_lab_with_no_chapters_says_so(tmp_path):
    with pytest.raises(StoryError, match="no chapters"):
        build_track(tmp_path, tmp_path / "track")


def test_rebuilding_over_an_existing_track_replaces_it(tmp_path):
    lab = _rodeo(tmp_path)
    out = tmp_path / "track"
    build_track(lab, out)
    build_track(lab, out)
    assert [c.slug for c in load_track(out)] == ["welcome", "second"]


def test_a_chapter_dropped_from_the_rodeo_stops_playing(tmp_path):
    """A rebuild must not leave a removed or renamed chapter in the track: the student
    would still be shown a chapter the rodeo no longer has."""
    lab = _rodeo(tmp_path, chapters_yaml=False)
    out = tmp_path / "track"
    build_track(lab, out)
    assert (out / "02-second").is_dir()
    (lab / "story" / "02-second.md").unlink()
    build_track(lab, out)
    assert not (out / "02-second").exists()
    assert [c.slug for c in load_track(out)] == ["welcome"]


def test_a_rebuild_leaves_the_tracks_own_files_alone(tmp_path):
    """The track directory is a git checkout on a lab host: only chapter directories go."""
    lab = _rodeo(tmp_path, chapters_yaml=False)
    out = tmp_path / "track"
    build_track(lab, out)
    (out / ".git").mkdir()
    (out / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (out / "assets").mkdir()
    (out / "assets" / "logo.png").write_bytes(b"x")
    build_track(lab, out)
    assert (out / ".git" / "HEAD").is_file()
    assert (out / "assets" / "logo.png").is_file()


def test_the_title_falls_back_to_the_slug(tmp_path):
    assert title_of("no heading here\n", "welcome") == "welcome"
    assert title_of('# <span lang="en" id="t">Tagged</span>\n', "x") == '<span lang="en" id="t">Tagged</span>'


def test_files_that_are_not_chapters_are_left_out(tmp_path):
    lab = _rodeo(tmp_path, chapters_yaml=False)
    (lab / "story" / "success.md").write_text("# Success\n")
    (lab / "story" / "README.md").write_text("notes\n")
    assert build_track(lab, tmp_path / "track") == ["01-welcome", "02-second"]
