"""Contract: on SUSE cloud images deregistration goes through registercloudguest --clean."""
from rodeo import registration as reg


def _lab(tmp_path):
    (tmp_path / reg.MARK).write_text('{"server": "scc", "registered_by": "rodeo"}\n')
    (tmp_path / reg.MARK).chmod(0o600)
    return tmp_path


def test_commands_default_unchanged():
    assert reg.deregister_commands() == [["suseconnect", "-d"]]
    assert reg.deregister_commands(cloud_guest=False) == [["suseconnect", "-d"]]


def test_commands_cloud_guest():
    assert reg.deregister_commands(cloud_guest=True) == [["registercloudguest", "--clean"]]


def test_step_uses_registercloudguest_when_present(tmp_path, monkeypatch):
    lab = _lab(tmp_path)
    monkeypatch.setattr(reg.shutil, "which",
                        lambda name: "/usr/sbin/registercloudguest" if name == "registercloudguest" else None)
    calls = []
    assert reg.deregister_step(lab, lambda argv, stdin=None: (calls.append(argv), (0, ""))[1]) is True
    assert calls == [["registercloudguest", "--clean"]]
    assert reg.read_mark(lab) is None


def test_step_uses_suseconnect_elsewhere(tmp_path, monkeypatch):
    lab = _lab(tmp_path)
    monkeypatch.setattr(reg.shutil, "which", lambda name: None)
    calls = []
    assert reg.deregister_step(lab, lambda argv, stdin=None: (calls.append(argv), (0, ""))[1]) is True
    assert calls == [["suseconnect", "-d"]]


def test_failure_reason_reaches_the_operator(tmp_path, monkeypatch, capsys):
    """A failed deregister keeps the mark and says why (the tool's last output line)."""
    from click.testing import CliRunner

    from rodeo.commands.registration_cmd import registration_cmd

    lab = _lab(tmp_path)
    monkeypatch.setattr(reg.shutil, "which", lambda name: None)
    monkeypatch.setattr(reg, "sudo_run", lambda argv, stdin=None: (
        1, "SUSEConnect error: SUSE::Connect::UnsupportedOperation: De-registration is disabled"))
    res = CliRunner().invoke(registration_cmd, ["deregister", "--dir", str(lab)])
    assert res.exit_code == 1
    assert "De-registration is disabled" in res.output
    assert reg.read_mark(lab) is not None
