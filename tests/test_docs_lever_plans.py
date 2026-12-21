"""docs/custom-rodeos must not claim every bundled plan uses lever."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "rodeo" / "data" / "examples"
DOCS = {
    "docs/custom-rodeos.md": "every bundled plan",
    "docs/custom-rodeos.zh-TW.md": "所有內建 plan 都是",
}


def _non_lever_plans():
    names = []
    for plan in sorted(EXAMPLES.glob("*/rodeo-plan.yaml")):
        data = yaml.safe_load(plan.read_text()) or {}
        if str(data.get("provisioner") or "ansible") != "lever":
            names.append(plan.parent.name)
    return names


def test_some_bundled_plans_do_not_use_lever():
    assert _non_lever_plans(), "all bundled plans use lever now: drop this test"


def test_docs_do_not_claim_every_bundled_plan_uses_lever():
    for doc, phrase in DOCS.items():
        assert phrase not in (ROOT / doc).read_text(), doc


def test_docs_name_the_bundled_plans_without_lever():
    for doc in DOCS:
        lever_lines = [line for line in (ROOT / doc).read_text().splitlines() if "lever" in line]
        text = "\n".join(lever_lines)
        for name in _non_lever_plans():
            assert f"`{name}`" in text, f"{doc}: {name} not named next to lever"
