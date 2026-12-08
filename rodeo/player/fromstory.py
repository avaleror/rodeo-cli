"""A rodeo's own instructions, laid out as a track the player can read.

A rodeo built in the Rodeo Builder keeps its instructions in the lab itself
(:mod:`rodeo.profile_install` allows ``story/`` and ``checks/``)::

    story/chapters.yaml       title of the set; per chapter file: mins, needs, check
    story/NN-<id>.md          rmstory-tagged markdown, first line "# <title>"
    checks/check-<id>.sh      the chapter's check script, executable

The player reads a track instead (:func:`rodeo.player.runner.load_track`)::

    NN-<id>/assignment.md     YAML front matter (slug, title), then the body
    NN-<id>/check-<host>      the chapter's check script, executable

:func:`build_track` writes the second layout from the first, so a lab's own
chapters play without being published to a git repository first. Jinja
deployment facts (``{{ rancher_url }}``) are filled from the plan before the
player sees them, because the player fills the track's own variable tags, not Jinja
expressions.
rmstory tagging spans are left in place: the player strips them itself
(:func:`rodeo.player.runner.strip_rmstory_spans`).

Chapter order is ``chapters.yaml``; without that file the ``story/*.md`` files
in name order. Translations (``story/strings/``) and story variants
(``story/stories/``) are not applied here: the source language plays.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

import yaml

from .runner import CHAPTER_DIR, DEFAULT_HOST, SCRIPT_KINDS

STORY_DIR = "story"
CHECKS_DIR = "checks"
CHAPTERS_FILE = "chapters.yaml"

# A story source the builder wrote: NN-<slug>.md. The NN-<slug> part becomes the
# chapter directory, which load_track() matches against the same shape.
_SOURCE_RE = re.compile(r"^(\d+-[a-z0-9][a-z0-9-]*)\.md$")
_TITLE_RE = re.compile(r"^#\s+(.+?)\s*$", re.M)


class StoryError(Exception):
    """The lab's instructions cannot be laid out as a track."""


def has_story(lab: Path) -> bool:
    """True when *lab* carries its own chapters, so a track can be built from it."""
    return bool(_sources(Path(lab)))


def _sources(lab: Path) -> list[Path]:
    """The lab's chapter sources, in play order: chapters.yaml's order, else by name."""
    story = lab / STORY_DIR
    if not story.is_dir():
        return []
    present = {p.name: p for p in story.glob("*.md") if _SOURCE_RE.match(p.name)}
    ordered: list[Path] = []
    for name in _listed(story / CHAPTERS_FILE):
        if name in present:
            ordered.append(present.pop(name))
    return ordered + [present[n] for n in sorted(present)]


def _listed(chapters_file: Path) -> list[str]:
    """The ``file:`` names of chapters.yaml, in order; empty when it is absent or unreadable."""
    if not chapters_file.is_file():
        return []
    try:
        data = yaml.safe_load(chapters_file.read_text()) or {}
    except yaml.YAMLError as exc:
        raise StoryError(f"{chapters_file}: {exc}") from exc
    chapters = data.get("chapters") if isinstance(data, dict) else None
    if not isinstance(chapters, list):
        return []
    return [str(c["file"]) for c in chapters if isinstance(c, dict) and c.get("file")]


def title_of(text: str, fallback: str) -> str:
    """The chapter's title: its first ``# heading``, else *fallback*.

    rmstory spans inside the heading are kept: the player strips them when it renders.
    """
    m = _TITLE_RE.search(text)
    return m.group(1).strip() if m else fallback


def build_track(lab: Path, out: Path, cfg: dict[str, Any] | None = None,
                host: str = DEFAULT_HOST) -> list[str]:
    """Write *lab*'s chapters into *out* as a track; return the chapter directories made.

    Chapter directories in *out* that this build did not write are removed, so a rebuild
    after a chapter was dropped or renamed does not leave it playing.

    *cfg* is the lab's plan: with one, ``{{ fact }}`` placeholders in the chapters are
    filled from it (:func:`rodeo.story.story_facts`) and an unknown name is an error, so
    a chapter never reaches a student with an unrendered placeholder. Without one the
    text is written as authored. Raises :class:`StoryError` when the lab has no chapters.
    """
    lab, out = Path(lab), Path(out)
    sources = _sources(lab)
    if not sources:
        raise StoryError(f"{lab} has no chapters: expected {STORY_DIR}/NN-<name>.md")
    out.mkdir(parents=True, exist_ok=True)
    made: list[str] = []
    for source in sources:
        name = _SOURCE_RE.match(source.name).group(1)
        text = _render(source.read_text(), cfg, source)
        slug = name.split("-", 1)[1]
        chapter = out / name
        chapter.mkdir(exist_ok=True)
        front = yaml.safe_dump({"slug": slug, "title": title_of(text, slug)},
                               default_flow_style=False, allow_unicode=True, sort_keys=True)
        (chapter / "assignment.md").write_text(f"---\n{front}---\n\n{text}")
        _copy_scripts(lab, name, chapter, host)
        made.append(name)
    _drop_stale(out, made)
    return made


def _drop_stale(out: Path, made: list[str]) -> None:
    """Remove chapter directories of an earlier build that this one did not write, so a
    chapter dropped or renamed in the rodeo stops playing. Anything that is not a chapter
    directory (the track's own .git, for one) is left alone."""
    keep = set(made)
    for path in out.iterdir():
        if path.is_dir() and path.name not in keep and CHAPTER_DIR.match(path.name):
            shutil.rmtree(path)


def _render(text: str, cfg: dict[str, Any] | None, source: Path) -> str:
    from ..config import ConfigError
    from ..story import render_facts

    if cfg is None:
        return text
    try:
        return render_facts(text, cfg)
    except ConfigError as exc:
        raise StoryError(f"{source.name}: {exc}") from exc


def _copy_scripts(lab: Path, name: str, chapter: Path, host: str) -> None:
    """Copy the chapter's scripts from ``checks/<kind>-<id>.sh`` to ``<chapter>/<kind>-<host>``."""
    chapter_id = name.split("-", 1)[1]
    for kind in SCRIPT_KINDS:
        script = lab / CHECKS_DIR / f"{kind}-{chapter_id}.sh"
        if not script.is_file():
            continue
        dest = chapter / f"{kind}-{host}"
        dest.write_bytes(script.read_bytes())
        dest.chmod(0o755)
