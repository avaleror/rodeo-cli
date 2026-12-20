"""#486: --profile and --target help list every bundled lab and target; no single product or cloud in generic help."""
from __future__ import annotations

from rodeo.commands.deploy import deploy_cmd
from rodeo.commands.destroy_cmd import destroy_cmd
from rodeo.commands.init_cmd import init_cmd
from rodeo.commands.up_cmd import up_cmd
from rodeo.host_context import known_targets
from rodeo.labseed import PROFILE_EXAMPLE


def _help(cmd, name):
    return next(p for p in cmd.params if p.name == name).help or ""


def test_up_profile_help_lists_every_bundled_lab():
    text = _help(up_cmd, "profile")
    missing = [n for n in PROFILE_EXAMPLE if f"'{n}'" not in text and n not in text.split()]
    assert not missing, f"rodeo up --profile help leaves out {missing}"


def test_init_profile_help_lists_every_bundled_lab():
    text = _help(init_cmd, "profile")
    missing = [n for n in PROFILE_EXAMPLE if f"'{n}'" not in text and n not in text.split()]
    assert not missing, f"rodeo init --profile help leaves out {missing}"


def test_up_target_help_lists_every_known_target():
    text = _help(up_cmd, "deployment_target")
    missing = [t for t in known_targets() if f"'{t}'" not in text]
    assert not missing, f"rodeo up --target help leaves out {missing}"


def test_deploy_help_names_no_single_product():
    assert "SUSE Virtualization" not in (deploy_cmd.help or "")
    assert "Harvester" not in (deploy_cmd.help or "")


def test_destroy_cloud_help_names_no_single_cloud():
    assert "(AWS)" not in _help(destroy_cmd, "cloud")
    assert "(AWS)" not in (destroy_cmd.help or "")
