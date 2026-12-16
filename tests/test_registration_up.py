"""Registration in rodeo up and the rodeo registration command (issue #417)."""
import inspect

import pytest
from click.testing import CliRunner

from rodeo import registration as reg
from rodeo.config import ConfigError

SECRET = "SECRET-REGCODE-123"


@pytest.fixture(autouse=True)
def _no_cloudguest(monkeypatch):
    """Tests run the same on a SUSE cloud image as on a laptop."""
    monkeypatch.setattr(reg.shutil, "which", lambda name: None)


class FakeRun:
    def __init__(self, status="[]", fail=None):
        self.calls, self.status, self.fail = [], status, fail or {}

    def __call__(self, argv, stdin=None):
        self.calls.append((list(argv), stdin))
        if argv[:2] == ["suseconnect", "--status"]:
            return 0, self.status
        out = self.fail.get(" ".join(argv[:2]))
        return (1, out) if out is not None else (0, "")


def _cfg(**extra):
    return {"registration": {"regcode": SECRET, **extra}}


def test_host_step_registers_but_leaves_packages_for_later(tmp_path):
    run = FakeRun()
    assert reg.host_step(_cfg(packages=["tuned"], patterns=["kvm_server"]), tmp_path, run) == "registered"
    assert not any(argv[0] == "zypper" for argv, _ in run.calls)

    run = FakeRun()
    assert reg.extras_step(_cfg(packages=["tuned"], patterns=["kvm_server"]), run) is True
    assert run.calls == [(["zypper", "-n", "--gpg-auto-import-keys", "install",
                           "pattern:kvm_server", "tuned"], None)]


def test_extras_step_without_block_or_items_runs_nothing():
    run = FakeRun()
    assert reg.extras_step({}, run) is False
    assert reg.extras_step(_cfg(), run) is False
    assert run.calls == []


def test_failure_names_the_reason_without_the_regcode(tmp_path):
    run = FakeRun(fail={"suseconnect -r": f"\nError: invalid code {SECRET}\n\n"})
    with pytest.raises(ConfigError) as exc:
        reg.host_step(_cfg(), tmp_path, run)
    text = str(exc.value)
    assert "suseconnect -r" in text and "exit 1" in text and "invalid code" in text
    assert SECRET not in text
    assert not (tmp_path / reg.MARK).exists()


def test_failed_product_step_still_leaves_the_mark(tmp_path):
    products = ["sle-module-basesystem/16.0/x86_64"]
    run = FakeRun(fail={"suseconnect -p": "Error: no such product"})
    with pytest.raises(ConfigError, match="suseconnect -p"):
        reg.host_step(_cfg(products=products), tmp_path, run)
    assert (tmp_path / reg.MARK).exists()
    assert SECRET not in (tmp_path / reg.MARK).read_text()

    run = FakeRun()
    assert reg.deregister_step(tmp_path, run) is True
    assert run.calls == [(["suseconnect", "-d"], None)]
    assert not (tmp_path / reg.MARK).exists()


def test_failed_extras_raise_with_reason():
    run = FakeRun(fail={"zypper -n": "No provider of 'nope' found."})
    with pytest.raises(ConfigError, match="No provider"):
        reg.extras_step(_cfg(packages=["nope"]), run)


def test_force_deregister_without_mark(tmp_path):
    run = FakeRun()
    assert reg.deregister_step(tmp_path, run, force=True) is True
    assert run.calls == [(["suseconnect", "-d"], None)]


def test_regcode_placeholder_is_never_generated(tmp_path):
    from rodeo.secretgen import ensure_plan_secrets

    plan = {"registration": {"regcode": "??scc_regcode"}, "credentials": {"pw": "??lab_pw"}}
    generated, missing = ensure_plan_secrets(plan, path=tmp_path / "secrets.yaml",
                                             lab_path=tmp_path / "lab" / ".rodeo-secrets.yaml")
    assert missing == ["scc_regcode"]
    assert generated == ["lab_pw"]


def test_plan_has_registration(tmp_path):
    from rodeo.commands.up_cmd import _plan_has_registration

    assert _plan_has_registration(None) is False
    assert _plan_has_registration(tmp_path) is False
    (tmp_path / "rodeo-plan.yaml").write_text("type: kvm-hosts\n")
    assert _plan_has_registration(tmp_path) is False
    (tmp_path / "rodeo-plan.yaml").write_text("type: kvm-hosts\nregistration:\n  regcode: ??scc_regcode\n")
    assert _plan_has_registration(tmp_path) is True


def test_up_installs_extras_after_install_deps():
    from rodeo.commands import up_cmd

    src = inspect.getsource(up_cmd._register_host)
    assert src.index("host_step") < src.index("_ensure_host_ready") < src.index("extras_step")


def test_cli_status_shows_table_and_mark(tmp_path, monkeypatch):
    from rodeo.commands import registration_cmd as cmd

    reg.host_step(_cfg(server="https://rmt.example.com"), tmp_path, FakeRun())
    monkeypatch.setattr(reg, "sudo_run", FakeRun(
        status='[{"identifier":"SLES","version":"16.0","status":"Registered"}]'))
    res = CliRunner().invoke(cmd.registration_cmd, ["status", "--dir", str(tmp_path)])
    assert res.exit_code == 0, res.output
    assert "SLES" in res.output and "Registered" in res.output
    assert "Registered by rodeo" in res.output and "rmt.example.com" in res.output


def test_cli_deregister_without_mark_does_nothing(tmp_path, monkeypatch):
    from rodeo.commands import registration_cmd as cmd

    run = FakeRun()
    monkeypatch.setattr(reg, "sudo_run", run)
    res = CliRunner().invoke(cmd.registration_cmd, ["deregister", "--dir", str(tmp_path)])
    assert res.exit_code == 0, res.output
    assert run.calls == []


def test_cli_deregister_failure_exits_nonzero_and_keeps_mark(tmp_path, monkeypatch):
    from rodeo.commands import registration_cmd as cmd

    reg.host_step(_cfg(), tmp_path, FakeRun())
    monkeypatch.setattr(reg, "sudo_run", FakeRun(fail={"suseconnect -d": "boom"}))
    res = CliRunner().invoke(cmd.registration_cmd, ["deregister", "--dir", str(tmp_path)])
    assert res.exit_code == 1
    assert (tmp_path / reg.MARK).exists()


def test_up_custom_profile_with_block_registers_before_install_deps(tmp_path, monkeypatch):
    """rodeo up --profile <custom> from outside the profile: the lab is only known after step 2."""
    import yaml

    from rodeo.commands import up_cmd as up_mod
    from rodeo.labseed import custom_profile_dir, scaffold_profile

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("rodeo.hostos.kvm_host_problem", lambda **kw: "")
    monkeypatch.setattr(up_mod, "detect_host", lambda *a, **k: {
        "is_root": True, "pkg_mgr": "zypper", "has_kvm": True, "nested": True,
        "ram_total_gib": 64, "ram_avail_gib": 64, "cpus": 32,
        "image_dir": "/var/lib/libvirt/images", "disk_free_gib": 900,
        "core_tools": {}, "optional_tools": {}})
    scaffold_profile("regcustom", from_base="rancher")
    plan_path = custom_profile_dir("regcustom") / "rodeo-plan.yaml"
    plan = yaml.safe_load(plan_path.read_text())
    plan["registration"] = {"regcode": "LITERAL-CODE-1", "packages": ["tuned"]}
    plan_path.write_text(yaml.safe_dump(plan))

    order = []
    monkeypatch.setattr(up_mod, "_ensure_host_ready", lambda h, y: order.append("install-deps") or True)
    monkeypatch.setattr(up_mod, "load_config", lambda *a, **k: {})
    monkeypatch.setattr(reg, "host_step", lambda cfg, lab, run=None: order.append("host_step") or "registered")
    monkeypatch.setattr(reg, "extras_step", lambda cfg, run=None: order.append("extras") or True)
    monkeypatch.setattr(up_mod, "is_root", lambda: True)
    monkeypatch.setattr(up_mod, "_deploy", lambda lab, **k: order.append("deploy"))

    res = CliRunner().invoke(up_mod.up_cmd, ["--yes", "--no-tmux", "--target", "baremetal",
                                             "--profile", "regcustom"])
    assert res.exit_code == 0, res.output
    assert order == ["host_step", "install-deps", "extras", "deploy"]


def _proc(rc, out, err, kw=None):
    """A CompletedProcess as subprocess.run would build it for these kwargs."""
    import subprocess

    if (kw or {}).get("stderr") is subprocess.STDOUT:
        out, err = out + err, None
    return subprocess.CompletedProcess([], rc, out, err)


def test_runner_keeps_stderr_out_of_parsed_status(tmp_path, monkeypatch):
    """A sudo warning on stderr must not make a registered host look unregistered."""
    import subprocess

    status = '[{"identifier":"SLES","version":"16.0","status":"Registered"}]'
    calls = []

    def fake(argv, **kw):
        calls.append(argv)
        return _proc(0, status if "--status" in argv else "",
                     "sudo: unable to resolve host kvm01: Name or service not known\n", kw)

    monkeypatch.setattr(subprocess, "run", fake)
    for runner in (reg.default_run, reg.sudo_run):
        calls.clear()
        assert reg.ensure(reg.parse(_cfg()), runner, install=False) == "skipped"
        assert not any("-r" in argv for argv in calls)  # never re-registers


def test_runner_failure_line_comes_from_stderr(monkeypatch):
    import subprocess

    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: _proc(
        67, "", f"Error: Invalid registration code {SECRET}\n", kw) if "-r" in argv else _proc(0, "[]", "", kw))
    with pytest.raises(ConfigError) as exc:
        reg.ensure(reg.parse(_cfg()), reg.default_run)
    assert "Invalid registration code" in str(exc.value) and SECRET not in str(exc.value)


def test_deregister_reason_is_masked_and_cli_prints_it(tmp_path, monkeypatch):
    from rodeo.commands import registration_cmd as cmd

    monkeypatch.setattr(reg.shutil, "which",
                        lambda name: "/usr/sbin/registercloudguest" if name == "registercloudguest" else None)
    reg.host_step(_cfg(), tmp_path, FakeRun())
    monkeypatch.setattr(reg, "sudo_run", FakeRun(fail={"registercloudguest --clean": "x\n[bold]nope[/bold]\n"}))
    res = CliRunner().invoke(cmd.registration_cmd, ["deregister", "--dir", str(tmp_path)])
    assert res.exit_code == 1
    assert "registercloudguest --clean (exit 1): [bold]nope[/bold]" in res.output
    assert (tmp_path / reg.MARK).exists()


def test_deregister_step_exception_gives_reason_and_does_not_raise(tmp_path, monkeypatch):
    monkeypatch.setattr(reg.shutil, "which", lambda name: None)
    reg.host_step(_cfg(), tmp_path, FakeRun())

    def boom(argv, stdin=None):
        raise OSError("no sudo")

    reason = []
    assert reg.deregister_step(tmp_path, boom, reason=reason) is False
    assert reason and reason[0].startswith("suseconnect -d") and "no sudo" in reason[0]


# --------------------------------------------------------------------------- #
# Transactional (immutable) hosts: transactional-update instead of suseconnect
# --------------------------------------------------------------------------- #

TU = ["transactional-update", "--non-interactive"]


def test_transactional_register_keeps_url_and_email_and_regcode_on_stdin(tmp_path, monkeypatch):
    monkeypatch.setattr(reg, "transactional", lambda: True)
    run = FakeRun()
    cfg = _cfg(server="https://rmt.example.com", email="ops@example.com")
    assert reg.host_step(cfg, tmp_path, run) == "registered"
    assert run.calls[1] == (TU + ["register", "-r", "-", "--url", "https://rmt.example.com",
                                  "-e", "ops@example.com"], SECRET + "\n")
    assert all(SECRET not in a for argv, _ in run.calls for a in argv)


def test_transactional_failed_product_names_step_keeps_mark(tmp_path, monkeypatch):
    monkeypatch.setattr(reg, "transactional", lambda: True)
    run = FakeRun(fail={"transactional-update --non-interactive": f"Error {SECRET}"})
    with pytest.raises(ConfigError) as exc:
        reg.host_step(_cfg(), tmp_path, run)
    text = str(exc.value)
    assert "transactional-update --non-interactive register -r -" in text and SECRET not in text
    assert not (tmp_path / reg.MARK).exists()

    class OnlyProducts(FakeRun):
        def __call__(self, argv, stdin=None):
            rc, out = super().__call__(argv, stdin)
            return (1, "no such product") if "-p" in argv else (rc, out)

    with pytest.raises(ConfigError, match="register -p"):
        reg.host_step(_cfg(products=["sle-module-x/16.1/aarch64"]), tmp_path, OnlyProducts())
    assert (tmp_path / reg.MARK).exists()


def test_transactional_detection_survives_statvfs_error(monkeypatch):
    monkeypatch.setattr(reg.shutil, "which", lambda name: "/usr/sbin/transactional-update")

    def boom(path):
        raise OSError("nope")
    monkeypatch.setattr(reg.os, "statvfs", boom)
    assert reg.transactional() is False


def test_up_says_reboot_after_extras_on_transactional_host(tmp_path, monkeypatch):
    from rodeo.commands import up_cmd as up_mod

    monkeypatch.setattr(up_mod, "load_config", lambda *a, **k: {})
    monkeypatch.setattr(up_mod, "_ensure_host_ready", lambda h, y: True)
    monkeypatch.setattr(reg, "host_step", lambda cfg, lab, run=None: "registered")
    monkeypatch.setattr(reg, "extras_step", lambda cfg, run=None: True)
    lines = []
    monkeypatch.setattr(up_mod.console, "print", lambda *a, **k: lines.append(" ".join(map(str, a))))

    monkeypatch.setattr(reg, "transactional", lambda: True)
    up_mod._register_host(tmp_path, {}, True)
    assert sum("reboot" in ln for ln in lines) == 1

    lines.clear()
    monkeypatch.setattr(reg, "transactional", lambda: False)
    up_mod._register_host(tmp_path, {}, True)
    assert not any("reboot" in ln for ln in lines)


def test_transactional_products_and_extras_chain_with_continue(tmp_path, monkeypatch):
    monkeypatch.setattr(reg, "transactional", lambda: True)
    run = FakeRun()
    cfg = _cfg(products=["sle-module-x/16.1/aarch64"], packages=["tree"])
    reg.host_step(cfg, tmp_path, run)
    reg.extras_step(cfg, run)
    tu = [argv for argv, _ in run.calls if argv[0] == "transactional-update"]
    assert tu[0][:4] == TU + ["register", "-r"]
    assert tu[1] == TU + ["--continue", "register", "-p", "sle-module-x/16.1/aarch64"]
    assert tu[2] == TU + ["--continue", "pkg", "install", "tree"]


def test_up_says_reboot_when_only_products_on_transactional_host(tmp_path, monkeypatch):
    from rodeo.commands import up_cmd as up_mod

    monkeypatch.setattr(up_mod, "load_config",
                        lambda *a, **k: _cfg(products=["sle-module-x/16.1/aarch64"]))
    monkeypatch.setattr(up_mod, "_ensure_host_ready", lambda h, y: True)
    monkeypatch.setattr(reg, "host_step", lambda cfg, lab, run=None: "skipped")
    monkeypatch.setattr(reg, "extras_step", lambda cfg, run=None: False)
    lines = []
    monkeypatch.setattr(up_mod.console, "print", lambda *a, **k: lines.append(" ".join(map(str, a))))
    monkeypatch.setattr(reg, "transactional", lambda: True)
    up_mod._register_host(tmp_path, {}, True)
    assert sum("reboot" in ln for ln in lines) == 1


def test_tools_found_in_sbin_without_it_on_path(monkeypatch):
    """A non-root user's PATH on SLES lacks /usr/sbin; rodeo must still see the tools."""
    import os as _os

    class St:
        f_flag = _os.ST_RDONLY

    monkeypatch.setattr(reg.shutil, "which", lambda name: None)
    monkeypatch.setattr(reg.os, "statvfs", lambda path: St())
    monkeypatch.setattr(reg.os, "access",
                        lambda path, mode: path == "/usr/sbin/transactional-update")
    assert reg.transactional() is True


# --------------------------------------------------------------------------- #
# One regcode per architecture
# --------------------------------------------------------------------------- #

def test_arch_error_lists_keys_never_codes():
    cfg = {"registration": {"regcode": {"x86_64": SECRET, "arm64": "ARM-SECRET"}}}
    with pytest.raises(ConfigError) as exc:
        reg.parse(cfg, arch="s390x")
    text = str(exc.value)
    assert "s390x" in text and "aarch64" in text and "x86_64" in text
    assert SECRET not in text and "ARM-SECRET" not in text


@pytest.mark.parametrize("bad", ["", "has space", None, "??scc_other"])
def test_every_mapping_entry_is_checked(bad):
    cfg = {"registration": {"regcode": {"x86_64": SECRET, "aarch64": bad}}}
    with pytest.raises(ConfigError, match="aarch64"):
        reg.parse(cfg, arch="x86_64")


def test_host_step_registers_with_the_hosts_code(tmp_path, monkeypatch):
    monkeypatch.setattr(reg.platform, "machine", lambda: "aarch64")
    cfg = {"registration": {"regcode": {"x86_64": SECRET, "aarch64": "ARM-SECRET"}}}
    run = FakeRun()
    reg.host_step(cfg, tmp_path, run)
    stdins = [stdin for _, stdin in run.calls if stdin]
    assert stdins == ["ARM-SECRET\n"]
