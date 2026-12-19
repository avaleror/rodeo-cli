"""#455: the profile guess for an existing lab must not match a profile key that only
appears inside the plan name (live: a kvm-hosts plan named 'protect-cloud-test' was
treated as the 'test' profile and priced from the wrong catalog)."""
from __future__ import annotations

from rodeo.commands import up_cmd as up_mod


def _lab(tmp_path, plan: str):
    lab = tmp_path / "lab"
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text(plan)
    return lab


def test_a_key_inside_the_name_is_not_a_match(tmp_path):
    lab = _lab(tmp_path, "name: protect-cloud-test\n")
    assert up_mod._infer_lab_profile(lab) is None


def test_the_plan_type_names_the_profile_when_the_name_does_not(tmp_path):
    lab = _lab(tmp_path, "type: kvm-hosts\nname: protect-cloud-test\n")
    assert up_mod._infer_lab_profile(lab) == "kvm-hosts"


def test_the_profile_rodeo_recorded_wins(tmp_path):
    lab = _lab(tmp_path, "name: test-lab\nprovider:\n  type: aws\n  lab_profile: rancher\n")
    assert up_mod._infer_lab_profile(lab) == "rancher"


def test_a_leading_key_still_matches(tmp_path):
    lab = _lab(tmp_path, "name: virt-workshop-2n-rodeo\n")
    assert up_mod._infer_lab_profile(lab) == "virt-workshop-2n"
