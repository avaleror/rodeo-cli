"""#443: self-update reinstalls with the [lever] extra, as install.sh does, so a host
set up before lever gets jsonschema."""
from __future__ import annotations

from click.testing import CliRunner

from rodeo.commands import self_update_cmd as su
from tests.test_self_update import FakeGit, _cp, repo  # noqa: F401 - fixture


def test_reinstall_carries_the_lever_extra(repo, monkeypatch):  # noqa: F811
    calls = []
    monkeypatch.setattr(su.subprocess, "run", lambda cmd, *a, **k: calls.append(cmd) or _cp())
    monkeypatch.setattr(su, "_git", FakeGit(head="oldsha", target_sha="newsha", align=True))
    versions = iter(["0.44.0", "0.11.2"])
    monkeypatch.setattr(su, "_installed_version", lambda: next(versions))
    monkeypatch.setattr(su, "_restart_builder", lambda: None)
    result = CliRunner().invoke(su.self_update_cmd, [])
    assert result.exit_code == 0, result.output
    pip = [c for c in calls if isinstance(c, list) and "install" in c]
    assert pip, calls
    assert pip[-1][-1] == f"{repo}[lever]", pip[-1]
