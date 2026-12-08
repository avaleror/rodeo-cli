"""The builder's step-by-step workflows: their questions, and the answers that change them."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from rodeo.builder import discovery, simplify

WORKSHOPS = [
    {"id": "first-ride", "title": "First ride", "engine": "rancher", "source": "rodeo/data/examples/x/story",
     "chapters": [{"id": "welcome", "title": "Welcome"}, {"id": "cluster", "title": "A cluster"}],
     "variants": {"first-ride": ["welcome"]}, "strings": {"es": {}, "zh-TW": {}}},
    {"id": "catalog-virt", "title": "Virtualization", "engine": "suse-virt", "source": "https://example.test/x",
     "chapters": [{"id": "intro", "title": "Intro"}], "variants": {}, "strings": {}},
]
CATALOG = {"virt-rodeo": {"title": "The virt rodeo", "repo": "https://example.test/r"}}
# `bases` as discovery.engines() gives it: a mapping per bundled profile, the default first.
ENGINES = [{"name": "suse-virt", "base": "harvester",
            "bases": [{"profile": "harvester", "resources": {"nodes": 4, "memory_mib": 69632, "vcpu": 34},
                       "plan": "name: x"},
                      {"profile": "harvester-2n", "resources": {"nodes": 3, "memory_mib": 40960}, "plan": "name: y"}]},
           {"name": "rancher", "base": "rancher-test", "bases": [{"profile": "rancher-test", "resources": {}}]}]
LABS = [{"profile": "smlm-workshop", "title": "Multi-Linux workshop", "addons": ["smlm"]}]
TARGETS = ["aws", "baremetal", "instruqt"]
DATA: dict[str, Any] = {"workshops": WORKSHOPS, "catalog": CATALOG, "engines": ENGINES, "labs": LABS,
                        "library": WORKSHOPS, "targets": TARGETS}


def names(steps: list[dict[str, Any]]) -> list[str]:
    return [step["name"] for step in steps]


def step(steps: list[dict[str, Any]], name: str) -> dict[str, Any]:
    return next(s for s in steps if s["name"] == name)


def test_every_workflow_is_listed_with_a_title_and_a_description():
    listed = simplify.workflows()
    assert [w["name"] for w in listed] == ["workshop", "lab", "translation", "story", "deployment"]
    assert all(w["title"] and w["description"] for w in listed)
    assert all(simplify.known(w["name"]) for w in listed)


def test_a_workflow_that_does_not_exist_is_refused_rather_than_asked_as_an_empty_form():
    assert not simplify.known("nonsense")
    with pytest.raises(ValueError, match="unknown workflow"):
        simplify.steps("nonsense")
    with pytest.raises(ValueError, match="unknown workflow"):
        simplify.continuation("nonsense")


def test_a_workflow_is_mutated_by_nothing_the_caller_passes():
    answers = {"start": "first-ride", "customize": True}
    simplify.steps("workshop", answers, **DATA)
    assert answers == {"start": "first-ride", "customize": True}
    assert [w["name"] for w in simplify.workflows()] == [w["name"] for w in simplify.WORKFLOWS]
    simplify.workflows()[0]["title"] = "changed"
    assert simplify.workflows()[0]["title"] == "A workshop"


@pytest.mark.parametrize("workflow", ["workshop", "lab", "translation", "story", "deployment"])
def test_every_step_of_every_workflow_is_answerable(workflow: str):
    """A step names itself, says what it asks, and a choice's default is one of its options."""
    for answers in _sweep(workflow):
        steps = simplify.steps(workflow, answers, **DATA)
        assert len(set(names(steps))) == len(steps), "a step name is used twice"
        for item in steps:
            assert item["name"] and item["title"] and item["help"]
            assert item["kind"] in {"choice", "multi", "text", "confirm", "workflow", "embed"}
            if item["kind"] == "choice":
                assert item["options"], "a choice with no options cannot be answered"
                assert item["default"] in [o["value"] for o in item["options"]]
                assert all(o["value"] and o["label"] for o in item["options"])
            if item["kind"] == "multi":
                assert isinstance(item["default"], list)
            if item["kind"] == "confirm":
                assert isinstance(item["default"], bool)
            if item["kind"] == "text" and item.get("pattern"):
                assert re.compile(item["pattern"])


def _sweep(workflow: str) -> list[dict[str, Any]]:
    """Every answer set reachable in *workflow*: the first option of every choice, then each
    other option in turn, until no new question appears."""
    seen: list[dict[str, Any]] = [{}]
    queue = [{}]
    while queue:
        answers = queue.pop()
        for item in simplify.steps(workflow, answers, **DATA):
            values: list[Any] = []
            if item["kind"] == "choice":
                values = [o["value"] for o in item["options"]]
            elif item["kind"] == "confirm":
                values = [True, False]
            for value in values:
                if answers.get(item["name"]) == value:
                    continue
                nxt = {**answers, item["name"]: value}
                if nxt not in seen:
                    seen.append(nxt)
                    queue.append(nxt)
    return seen


def test_a_workshop_left_as_it_is_never_asks_about_its_chapters():
    steps = simplify.steps("workshop", {"start": "first-ride", "customize": False}, **DATA)
    assert names(steps) == ["start", "customize", "language", "story", "lab", "finish"]


def test_a_workshop_whose_instructions_change_asks_where_the_chapters_come_from():
    steps = simplify.steps("workshop", {"start": "first-ride", "customize": True}, **DATA)
    assert "chapters_from" in names(steps)
    assert names(steps).index("chapters_from") < names(steps).index("language")


@pytest.mark.parametrize(("how", "follow_up"), [("write", "chapter_title"), ("library", "library_chapters"),
                                                ("import", "import_url")])
def test_each_source_of_chapters_asks_the_one_question_it_needs(how: str, follow_up: str):
    answers = {"start": simplify.NEW, "chapters_from": how}
    steps = simplify.steps("workshop", answers, **DATA)
    assert follow_up in names(steps)
    assert [n for n in names(steps) if n in {"chapter_title", "library_chapters", "import_url"}] == [follow_up]


def test_the_library_offers_every_chapter_of_every_workshop_it_can_read():
    steps = simplify.steps("workshop", {"start": simplify.NEW, "chapters_from": "library"}, **DATA)
    offered = [o["value"] for o in step(steps, "library_chapters")["options"]]
    assert offered == ["first-ride:welcome", "first-ride:cluster", "catalog-virt:intro"]


@pytest.mark.parametrize(("library", "expected"), [
    ([WORKSHOPS[1]], "1 chapter, from every workshop this installation can read"),
    (WORKSHOPS, "3 chapters, from every workshop this installation can read"),
])
def test_the_library_counts_its_chapters_in_the_plural_it_has(library: Any, expected: str):
    steps = simplify.steps("workshop", {"start": simplify.NEW}, library=library)
    assert step(steps, "chapters_from")["options"][1]["help"] == expected


def test_with_no_library_the_chapters_can_still_be_written_or_imported():
    steps = simplify.steps("workshop", {"start": simplify.NEW}, workshops=[], library=[])
    assert [o["value"] for o in step(steps, "chapters_from")["options"]] == ["write", "import"]


def test_a_new_workshop_is_named_and_is_never_asked_whether_to_change_itself():
    steps = simplify.steps("workshop", {"start": simplify.NEW}, **DATA)
    assert "customize" not in names(steps)
    assert "name" in names(steps)
    assert step(steps, "name")["kind"] == "text"


def test_an_existing_workshop_keeps_the_name_it_has():
    assert "name" not in names(simplify.steps("workshop", {"start": "first-ride"}, **DATA))


def test_the_language_asked_for_is_the_one_it_is_written_in_the_ones_translated_or_a_new_one():
    steps = simplify.steps("workshop", {"start": "first-ride"}, **DATA)
    language = step(steps, "language")
    assert [o["value"] for o in language["options"]] == [simplify.SOURCE, "es", "zh-TW", simplify.NEW]
    assert language["default"] == simplify.SOURCE
    assert "new_language" not in names(steps)


def test_a_new_translation_asks_for_a_language_code_a_page_file_can_be_named_after():
    steps = simplify.steps("workshop", {"start": "first-ride", "language": simplify.NEW}, **DATA)
    pattern = step(steps, "new_language")["pattern"]
    assert re.match(pattern, "zh-TW".lower()) and re.match(pattern, "es")
    assert not re.match(pattern, "Español") and not re.match(pattern, "e")


def test_a_new_story_is_named_and_an_existing_one_is_not():
    answers = {"start": "first-ride"}
    assert [o["value"] for o in step(simplify.steps("workshop", answers, **DATA), "story")["options"]] \
        == ["first-ride", simplify.NEW]
    assert "new_story" not in names(simplify.steps("workshop", answers, **DATA))
    steps = simplify.steps("workshop", {**answers, "story": simplify.NEW}, **DATA)
    assert step(steps, "new_story")["kind"] == "text"


def test_a_workshop_ends_in_the_lab_it_runs_on_and_then_in_what_to_do_with_it():
    steps = simplify.steps("workshop", {"start": "first-ride"}, **DATA)
    assert names(steps)[-2:] == ["lab", "finish"]
    assert step(steps, "lab")["kind"] == "workflow"
    assert step(steps, "lab")["workflow"] == "lab"
    assert [o["value"] for o in step(steps, "finish")["options"]] == ["save", "publish", "deploy"]


def test_a_lab_on_its_own_is_saved_downloaded_or_deployed_and_never_published():
    steps = simplify.steps("lab", {}, **DATA)
    assert [o["value"] for o in step(steps, "finish")["options"]] == ["save", "download", "deploy"]


def test_a_lab_reached_from_a_workshop_leaves_the_last_word_to_the_workshop():
    steps = simplify.continuation("lab", {}, engines=ENGINES, labs=LABS)
    assert "finish" not in names(steps)
    assert names(steps) == ["lab_source"]
    with pytest.raises(ValueError, match="hands over"):
        simplify.continuation("workshop")


def test_every_lab_of_every_engine_is_offered_whichever_engine_runs_it():
    options = step(simplify.steps("lab", {}, **DATA), "lab_source")["options"]
    assert [o["value"] for o in options] == ["suse-virt:harvester", "suse-virt:harvester-2n",
                                             "rancher:rancher-test", "lab-in-a-box:smlm-workshop", simplify.NEW]
    assert [o["label"] for o in options][:3] == ["harvester", "harvester-2n", "rancher-test"]


def test_a_lab_says_what_runs_it_and_how_big_it_is_rather_than_printing_its_plan():
    options = step(simplify.steps("lab", {}, **DATA), "lab_source")["options"]
    assert options[0]["help"] == "Runs on suse-virt · 4 nodes · 68 GiB"
    assert options[2]["help"] == "Runs on rancher"
    assert all("name:" not in o["label"] and "name:" not in o["help"] for o in options)


def test_an_engine_that_names_only_its_default_base_is_offered_too():
    options = _lab_source_options([{"name": "custom", "base": "my-lab"}])
    assert [(o["value"], o["label"], o["help"]) for o in options][0] == ("custom:my-lab", "my-lab", "Runs on custom")


def test_an_engine_with_no_base_at_all_offers_nothing_of_its_own():
    assert [o["value"] for o in _lab_source_options([{"name": "platform-only"}])] == [simplify.NEW]


def _lab_source_options(engines: list[dict[str, Any]]) -> list[dict[str, str]]:
    return step(simplify.steps("lab", {}, engines=engines), "lab_source")["options"]


def test_only_a_lab_its_own_engine_can_change_is_offered_for_changing():
    plain = simplify.steps("lab", {"lab_source": "suse-virt:harvester"}, **DATA)
    assert "lab_customize" not in names(plain)
    assert "lab_edit" not in names(plain)
    embedded = simplify.steps("lab", {"lab_source": "lab-in-a-box:smlm-workshop"}, **DATA)
    assert "lab_customize" in names(embedded)
    assert "lab_edit" not in names(embedded), "the engine's UI opens only when asked for"


@pytest.mark.parametrize("answers", [{"lab_source": simplify.NEW},
                                     {"lab_source": "lab-in-a-box:smlm-workshop", "lab_customize": True}])
def test_a_new_or_changed_lab_opens_the_engines_own_ui(answers: dict[str, Any]):
    edit = step(simplify.steps("lab", answers, **DATA), "lab_edit")
    assert edit["kind"] == "embed"
    assert edit["engine"] == simplify.EMBED_ENGINE


@pytest.mark.parametrize("workflow", ["translation", "story", "deployment"])
def test_a_single_task_workflow_starts_by_picking_a_workshop_from_the_list(workflow: str):
    steps = simplify.steps(workflow, {}, **DATA)
    assert names(steps)[0] == "start"
    assert [o["value"] for o in steps[0]["options"]] == ["first-ride", "catalog-virt", "catalog:virt-rodeo"]


@pytest.mark.parametrize("workflow", ["translation", "story", "deployment"])
def test_a_single_task_workflow_asks_for_nothing_but_its_own_task(workflow: str):
    asked = set(names(simplify.steps(workflow, {"start": "first-ride"}, **DATA)))
    assert "lab" not in asked and "chapters_from" not in asked
    assert len(asked) == 3


def test_a_translation_ends_written_into_the_workshop_rather_than_deployed():
    steps = simplify.steps("translation", {"start": "first-ride"}, **DATA)
    assert [o["value"] for o in step(steps, "finish")["options"]] == ["save", "publish"]


def test_a_deployment_is_built_where_this_installation_can_build_it():
    steps = simplify.steps("deployment", {"start": "first-ride"}, **DATA)
    assert [o["value"] for o in step(steps, "target")["options"]] == TARGETS
    assert [o["value"] for o in step(steps, "finish")["options"]] == ["deploy"]


def test_with_no_workshop_to_pick_the_step_says_so_instead_of_offering_nothing():
    steps = simplify.steps("translation", {}, workshops=[], catalog={})
    assert steps[0]["options"] == []
    assert "no workshop" in steps[0]["help"]


@pytest.mark.parametrize(("text", "expected"), [
    ("First ride", "first-ride"), ("  Mixed CASE  ", "mixed-case"), ("a//b__c", "a-b-c"),
    ("¡hola!", "hola"), ("", "workshop"), ("---", "workshop"), ("x" * 60, "x" * 40),
])
def test_a_title_becomes_a_name_a_directory_and_a_dns_label_both_take(text: str, expected: str):
    assert simplify.slug(text) == expected


def test_every_workflow_asks_about_what_this_installation_really_has():
    """The options come from discovery, so a step offers what `rodeo up` could actually use."""
    workshops = discovery.workshops()["workshops"]
    engines = discovery.engines()
    steps = simplify.steps("workshop", {"start": workshops[0]["id"]}, workshops=workshops,
                           engines=engines["engines"], labs=discovery.labinabox_imports())
    assert [o["value"] for o in steps[0]["options"]][:-1] == [w["id"] for w in workshops]
    deploy = simplify.steps("deployment", {}, workshops=workshops, targets=engines["targets"])
    assert [o["value"] for o in step(deploy, "target")["options"]] == engines["targets"]


# ── the page: where the mode is reached from, and what it needs ────────────

REPO = Path(__file__).resolve().parent.parent
HTDOCS = REPO / "rodeo" / "builder" / "htdocs"


def test_the_mode_is_reached_from_the_top_bar_and_not_from_a_panel():
    html = (HTDOCS / "index.html").read_text()
    header = html[html.index('<div class="hdr-right">'):html.index("</header>")]
    assert 'id="simplifyBtn"' in header, "Simplify belongs in the top bar, beside the other actions"
    assert html.count('id="simplifyBtn"') == 1
    assert header.index('id="simplifyBtn"') < header.index('id="saveBtn"'), "it starts a session, so it comes first"


def test_the_dialog_carries_the_steps_the_question_and_what_is_answered_so_far():
    html = (HTDOCS / "index.html").read_text()
    dialog = html[html.index('id="simplifyModal"'):html.index('id="embedOverlay"')]
    for part in ('id="wizStrip"', 'id="wizQuestion"', 'id="wizHelp"', 'id="wizField"', 'id="wizError"',
                 'id="wizSummary"', 'id="wizBack"', 'id="wizNext"', 'id="wizClose"', 'id="wizWhere"'):
        assert part in dialog
    assert 'role="dialog"' in dialog and 'aria-modal="true"' in dialog


def test_the_mode_steps_aside_on_a_screen_too_narrow_for_the_header():
    css = (HTDOCS / "style.css").read_text()
    narrow = css[css.index("@media (max-width: 720px)"):css.index("@media (max-width: 480px)")]
    assert "#simplifyBtn { display: none; }" in narrow.replace("\n", " ").replace("  ", " ")


def test_the_page_hides_the_mode_when_it_was_built_without_a_server_to_ask():
    app = (HTDOCS / "app.js").read_text()
    assert '$("#simplifyBtn").hidden = !!window.RB_STATIC;' in app
    assert 'apiGet("simplify"' in app


@pytest.mark.parametrize("handler", ["openSimplify", "closeSimplify", "wizBack", "wizNext"])
def test_every_control_of_the_dialog_is_wired(handler: str):
    app = (HTDOCS / "app.js").read_text()
    assert app.count("addEventListener(\"click\", {})".format(handler)) == 1


def test_the_engines_own_builder_is_asked_for_its_simplified_view():
    app = (HTDOCS / "app.js").read_text()
    assert 'openEmbed(currentLab(), { simplify: "1" })' in app
    assert "function openEmbed(lab, extra)" in app


def test_the_styles_use_the_pages_own_tokens_rather_than_colours_of_their_own():
    css = (HTDOCS / "style.css").read_text()
    wizard = css[css.index(".modal.wizard"):]
    assert "#" not in wizard.replace("# ", ""), "a fixed colour would be wrong in one of the two themes"
    assert "--accent" in wizard and "--line" in wizard
