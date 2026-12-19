"""Seeding a beginner-safe lab from a bundled example."""
from __future__ import annotations

import yaml

from rodeo.labseed import (
    PROFILE_EXAMPLE,
    example_dir,
    seed_lab,
)


def test_profile_maps_to_bundled_example():
    assert PROFILE_EXAMPLE["test"] == "harvester-lab-config"
    assert example_dir("test").is_dir()


def test_harvester_ha_profile(tmp_path):
    import yaml
    assert PROFILE_EXAMPLE["harvester-ha"] == "harvester-ha-config"
    lab = seed_lab("harvester-ha", tmp_path / "ha")
    defn = yaml.safe_load((lab / "definition.yaml").read_text())["definition"]
    names = [n["name"] for n in defn["nodes"]]
    assert names == ["harvester1", "harvester2", "harvester3"]
    assert "rancher" not in defn["start_order"]
    assert defn["harvester_ready_count"] == 3
    plan = yaml.safe_load((lab / "rodeo-plan.yaml").read_text())
    assert plan["resources"]["harvester"]["disk_gb"] == 320
    assert "rancher" not in plan.get("resources", {})


def test_harvester_with_aws_target_applies_host_context(tmp_path):
    """Option A: same harvester topology; AWS is deployment_target + host_context."""
    assert "harvester-aws" not in PROFILE_EXAMPLE

    lab = seed_lab("harvester", tmp_path / "harvester", deployment_target="aws")

    defn = yaml.safe_load((lab / "definition.yaml").read_text())["definition"]
    assert [n["name"] for n in defn["nodes"]] == [
        "harvester1",
        "harvester2",
        "harvester3",
        "rancher",
    ]

    plan = yaml.safe_load((lab / "rodeo-plan.yaml").read_text())
    assert plan["deployment_target"] == "aws"
    # apply_host_context() ran at seed time: flat per-node floor.
    assert plan["resources"]["harvester"]["disk_gb"] == 500
    assert plan["resources"]["rancher"]["disk_gb"] == 60
    assert plan["storage"]["backend"] == "nvme"
    assert "provider" not in plan  # fill in for acquire, or use CLI


def test_virt_workshop_profile_has_custom_scripts(tmp_path):
    """virt-workshop is harvester topology plus custom/scripts/ that
    seed the pre-lab state suse-virt-workshop's exercises need (image cache,
    NFS backup target, pre-created webserver-prod VM)."""
    assert PROFILE_EXAMPLE["virt-workshop"] == "virt-workshop"
    assert example_dir("virt-workshop").is_dir()

    lab = seed_lab("virt-workshop", tmp_path / "virt-workshop", deployment_target="aws")

    defn = yaml.safe_load((lab / "definition.yaml").read_text())["definition"]
    assert [n["name"] for n in defn["nodes"]] == ["harvester1", "harvester2", "harvester3", "rancher"]

    plan = yaml.safe_load((lab / "rodeo-plan.yaml").read_text())
    assert plan["deployment_target"] == "aws"
    assert plan["resources"]["harvester"]["disk_gb"] == 500
    assert plan["resources"]["harvester"]["memory_mib"] == 24576
    assert plan["resources"]["rancher"]["memory_mib"] == 16384

    scripts_dir = lab / "custom" / "scripts"
    scripts = sorted(f.name for f in scripts_dir.iterdir() if f.is_file())
    assert scripts == [
        "50-image-cache.sh",
        "60-nfs-backup-target.sh",
        "65-student-kit.sh",
        "70-webserver-prod.sh",
    ]
    for name in scripts:
        assert (scripts_dir / name).stat().st_mode & 0o111, f"{name} must be executable"


def test_virt_workshop_2n_profile_is_2_node_and_has_custom_scripts(tmp_path):
    """virt-workshop-2n is the budget tier of virt-workshop: 2-node
    Harvester (like harvester-2n) instead of 3, sized for a smaller instance
    (m8id.4xlarge) via disk_floor_override_gb, same custom/scripts/ minus the
    3rd node's stage=dev label."""
    assert PROFILE_EXAMPLE["virt-workshop-2n"] == "virt-workshop-2n"
    assert example_dir("virt-workshop-2n").is_dir()

    lab = seed_lab("virt-workshop-2n", tmp_path / "virt-workshop-2n", deployment_target="aws")

    defn = yaml.safe_load((lab / "definition.yaml").read_text())["definition"]
    assert [n["name"] for n in defn["nodes"]] == ["harvester1", "harvester2", "rancher"]

    plan = yaml.safe_load((lab / "rodeo-plan.yaml").read_text())
    assert plan["deployment_target"] == "aws"
    # disk_floor_override_gb (400) wins over the global AWS floor (500) —
    # apply_host_context() ran at seed time.
    assert plan["resources"]["harvester"]["disk_gb"] == 400
    assert plan["resources"]["harvester"]["disk_floor_override_gb"] == 400
    assert plan["resources"]["harvester"]["memory_mib"] == 16384
    assert plan["resources"]["rancher"]["disk_gb"] == 60

    scripts_dir = lab / "custom" / "scripts"
    scripts = sorted(f.name for f in scripts_dir.iterdir() if f.is_file())
    assert scripts == [
        "50-image-cache.sh",
        "60-nfs-backup-target.sh",
        "65-student-kit.sh",
        "70-webserver-prod.sh",
    ]
    for name in scripts:
        assert (scripts_dir / name).stat().st_mode & 0o111, f"{name} must be executable"

    script_text = (scripts_dir / "70-webserver-prod.sh").read_text()
    assert "harvester3" not in script_text
    assert "kubectl label node harvester3" not in script_text
    assert "stage=dev" not in "\n".join(
        line for line in script_text.splitlines() if not line.lstrip().startswith("#")
    )


def test_suse_edge_with_aws_target_applies_host_context(tmp_path):
    """Option A: suse-edge + aws host context; no separate *-aws profile.

    aws host-context must force self-signed TLS, not the bare-metal default
    of letsEncrypt: rodeo's managed security group (rodeo/providers/aws.py
    MANAGED_SG_PORTS) only opens 22/8443/30002 to the operator's own IP, so
    the ACME HTTP-01 challenge (port 80) could never complete. See
    test_host_context.py for the full overlay behavior."""
    assert "suse-edge-aws" not in PROFILE_EXAMPLE

    lab = seed_lab("suse-edge", tmp_path / "suse-edge-on-aws", deployment_target="aws")

    plan = yaml.safe_load((lab / "rodeo-plan.yaml").read_text())
    assert plan["type"] == "suse-edge"
    assert plan["deployment_target"] == "aws"
    assert plan["storage"]["backend"] == "nvme"
    assert plan["resources"]["rancher"]["memory_mib"] == 12288
    assert plan["resources"]["eib"]["memory_mib"] == 16384
    assert plan["rancher_tls"]["source"] == "secret"

    edge_lab = seed_lab("suse-edge", tmp_path / "suse-edge", deployment_target="baremetal")
    edge_plan = yaml.safe_load((edge_lab / "rodeo-plan.yaml").read_text())
    assert edge_plan["rancher_tls"]["source"] == "letsEncrypt"
    assert edge_plan["resources"]["rancher"]["memory_mib"] == 8192


def test_seed_lab_normalizes_plan(tmp_path):
    lab = seed_lab("test", tmp_path / "labs" / "mylab")
    plan = lab / "rodeo-plan.yaml"
    assert plan.exists()
    assert (lab / "definition.yaml").exists()

    data = yaml.safe_load(plan.read_text())
    assert data["name"] == "mylab"
    assert data["deployment_target"] == "baremetal"  # default
    # Single-disk safe: no inherited host device.
    assert data.get("storage", {}).get("device", "") == ""
    # File-form credentials (??key), never ??env:.
    for val in data.get("credentials", {}).values():
        assert isinstance(val, str) and val.startswith("??")
        assert not val.startswith("??env:")


def test_seed_lab_takes_a_plan_name_and_keeps_an_existing_one(tmp_path):
    lab = seed_lab("test", tmp_path / "labs" / "lab", name="protect-cloud")
    assert yaml.safe_load((lab / "rodeo-plan.yaml").read_text())["name"] == "protect-cloud"
    seed_lab("test", lab, name="other")  # an existing plan is the operator's
    assert yaml.safe_load((lab / "rodeo-plan.yaml").read_text())["name"] == "protect-cloud"


def test_seed_lab_sets_instruqt_target(tmp_path):
    lab = seed_lab("test", tmp_path / "labs" / "iq", deployment_target="instruqt")
    data = yaml.safe_load((lab / "rodeo-plan.yaml").read_text())
    assert data["deployment_target"] == "instruqt"


def test_seed_lab_preserves_existing_files_without_force(tmp_path):
    lab = tmp_path / "labs" / "x"
    seed_lab("test", lab)
    (lab / "definition.yaml").write_text("definition:\n  name: edited\n")
    seed_lab("test", lab, force=False)  # must not clobber existing files
    assert "edited" in (lab / "definition.yaml").read_text()


def test_no_bundled_profile_reaches_aws_with_letsencrypt(tmp_path):
    """Coherence invariant, not a per-profile test: rodeo's own managed
    security group (rodeo/providers/aws.py MANAGED_SG_PORTS) only ever opens
    22/8443/30002 to the operator's own IP — never 80 or 443. So no bundled
    profile may resolve rancher_tls.source to 'letsEncrypt' once seeded for
    deployment_target=aws, no matter what the profile's own bare-metal
    default is. This is what should have caught the 2026-09-16 suse-edge
    regression: that bug shipped because the test covering it was rewritten
    to match the new (broken) value instead of asserting this rule. Any
    *future* profile that ships (or grows) a rancher_tls default must clear
    this bar too, automatically, without anyone remembering to special-case it."""
    for profile in PROFILE_EXAMPLE:
        lab = seed_lab(profile, tmp_path / f"aws-{profile}", deployment_target="aws")
        plan = yaml.safe_load((lab / "rodeo-plan.yaml").read_text())
        tls = plan.get("rancher_tls")
        if tls is not None:
            assert tls.get("source") != "letsEncrypt", (
                f"profile {profile!r} seeds rancher_tls.source=letsEncrypt on aws, "
                "but the managed security group never opens port 80/443 — the "
                "ACME challenge can never complete. Use a self-signed source "
                "(e.g. 'secret') via a host_context.py aws overlay instead."
            )


def test_seed_lab_verifies_every_bundled_profile_copies_cleanly(tmp_path):
    """Baseline: every real bundled profile must pass the integrity check
    seed_lab() now runs after copying (see _verify_seed_copy) — this would
    fail loudly if any profile's source tree had a file that legitimately
    can't be copied (permissions, a broken symlink, etc.)."""
    for profile in PROFILE_EXAMPLE:
        seed_lab(profile, tmp_path / f"integrity-{profile}")


def test_verify_seed_copy_raises_on_missing_file(tmp_path):
    """Regression 2026-09-18: seeding virt-workshop on a fresh AWS host
    once produced a custom/scripts/ with only a stray .gitkeep instead of its
    3 real scripts — rodeo up reported success anyway, and custom_scripts
    silently no-op'd on the missing pre-lab state. Root cause was never
    pinned down (reproducing the exact same seed_lab() call immediately
    after, on the same host, worked correctly), so the fix is defense in
    depth: _verify_seed_copy (run by seed_lab after every copy) must fail
    loudly on an incomplete result, whatever causes it."""
    from rodeo.labseed import _verify_seed_copy

    src = tmp_path / "src"
    (src / "custom" / "scripts").mkdir(parents=True)
    (src / "custom" / "scripts" / "50-image-cache.sh").write_text("#!/bin/sh\n")
    (src / "custom" / "scripts" / "70-webserver-prod.sh").write_text("#!/bin/sh\n")

    dest = tmp_path / "dest"
    (dest / "custom" / "scripts").mkdir(parents=True)
    (dest / "custom" / "scripts" / "50-image-cache.sh").write_text("#!/bin/sh\n")
    # 70-webserver-prod.sh never made it — exactly the observed failure shape.
    (dest / "custom" / "scripts" / ".gitkeep").touch()

    try:
        _verify_seed_copy(src, dest, copied=[src / "custom"])
        assert False, "expected _verify_seed_copy to raise on a missing file"
    except RuntimeError as exc:
        assert "70-webserver-prod.sh" in str(exc)
        assert "missing" in str(exc)


def test_verify_seed_copy_ignores_items_not_freshly_copied(tmp_path):
    """A force=False re-run skips items that already exist at dest (e.g. a
    student's own hand-edits) — those must never be flagged as 'corrupt' just
    for differing from the pristine source. Mirrors what
    test_seed_lab_preserves_existing_files_without_force exercises through
    the real seed_lab() call."""
    from rodeo.labseed import _verify_seed_copy

    src = tmp_path / "src"
    src.mkdir()
    (src / "definition.yaml").write_text("definition:\n  name: original\n")

    dest = tmp_path / "dest"
    dest.mkdir()
    (dest / "definition.yaml").write_text("definition:\n  name: edited\n")

    # definition.yaml was NOT in `copied` (force=False left it alone) — must not raise.
    _verify_seed_copy(src, dest, copied=[])


def test_old_virt_workshop_names_still_resolve(tmp_path, capsys):
    """Renamed 2026-11-13: the -aws names keep working and point to the new profiles."""
    from rodeo.labseed import canonical_profile, example_dir, profile_kind

    assert canonical_profile("virt-workshop-aws") == "virt-workshop"
    assert canonical_profile("virt-workshop-aws-2n") == "virt-workshop-2n"
    assert canonical_profile("harvester") == "harvester"
    assert "renamed to 'virt-workshop'" in capsys.readouterr().err
    assert profile_kind("virt-workshop-aws") == "bundled"
    assert example_dir("virt-workshop-aws-2n").name == "virt-workshop-2n"
    lab = seed_lab("virt-workshop-aws", tmp_path / "lab")
    assert (lab / "custom" / "scripts").is_dir()


def test_fill_missing_from_profile_adds_extras_but_keeps_the_plan(tmp_path):
    from rodeo.labseed import fill_missing_from_profile

    lab = tmp_path / "rodeo-lab"
    lab.mkdir()
    shipped = "name: from-the-laptop\n"
    (lab / "rodeo-plan.yaml").write_text(shipped)
    (lab / "checks").mkdir()
    (lab / "checks" / "mine.sh").write_text("echo mine\n")

    added = fill_missing_from_profile("virt-workshop-aws", lab)

    assert "custom" in added and "checks" not in added
    assert (lab / "custom" / "scripts" / "70-webserver-prod.sh").is_file()
    assert (lab / "rodeo-plan.yaml").read_text() == shipped
    assert sorted(p.name for p in (lab / "checks").iterdir()) == ["mine.sh"]
    assert fill_missing_from_profile("virt-workshop", lab) == []


def test_fill_missing_from_profile_ignores_non_bundled(tmp_path):
    from rodeo.labseed import fill_missing_from_profile

    assert fill_missing_from_profile("no-such-profile", tmp_path) == []


def test_seed_lab_accepts_remote_target(tmp_path):
    """`rodeo up --target remote` on a new lab used to crash in normalize_plan."""
    lab = seed_lab("rancher-test", tmp_path / "remote-lab", deployment_target="remote")
    plan = yaml.safe_load((lab / "rodeo-plan.yaml").read_text())
    assert plan["deployment_target"] == "remote"


def test_reseeding_a_trusted_lab_keeps_it_trusted(tmp_path):
    """rodeo up --profile on an existing lab adds the files a newer rodeo ships
    (player.yaml here) and normalizes the plan: the lab must stay trusted."""
    from rodeo.config import is_lab_trusted, trust_lab

    lab = seed_lab("rancher", tmp_path / "labs" / "r")
    (lab / "player.yaml").unlink()
    trust_lab(lab)
    seed_lab("rancher", lab, force=False)
    assert (lab / "player.yaml").is_file()
    assert is_lab_trusted(lab)


def test_reseeding_does_not_trust_an_edited_lab(tmp_path):
    from rodeo.config import is_lab_trusted

    lab = seed_lab("rancher", tmp_path / "labs" / "r")
    assert is_lab_trusted(lab)
    (lab / "definition.yaml").write_text("definition:\n  name: edited\n")
    assert not is_lab_trusted(lab)
    seed_lab("rancher", lab, force=False)
    assert not is_lab_trusted(lab)


def test_reseeding_from_another_profile_does_not_keep_trust(tmp_path):
    """Trust covers what the operator approved: files from a different profile
    landing in the lab need a new review."""
    from rodeo.config import is_lab_trusted

    lab = seed_lab("rancher", tmp_path / "labs" / "r")
    assert is_lab_trusted(lab)
    seed_lab("harvester", lab, force=False)
    assert (lab / "harvester1").exists()
    assert not is_lab_trusted(lab)


def test_reseeding_leaves_an_existing_plan_alone(tmp_path):
    from rodeo.config import is_lab_trusted, trust_lab

    lab = seed_lab("rancher", tmp_path / "labs" / "r")
    plan = lab / "rodeo-plan.yaml"
    data = yaml.safe_load(plan.read_text())
    data["storage"] = {**(data.get("storage") or {}), "device": "/dev/nvme1n1"}
    plan.write_text(yaml.safe_dump(data))
    trust_lab(lab)
    seed_lab("rancher", lab, force=False)
    assert yaml.safe_load(plan.read_text())["storage"]["device"] == "/dev/nvme1n1"
    assert is_lab_trusted(lab)
