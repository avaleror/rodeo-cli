"""The Rodeo Builder's step-by-step mode: its workflows, and the questions each one asks.

The builder page asks for everything a rodeo can hold, at once. This asks one question at a
time, for the operator who wants a workshop or a lab of a familiar shape rather than control
over every field.

    workflows()                      the shapes a session can start from
    known(workflow)                  whether a workflow exists
    steps(workflow, ...)             that workflow's questions, in order, with their options
                                     filled in from what this installation actually has
    continuation(workflow, ...)      the questions a ``workflow`` step hands over to

The questions live on the server, not in the browser: the same sequence drives the page and
anything else that can ask for them, and it is checked by tests rather than by clicking. Nothing here writes a rodeo or deploys one; a workflow ends in a ``finish`` step
whose options name the actions the page already has (``save``, ``publish``, ``download``,
``deploy``).

A step is ``{"name", "title", "kind", "help"}`` and whatever its kind needs:

    choice      one of ``options``, ``default`` preselected
    multi       any number of ``options``
    text        a string, ``default`` prefilled, ``pattern`` when it is validated
    confirm     yes or no, ``default`` a bool
    workflow    not a question: continue in the workflow named by ``workflow``
    embed       not a question: the engine's own UI, ``engine`` naming it

Steps are not a fixed list: an answer can add or remove later ones (a workshop whose
instructions are left alone never asks which chapters), so a caller re-reads them after every
answer and a page cannot collect answers this builder would refuse.
"""
from __future__ import annotations

import re
from typing import Any

from ..langbranch import LANG_RE

NEW = "new"
WORKFLOWS: tuple[dict[str, str], ...] = (
    {"name": "workshop", "title": "A workshop",
     "description": "Chapters a student reads, in the languages you want, with the lab they run on."},
    {"name": "lab", "title": "A lab",
     "description": "Machines and the software on them, with no chapters: one of the labs you have, or a new one."},
    {"name": "translation", "title": "A translation",
     "description": "One more language for a workshop you already have."},
    {"name": "story", "title": "Another story",
     "description": "A different telling of a workshop's chapters: same lab, same languages."},
    {"name": "deployment", "title": "A deployment",
     "description": "Build a workshop you already have, on a host or in a cloud."},
)
# A rodeo a lab-in-a-box engine runs is the one kind the engine's own UI can change.
EMBED_ENGINE = "lab-in-a-box"
_SLUG_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,38}[a-z0-9])?$")


def workflows() -> list[dict[str, str]]:
    """Every workflow a session can start from."""
    return [dict(workflow) for workflow in WORKFLOWS]


def known(workflow: str) -> bool:
    """Whether *workflow* is one of :data:`WORKFLOWS`."""
    return any(entry["name"] == workflow for entry in WORKFLOWS)


def slug(text: str, fallback: str = "workshop") -> str:
    """*text* as a name a directory and a DNS label both take; *fallback* when nothing is left."""
    out = re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", str(text).strip().lower())).strip("-")[:40]
    return out.rstrip("-") or fallback


def _option(value: str, label: str, help_text: str = "") -> dict[str, str]:
    return {"value": value, "label": label, "help": help_text}


def _workshop_options(workshops: Any = (), catalog: Any = ()) -> list[dict[str, str]]:
    """One option per workshop this installation can read: the ones it ships or has checked
    out, then the catalog's, which are fetched when chosen."""
    options = [
        _option(str(entry.get("id") or ""), str(entry.get("title") or entry.get("id") or ""),
                "{} · {}".format(entry.get("engine") or "", entry.get("source") or "").strip(" ·"))
        for entry in workshops or () if entry.get("id")
    ]
    options += [
        _option("catalog:" + name, str((entry or {}).get("title") or name),
                "From the rodeo catalog, fetched when you choose it")
        for name, entry in sorted(dict(catalog or {}).items())
    ]
    return options


def _base_name(base: Any) -> str:
    """A base profile's name, from either shape ``engines`` carries it in: the mapping
    :func:`rodeo.builder.discovery.engines` gives (``profile``, resources, plan), or the bare
    name of an engine that names only its default."""
    if isinstance(base, dict):
        return str(base.get("profile") or "")
    return str(base or "")


def _base_help(base: Any, engine: str) -> str:
    """What a lab is, in one line: its engine, and its size when the engine reports one."""
    size = base.get("resources") or {} if isinstance(base, dict) else {}
    nodes = size.get("nodes")
    memory = size.get("memory_mib")
    if not nodes:
        return "Runs on " + engine
    gib = round(int(memory) / 1024) if memory else 0
    return "Runs on {}{}{}".format(engine, " · " + ("1 node" if nodes == 1 else "{} nodes".format(nodes)),
                                   " · {} GiB".format(gib) if gib else "")


def _lab_options(engines: Any = (), labs: Any = ()) -> list[dict[str, str]]:
    """One option per lab the operator can start from, whatever engine runs it: every engine's
    bundled bases, then the lab-in-a-box rodeos this installation ships."""
    options = []
    for engine in engines or ():
        name = str(engine.get("name") or "")
        for base in engine.get("bases") or ([engine["base"]] if engine.get("base") else []):
            profile = _base_name(base)
            if not profile:
                continue
            options.append(_option("{}:{}".format(name, profile), profile, _base_help(base, name)))
    options += [
        _option("{}:{}".format(EMBED_ENGINE, lab.get("profile")), str(lab.get("title") or lab.get("profile")),
                "Runs on {}{}".format(EMBED_ENGINE,
                                      ", with " + ", ".join(lab.get("addons") or []) if lab.get("addons") else ""))
        for lab in labs or () if lab.get("profile")
    ]
    return options


def _find(workshops: Any, workshop: str) -> dict[str, Any]:
    """The workshop *workshop* names, or an empty mapping: a catalog workshop is not read until
    it is fetched, so its languages and stories are not known here."""
    return next((dict(entry) for entry in workshops or () if str(entry.get("id") or "") == workshop), {})


SOURCE = "source"


def _language_step(entry: dict[str, Any]) -> dict[str, Any]:
    """Which language a student reads: the chapters' own, one already translated, or a new one.
    A workshop declares no code for its source language, so that option is ``source``."""
    languages = sorted((entry.get("strings") or {}).keys())
    options = [_option(SOURCE, "As it is written", "The language the chapters themselves are in")]
    options += [_option(code, code, "Already translated") for code in languages]
    options.append(_option(NEW, "Add a translation", "Written now, from the chapters you have"))
    return {"name": "language", "title": "Which language?", "kind": "choice",
            "default": SOURCE, "options": options,
            "help": "Every workshop has the language it was written in; a translation adds another."}


def _new_language_step() -> dict[str, Any]:
    return {"name": "new_language", "title": "Which language should it be translated into?", "kind": "text",
            "default": "", "pattern": LANG_RE.pattern,
            "help": "A language code, as a page file names it: es, de, zh-TW."}


FILL_EMPTY = "empty"


def _engine_names(story_engines: Any, *, generate: bool = False) -> list[str]:
    """The rmstory engines named by *story_engines* (:func:`rodeo.builder.storywork.info`'s
    ``engines``), in the order it reports them. With *generate*, only the ones that write new
    text as well as translate; an engine given as a bare name is taken to do both."""
    out: list[str] = []
    for engine in story_engines or ():
        known = isinstance(engine, dict)
        name = str(engine.get("name") or "") if known else str(engine or "")
        if name and not (generate and known and not engine.get("generate")):
            out.append(name)
    return out


def _fill_step(entry: dict[str, Any], story_engines: Any) -> dict[str, Any]:
    """How a new translation starts: empty, a copy of one the workshop already has, or written
    by an engine. The same three the full page's "Add a language" offers."""
    options = [_option(FILL_EMPTY, "Write it by hand",
                       "An empty translation, filled in a chapter's Translations tab")]
    options += [_option("copy:" + code, "A copy of " + code, "Its text, kept as draft to review")
                for code in sorted((entry.get("strings") or {}).keys())]
    options += [_option("engine:" + name, "Translated with " + name, "Written now, as draft")
                for name in _engine_names(story_engines)]
    return {"name": "fill", "title": "How should the translation start?", "kind": "choice",
            "default": FILL_EMPTY, "options": options,
            "help": "Nothing here is final: a draft is written into the workshop, to edit or replace."}


def _story_step(entry: dict[str, Any]) -> dict[str, Any]:
    stories = sorted((entry.get("variants") or {}).keys())
    options = [_option(name, name, "Already written") for name in stories]
    options.append(_option(NEW, "A new story", "The same chapters, told another way"))
    return {"name": "story", "title": "Which story?", "kind": "choice",
            "default": stories[0] if stories else NEW, "options": options,
            "help": "A story is which chapters are told, and in which order. The lab does not change."}


def _new_story_step() -> dict[str, Any]:
    return {"name": "new_story", "title": "What should the new story be called?", "kind": "text",
            "default": "", "pattern": _SLUG_RE.pattern,
            "help": "It names the file the chapter order is written to."}


def _theme_step() -> dict[str, Any]:
    return {"name": "theme", "title": "What should the story be about?", "kind": "text", "default": "",
            "help": "The theme the chapters are retold around. Exercise steps and fixed spans are kept "
                    "word for word; only the story spans are rewritten."}


def _retell_engine_step(engines: list[str]) -> dict[str, Any]:
    return {"name": "retell_engine", "title": "Which engine should retell it?", "kind": "choice",
            "default": engines[0], "options": [_option(name, name) for name in engines],
            "help": "rmstory runs where rodeo builder runs, and reads the engine's key there."}


def _finish_step(*options: dict[str, str], help_text: str) -> dict[str, Any]:
    return {"name": "finish", "title": "What should happen with it?", "kind": "choice",
            "default": options[0]["value"], "options": list(options), "help": help_text}


_SAVE = _option("save", "Save it", "Written to ~/.rodeo/profiles/, ready for `rodeo up`")
_PUBLISH = _option("publish", "Publish it", "Pushed to GitHub with this host's login")
_DOWNLOAD = _option("download", "Download it", "The files, to this browser")
_DEPLOY = _option("deploy", "Deploy it", "Built now, with its log on this page")


def _workshop_steps(answers: dict[str, Any], workshops: Any, catalog: Any, library: Any,
                    story_engines: Any) -> list[dict[str, Any]]:
    offered = _workshop_options(workshops, catalog)
    start = str(answers.get("start") or "")
    steps: list[dict[str, Any]] = [{
        "name": "start", "title": "Which workshop?", "kind": "choice",
        "default": offered[0]["value"] if offered else NEW,
        "options": [*offered, _option(NEW, "A new workshop", "Starts empty, with the chapters you write or import")],
        "help": "An existing workshop is the quickest start: its chapters, languages and lab are already written.",
    }]
    if start and start != NEW:
        steps.append({"name": "customize", "title": "Change its instructions?", "kind": "confirm", "default": False,
                      "help": "No keeps its chapters as they are, and asks only about language, story and lab."})
    fresh = start == NEW
    if fresh or answers.get("customize") is True:
        steps += _chapter_steps(answers, library)
    entry = _find(workshops, start)
    steps.append(_language_step(entry))
    if str(answers.get("language") or "") == NEW:
        steps.append(_new_language_step())
        steps.append(_fill_step(entry, story_engines))
    steps.append(_story_step(entry))
    if str(answers.get("story") or "") == NEW:
        steps.append(_new_story_step())
    if fresh:
        steps.append({"name": "name", "title": "What should this workshop be called?", "kind": "text",
                      "default": "", "pattern": _SLUG_RE.pattern,
                      "help": "It names the rodeo, and the directory it is saved in."})
    steps.append({"name": "lab", "title": "Now the lab it runs on", "kind": "workflow", "workflow": "lab",
                  "help": "A workshop needs a lab. The next questions are the lab's own."})
    steps.append(_finish_step(_SAVE, _PUBLISH, _DEPLOY,
                              help_text="Saving keeps it on this machine; publishing shares it; deploying builds it."))
    return steps


def _chapter_steps(answers: dict[str, Any], library: Any) -> list[dict[str, Any]]:
    """Where this workshop's chapters come from, and the one question that answer needs."""
    how = str(answers.get("chapters_from") or "")
    chapters = [
        _option("{}:{}".format(entry.get("id"), chapter.get("id")),
                str(chapter.get("title") or chapter.get("id")), str(entry.get("title") or entry.get("id")))
        for entry in library or () for chapter in entry.get("chapters") or () if chapter.get("id")
    ]
    options = [_option("write", "Write a new chapter", "An empty chapter, or one drafted for you")]
    if chapters:
        options.append(_option("library", "Take chapters from the library",
                               "{} chapter{}, from every workshop this installation can read".format(
                                   len(chapters), "" if len(chapters) == 1 else "s")))
    options.append(_option("import", "Import them", "From a git repository that holds a story/"))
    steps: list[dict[str, Any]] = [{
        "name": "chapters_from", "title": "Where do the chapters come from?", "kind": "choice",
        "default": options[0]["value"], "options": options,
        "help": "Chapters are what the student reads. They can come from any of these, and be changed afterwards.",
    }]
    if how == "write":
        steps.append({"name": "chapter_title", "title": "What is the first chapter called?", "kind": "text",
                      "default": "", "help": "One chapter is enough to start; the page adds the rest."})
    elif how == "library":
        steps.append({"name": "library_chapters", "title": "Which chapters?", "kind": "multi",
                      "default": [], "options": chapters,
                      "help": "They are copied into this workshop, so changing them here changes nothing elsewhere."})
    elif how == "import":
        steps.append({"name": "import_url", "title": "Which repository?", "kind": "text", "default": "",
                      "help": "An https git URL. Its story/ is read; nothing is run."})
    return steps


def _lab_steps(answers: dict[str, Any], engines: Any, labs: Any, standalone: bool) -> list[dict[str, Any]]:
    offered = _lab_options(engines, labs)
    source = str(answers.get("lab_source") or "")
    steps: list[dict[str, Any]] = [{
        "name": "lab_source", "title": "Which lab?", "kind": "choice",
        "default": offered[0]["value"] if offered else NEW,
        "options": [*offered, _option(NEW, "A new lab", "Built in the engine's own UI, a step at a time")],
        "help": "Every lab this installation can start from, whichever engine runs it.",
    }]
    embedded = source.startswith(EMBED_ENGINE + ":")
    if embedded:
        steps.append({"name": "lab_customize", "title": "Change the lab?", "kind": "confirm", "default": False,
                      "help": "This lab's engine has its own UI, so its machines and software can be changed here."})
    if source == NEW or (embedded and answers.get("lab_customize") is True):
        steps.append({"name": "lab_edit", "title": "The lab, in its own UI", "kind": "embed", "engine": EMBED_ENGINE,
                      "help": "Its step-by-step view, which asks a handful of questions and works out the rest."})
    if standalone:
        steps.append(_finish_step(_SAVE, _DOWNLOAD, _DEPLOY,
                                  help_text="A lab with no chapters: save it, take the files, or build it now."))
    return steps


def _pick_workshop_step(workshops: Any, catalog: Any, title: str) -> dict[str, Any]:
    offered = _workshop_options(workshops, catalog)
    return {"name": "start", "title": title, "kind": "choice",
            "default": offered[0]["value"] if offered else "", "options": offered,
            "help": "Every workshop this installation can read." if offered
                    else "This installation can read no workshop yet: import one, or write one in the full page."}


def _translation_steps(answers: dict[str, Any], workshops: Any, catalog: Any,
                       story_engines: Any) -> list[dict[str, Any]]:
    steps = [_pick_workshop_step(workshops, catalog, "Which workshop needs the translation?")]
    entry = _find(workshops, str(answers.get("start") or ""))
    steps.append(_language_step(entry))
    if str(answers.get("language") or "") == NEW:
        steps.append(_new_language_step())
        steps.append(_fill_step(entry, story_engines))
    steps.append(_finish_step(_SAVE, _PUBLISH, help_text="The translation is written into the workshop's strings."))
    return steps


def _story_steps(answers: dict[str, Any], workshops: Any, catalog: Any,
                 story_engines: Any) -> list[dict[str, Any]]:
    """A story a workshop does not have yet: which telling it is, what it is about, and the
    engine that retells the story spans. With no engine that can generate text, the workflow
    picks the telling and leaves its text to the full page."""
    steps = [_pick_workshop_step(workshops, catalog, "Which workshop gets another story?")]
    entry = _find(workshops, str(answers.get("start") or ""))
    steps.append(_story_step(entry))
    if str(answers.get("story") or "") == NEW:
        steps.append(_new_story_step())
    engines = _engine_names(story_engines, generate=True)
    if engines:
        steps.append(_theme_step())
        steps.append(_retell_engine_step(engines))
    steps.append(_finish_step(_SAVE, _PUBLISH, help_text="The story is written beside the ones already there."))
    return steps


def _deployment_steps(answers: dict[str, Any], workshops: Any, catalog: Any, targets: Any) -> list[dict[str, Any]]:
    offered = [_option(str(target), str(target)) for target in targets or ()]
    steps = [_pick_workshop_step(workshops, catalog, "Which workshop should be deployed?")]
    steps.append({"name": "target", "title": "Where should it be built?", "kind": "choice",
                  "default": offered[0]["value"] if offered else "", "options": offered,
                  "help": "A host you reach, or a cloud this installation has credentials for."})
    steps.append(_finish_step(_DEPLOY, help_text="The deploy runs here, with its log on this page."))
    return steps


def steps(workflow: str, answers: dict[str, Any] | None = None, *, workshops: Any = (), catalog: Any = (),
          engines: Any = (), labs: Any = (), library: Any = (), targets: Any = (),
          story_engines: Any = ()) -> list[dict[str, Any]]:
    """*workflow*'s questions, in order, for the answers given so far.

    *workshops* is :func:`rodeo.builder.discovery.workshops`'s list, *catalog*
    :func:`rodeo.catalog.entries`, *engines* :func:`~rodeo.builder.discovery.engines`'s list,
    *labs* :func:`~rodeo.builder.discovery.labinabox_imports`, *library* the workshops whose
    chapters can be copied (the same shape as *workshops*), *targets* the deployment targets,
    *story_engines* :func:`rodeo.builder.storywork.info`'s ``engines``.
    Every one is optional: a step whose options are empty still asks, and says so in its help.

    Raises ValueError for a workflow that does not exist, so a caller never renders an empty
    form.
    """
    answers = dict(answers or {})
    if not known(workflow):
        raise ValueError("unknown workflow: {}".format(workflow))
    if workflow == "workshop":
        return _workshop_steps(answers, workshops, catalog, library, story_engines)
    if workflow == "lab":
        return _lab_steps(answers, engines, labs, standalone=True)
    if workflow == "translation":
        return _translation_steps(answers, workshops, catalog, story_engines)
    if workflow == "story":
        return _story_steps(answers, workshops, catalog, story_engines)
    return _deployment_steps(answers, workshops, catalog, targets)


def continuation(workflow: str, answers: dict[str, Any] | None = None, *, engines: Any = (),
                 labs: Any = ()) -> list[dict[str, Any]]:
    """The steps a ``workflow`` step hands over to, without that workflow's own finish: the
    entry workflow keeps the last word on what happens with the result."""
    if not known(workflow):
        raise ValueError("unknown workflow: {}".format(workflow))
    if workflow != "lab":
        raise ValueError("no workflow hands over to: {}".format(workflow))
    return _lab_steps(dict(answers or {}), engines, labs, standalone=False)
