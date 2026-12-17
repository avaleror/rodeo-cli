"""BYOS image choice and deregister-on-destroy for cloud labs with a registration block (#417)."""
from __future__ import annotations

import pytest

from rodeo import registration as reg
from rodeo.config import ConfigError
from rodeo.deployment import lifecycle
from rodeo.providers import aws, gcp
from rodeo.providers.base import DeprovisionResult, ProvisionedHost
from rodeo.providers.remote_up import _provider_cfg

FLAG = reg.PROVIDER_FLAG


class _EC2:
    def __init__(self):
        self.calls = []

    def describe_images(self, Owners, Filters):
        self.calls.append((list(Owners), Filters[0]["Values"][0]))
        return {"Images": [{"ImageId": "ami-x", "CreationDate": "2026-12-01"}]}


def _provider():
    return aws.AwsHostProvider(ec2_client=_EC2(), sleep=lambda s: None)


def test_resolve_ami_payg_without_flag():
    p = _provider()
    p.resolve_ami(p._ec2, {})
    assert p._ec2.calls == [(list(aws.DEFAULT_AMI_OWNERS), aws.DEFAULT_AMI_NAME_FILTER)]


def test_resolve_ami_byos_with_flag():
    p = _provider()
    p.resolve_ami(p._ec2, {FLAG: True})
    assert p._ec2.calls == [(list(aws.BYOS_AMI_OWNERS), aws.BYOS_AMI_NAME_FILTER)]


def test_explicit_ami_wins_over_byos():
    p = _provider()
    assert p.resolve_ami(p._ec2, {FLAG: True, "ami": "ami-pinned"}) == "ami-pinned"
    assert p._ec2.calls == []


def test_explicit_owners_only_keep_byos_filter():
    assert aws.default_ami_filter({"ami_owners": ["1"]}, registration=True) == (aws.BYOS_AMI_NAME_FILTER, ["1"])
    assert aws.default_ami_filter({"ami_name_filter": "x*"}, registration=True) == (
        "x*", list(aws.DEFAULT_AMI_OWNERS))


def test_byos_filter_matches_the_marketplace_name_only():
    import fnmatch

    filt = aws.BYOS_AMI_NAME_FILTER.replace("????????", "[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]")
    assert fnmatch.fnmatchcase("suse-sles-16-0-byos-v20261030-hvm-ssd-x86_64-prod-jmoiuomj7bnek", filt)
    for other in ("suse-sles-16-0-byos-v20261030-chost-hvm-ssd-x86_64",
                  "suse-sles-16-0-sap-byos-v20261030-hvm-ssd-x86_64",
                  "suse-sles-16-0-byos-v20261030-hardened-hvm-ssd-x86_64",
                  "suse-sles-16-0-byos-v20261030-ecs-hvm-ssd-x86_64"):
        assert not fnmatch.fnmatchcase(other, filt), other


def test_provider_cfg_carries_the_flag_only_with_registration():
    base = {"deployment_target": "aws", "provider": {"type": "aws", FLAG: True}}
    assert FLAG not in _provider_cfg(base)  # a hand-written flag in provider: is ignored
    assert _provider_cfg({**base, "registration": {"regcode": "X"}})[FLAG] is True


def test_gcp_validate_fails_early_without_byos_family():
    p = gcp.GcpHostProvider(sleep=lambda s: None)
    cfg = {"type": "gcp", "instance_type": "n2-standard-32", FLAG: True}
    with pytest.raises(ConfigError, match="image_family"):
        p.validate(cfg)
    p.validate({**cfg, "image_project": "p", "image_family": "f"})
    p.validate({**cfg, "image": "projects/p/global/images/i"})
    p.validate({k: v for k, v in cfg.items() if k != FLAG})


def test_gcp_family_with_registration_defaults_project():
    assert gcp.default_image({"image_family": "f"}, registration=True) == (gcp.DEFAULT_IMAGE_PROJECT, "f")


class _Store:
    def __init__(self, hosts):
        self.hosts = hosts

    def load(self):
        return self.hosts

    def save(self, hosts):
        pass

    def forget(self, ids):
        pass


class _Prov:
    def __init__(self, order):
        self.order = order

    def deprovision(self, spec, cfg):
        self.order.append("deprovision")
        return [DeprovisionResult(id="primary", ok=True)]


def _dep(cfg):
    host = ProvisionedHost(id="primary", ssh="1.2.3.4", public_ip="1.2.3.4", provider_id="i-1")
    return lifecycle.Deployment(name="lab", host_ids=["primary"], ssh_user="ec2-user", identity_file="k",
                                provider_cfg=cfg, store=_Store([host]))


def test_release_deregisters_then_terminates():
    order, warned = [], []

    def ssh_run(host, argv):
        order.append(("ssh", host.id, argv[-2:]))
        return 1

    lifecycle.release(_dep({"type": "aws", FLAG: True}), get_provider_fn=lambda _t: _Prov(order),
                      ssh_run=ssh_run, warn=warned.append)
    assert order == [("ssh", "primary", ["registration", "deregister"]), "deprovision"]
    assert len(warned) == 1 and "primary" in warned[0]


def test_release_without_registration_never_ssh():
    order = []

    def ssh_run(host, argv):
        raise AssertionError("no SSH before terminate without registration")

    lifecycle.release(_dep({"type": "aws"}), get_provider_fn=lambda _t: _Prov(order), ssh_run=ssh_run)
    assert order == ["deprovision"]


def test_ssh_runner_runs_in_the_lab_dir(monkeypatch):
    seen = {}

    class _R:
        rc = 0

    def fake_run_remote(inv, fh, argv, timeout):
        seen.update(argv=argv, host=fh.ssh, user=inv.defaults["ssh_user"])
        return _R()

    monkeypatch.setattr("rodeo.fleet.ssh_exec.run_remote", fake_run_remote)
    dep = _dep({"type": "aws", FLAG: True, "lab_dir": "/root/my lab"})
    rc = lifecycle._ssh_runner(dep)(dep.store.load()[0], ["sudo", "rodeo", "registration", "deregister"])
    assert rc == 0 and seen["host"] == "1.2.3.4" and seen["user"] == "ec2-user"
    assert seen["argv"] == ["bash", "-c", "cd '/root/my lab' && rodeo registration deregister"]


# --------------------------------------------------------------------------- #
# Round 2: register the host before install.sh runs zypper
# --------------------------------------------------------------------------- #

import base64  # noqa: E402
import io  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tarfile  # noqa: E402

from rodeo.providers import remote_up as ru  # noqa: E402

REGCODE = "SECRET-REGCODE-123"
CFG_REG = {"name": "lab", "provider": {"type": "aws"},
           "registration": {"regcode": REGCODE, "server": "https://rmt.example.com",
                            "email": "ops@example.com", "packages": ["tuned"]}}


def _script(**kw):
    return ru.remote_up_script(lab_dir="/root/lab", profile="test", ship_plan=True, **kw)


def test_preregister_runs_before_the_installer():
    script = _script(preregister=True)
    boot = ru.bootstrap_fragment(install_url=ru._DEFAULT_INSTALL, ref=None)
    assert script.index("suseconnect") < script.index(boot)
    assert script.index("base64 -d") < script.index("suseconnect")


def test_regcode_is_not_in_the_script(monkeypatch):
    seen = {}
    monkeypatch.setattr(ru, "run_remote", lambda inv, fh, argv, **kw: seen.update(argv=argv, **kw)
                        or type("R", (), {"ok": True, "rc": 0, "stdout": "", "stderr": ""})())
    monkeypatch.setattr(ru, "pack_plan_files", lambda lab, **kw: seen.update(pack=kw) or "TAR")
    monkeypatch.setattr(ru, "resolve_ssh_identity", lambda **kw: "/k")
    ru.run_remote_up(CFG_REG, ProvisionedHost(id="h", ssh="1.2.3.4", public_ip="1.2.3.4"),
                     plan_dir=ru.Path("/lab"))
    script = seen["argv"][-1]
    assert ".rodeo-preregister" in script
    assert REGCODE not in script and REGCODE not in " ".join(seen["argv"])
    assert REGCODE.encode() in seen["pack"]["preregister"]


def _members(b64: str) -> dict[str, tarfile.TarInfo]:
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode(b64))) as tar:
        return {m.name: m for m in tar.getmembers()}


def test_packed_tar_holds_preregister_only_with_the_block(tmp_path):
    lab = tmp_path / "lab"
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text("name: x\n")
    without = _members(ru.pack_plan_files(lab, preregister=ru.preregister_payload({"name": "x"})))
    assert ".rodeo-preregister" not in without
    payload = ru.preregister_payload(CFG_REG)
    assert payload == f"{REGCODE}\nhttps://rmt.example.com\nops@example.com\n".encode()
    members = _members(ru.pack_plan_files(lab, preregister=payload))
    assert members[".rodeo-preregister"].mode == 0o600


def test_no_block_leaves_the_script_unchanged():
    assert _script() == _script(preregister=False)
    assert "preregister" not in _script() and "suseconnect" not in _script()


def test_registration_without_shipped_plan_is_a_config_error():
    with pytest.raises(ConfigError, match="registration"):
        ru.remote_up_script(lab_dir="/root/lab", profile="t", preregister=True)
    with pytest.raises(ConfigError, match="registration"):
        ru.execute_aws_up(CFG_REG, plan_dir=None, get_provider_fn=lambda t: pytest.fail("provisioned"))


def _run_fragment(tmp_path, *, registered: bool, fail: bool = False):
    if not shutil.which("bash"):
        pytest.skip("bash not available")
    lab = tmp_path / "lab"
    lab.mkdir()
    (lab / ".rodeo-preregister").write_bytes(ru.preregister_payload(CFG_REG))
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "calls"
    status = '[{"identifier":"SLES","status":"Registered"}]' if registered else \
        '[{"identifier":"SLES","status":"Not Registered"}]'
    fake = bindir / "suseconnect"
    fake.write_text(
        "#!/bin/bash\n"
        f'if [ "$1" = --status ]; then echo \'{status}\'; exit 0; fi\n'
        f'echo "argv: $*" >> {log}; echo "stdin: $(cat)" >> {log}\n'
        f"exit {1 if fail else 0}\n"
    )
    fake.chmod(0o755)
    env = {"PATH": f"{bindir}:/usr/bin:/bin"}
    proc = subprocess.run(
        ["bash", "-c", "set -euo pipefail; " + ru.preregister_fragment(str(lab)) + "echo AFTER"],
        env=env, text=True, capture_output=True,
    )
    return lab, log, proc


def test_fragment_registers_and_writes_the_mark(tmp_path):
    import json

    lab, log, proc = _run_fragment(tmp_path, registered=False)
    assert proc.returncode == 0, proc.stderr
    assert "AFTER" in proc.stdout
    calls = log.read_text()
    assert "argv: -r - --url https://rmt.example.com -e ops@example.com" in calls
    assert f"stdin: {REGCODE}" in calls
    mark = lab / reg.MARK
    data = json.loads(mark.read_text())
    assert data["server"] == "https://rmt.example.com" and data["registered_by"] == "rodeo"
    assert data["registered_at"].endswith("+00:00")
    assert REGCODE not in mark.read_text()
    assert oct(mark.stat().st_mode & 0o777) == "0o600"
    assert reg.read_mark(lab) is not None
    assert not (lab / ".rodeo-preregister").exists()


def test_fragment_skips_an_already_registered_host(tmp_path):
    lab, log, proc = _run_fragment(tmp_path, registered=True)
    assert proc.returncode == 0, proc.stderr
    assert not log.exists()
    assert not (lab / reg.MARK).exists()
    assert not (lab / ".rodeo-preregister").exists()


def test_fragment_failure_stops_the_script_and_still_deletes_the_file(tmp_path):
    lab, _, proc = _run_fragment(tmp_path, registered=False, fail=True)
    assert proc.returncode != 0
    assert "AFTER" not in proc.stdout
    assert not (lab / reg.MARK).exists()
    assert not (lab / ".rodeo-preregister").exists()
    assert REGCODE not in proc.stdout + proc.stderr


def test_fragment_does_nothing_without_the_file(tmp_path):
    proc = subprocess.run(["bash", "-c", "set -euo pipefail; "
                           + ru.preregister_fragment(str(tmp_path)) + "echo AFTER"],
                          text=True, capture_output=True)
    assert proc.returncode == 0 and "AFTER" in proc.stdout


# --------------------------------------------------------------------------- #
# A regcode from ??cmd:/??env:/??file: resolves on the laptop only
# --------------------------------------------------------------------------- #

def _unpack(b64: str) -> dict[str, bytes]:
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode(b64))) as tar:
        return {m.name: tar.extractfile(m).read() for m in tar.getmembers()}


def _lab(tmp_path, monkeypatch, regcode_yaml: str):
    monkeypatch.setattr(ru, "rodeo_secrets_path", lambda: tmp_path / "none.yaml")
    lab = tmp_path / "lab"
    lab.mkdir()
    (lab / "rodeo-plan.yaml").write_text(f"name: x\nregistration:\n  regcode: {regcode_yaml}\n")
    return lab


def test_source_regcode_ships_resolved_and_the_host_runs_nothing(tmp_path, monkeypatch):
    import yaml

    from rodeo.config import load_config

    lab = _lab(tmp_path, monkeypatch, "'??cmd:security find-generic-password -w -s scc'")
    files = _unpack(ru.pack_plan_files(lab, with_secrets=True, regcode=REGCODE))
    plan = files["rodeo-plan.yaml"].decode()
    assert "??cmd:" not in plan and "??rodeo_shipped_regcode" in plan
    assert REGCODE not in plan
    secrets = yaml.safe_load(files[".rodeo-shipped-secrets.yaml"])
    assert secrets == {"rodeo_shipped_regcode": REGCODE}

    # The host: the shipped secrets, a ??key in the plan; nothing to run, no variable to read.
    host = tmp_path / "host"
    host.mkdir()
    (host / "rodeo-plan.yaml").write_bytes(files["rodeo-plan.yaml"])
    (host / ".rodeo-secrets.yaml").write_bytes(files[".rodeo-shipped-secrets.yaml"])
    monkeypatch.setattr("rodeo.config.subprocess.run",
                        lambda *a, **k: pytest.fail("the host ran the laptop's command"))
    cfg = load_config(host / "rodeo-plan.yaml", config_dir=host, secrets="keys")
    assert reg.parse(cfg).regcode == REGCODE


def test_source_regcode_per_arch_ships_each_entry(tmp_path, monkeypatch):
    import yaml

    lab = _lab(tmp_path, monkeypatch,
               "{x86_64: '??env:SCC_X86', aarch64: '??env:SCC_ARM'}")
    monkeypatch.delenv("SCC_X86", raising=False)
    files = _unpack(ru.pack_plan_files(
        lab, with_secrets=True, regcode={"x86_64": "X86-CODE", "aarch64": "ARM-CODE"}))
    plan = yaml.safe_load(files["rodeo-plan.yaml"])
    assert plan["registration"]["regcode"] == {
        "x86_64": "??rodeo_shipped_regcode_x86_64", "aarch64": "??rodeo_shipped_regcode_aarch64"}
    assert yaml.safe_load(files[".rodeo-shipped-secrets.yaml"]) == {
        "rodeo_shipped_regcode_x86_64": "X86-CODE", "rodeo_shipped_regcode_aarch64": "ARM-CODE"}


def test_plain_key_regcode_ships_as_before(tmp_path, monkeypatch):
    lab = _lab(tmp_path, monkeypatch, "'??scc_regcode'")
    before = (lab / "rodeo-plan.yaml").read_bytes()
    files = _unpack(ru.pack_plan_files(lab, with_secrets=True, regcode=REGCODE))
    assert files["rodeo-plan.yaml"] == before


def test_unresolved_source_stops_without_the_code(tmp_path, monkeypatch):
    lab = _lab(tmp_path, monkeypatch, "'??env:SCC_MISSING'")
    with pytest.raises(ConfigError, match="registration.regcode"):
        ru.pack_plan_files(lab, with_secrets=True, regcode="??env:SCC_MISSING")


def test_run_remote_up_passes_the_resolved_regcode(monkeypatch):
    seen = {}
    monkeypatch.setattr(ru, "run_remote", lambda inv, fh, argv, **kw:
                        type("R", (), {"ok": True, "rc": 0, "stdout": "", "stderr": ""})())
    monkeypatch.setattr(ru, "pack_plan_files", lambda lab, **kw: seen.update(kw) or "TAR")
    monkeypatch.setattr(ru, "resolve_ssh_identity", lambda **kw: "/k")
    ru.run_remote_up(CFG_REG, ProvisionedHost(id="h", ssh="1.2.3.4", public_ip="1.2.3.4"),
                     plan_dir=ru.Path("/lab"))
    assert seen["regcode"] == REGCODE


# --------------------------------------------------------------------------- #
# deployment_target: remote: the operator's own host may be aarch64 (a Pi 5)
# --------------------------------------------------------------------------- #

BY_ARCH_REG = {"name": "lab", "registration": {"regcode": {"x86_64": "X86-CODE", "aarch64": "ARM-CODE"}}}


def _remote_up(monkeypatch, cfg, *, uname: str = "aarch64\n", target: str = "baremetal", ok=True):
    seen = {"argv": []}

    def fake_run(inv, fh, argv, **kw):
        seen["argv"].append(list(argv))
        out = uname if list(argv) == ["uname", "-m"] else ""
        return type("R", (), {"ok": ok or argv != ["uname", "-m"], "rc": 0 if ok else 255,
                              "stdout": out, "stderr": ""})()

    monkeypatch.setattr(ru, "run_remote", fake_run)
    monkeypatch.setattr(ru, "pack_plan_files", lambda lab, **kw: seen.update(pack=kw) or "TAR")
    monkeypatch.setattr(ru, "resolve_ssh_identity", lambda **kw: "/k")
    cfg = {**cfg, "deployment_target": "aws" if target == "aws" else "remote"}
    if target == "aws":
        cfg["provider"] = {"type": "aws"}
    ru.run_remote_up(cfg, ProvisionedHost(id="pi", ssh="10.0.0.5", public_ip="10.0.0.5"),
                     plan_dir=ru.Path("/lab"), target=target, ssh_user="root",
                     identity_file="/k")
    return seen


def test_remote_aarch64_host_gets_the_aarch64_code(monkeypatch):
    seen = _remote_up(monkeypatch, BY_ARCH_REG, uname="arm64\n")
    assert seen["pack"]["preregister"].startswith(b"ARM-CODE\n")
    assert ["uname", "-m"] in seen["argv"]


def test_remote_aarch64_host_with_only_its_code(monkeypatch):
    cfg = {"name": "lab", "registration": {"regcode": {"aarch64": "ARM-CODE"}}}
    seen = _remote_up(monkeypatch, cfg)
    assert seen["pack"]["preregister"].startswith(b"ARM-CODE\n")


def test_cloud_target_does_not_ask_the_host(monkeypatch):
    seen = _remote_up(monkeypatch, BY_ARCH_REG, target="aws")
    assert seen["pack"]["preregister"].startswith(b"X86-CODE\n")
    assert ["uname", "-m"] not in seen["argv"]


def test_plain_regcode_on_remote_does_not_ask_the_host(monkeypatch):
    seen = _remote_up(monkeypatch, {"name": "lab", "registration": {"regcode": REGCODE}})
    assert seen["pack"]["preregister"].startswith(REGCODE.encode() + b"\n")
    assert ["uname", "-m"] not in seen["argv"]


def test_unreadable_remote_arch_stops_before_the_deploy(monkeypatch):
    with pytest.raises(ConfigError, match="architecture of pi"):
        _remote_up(monkeypatch, BY_ARCH_REG, ok=False)


def test_shipped_plan_handles_a_source_that_prefixes_another(tmp_path, monkeypatch):
    """??env:SCC must not eat the start of ??env:SCC_ARM (reviewer, 17 Dec)."""
    import yaml as _yaml
    from rodeo.providers import remote_up as ru

    monkeypatch.setenv("SCC", "X86-CODE")
    monkeypatch.setenv("SCC_ARM", "ARM-CODE")
    (tmp_path / "rodeo-plan.yaml").write_text(
        "name: t\nregistration:\n  server: scc\n  regcode:\n"
        "    x86_64: \"??env:SCC\"\n    aarch64: \"??env:SCC_ARM\"\n")
    replace, secrets = ru.regcode_sources(tmp_path, {"x86_64": "X86-CODE", "aarch64": "ARM-CODE"})
    text = ru.replace_sources((tmp_path / "rodeo-plan.yaml").read_text(), replace)
    regcode = _yaml.safe_load(text)["registration"]["regcode"]
    assert secrets[regcode["x86_64"][2:]] == "X86-CODE"
    assert secrets[regcode["aarch64"][2:]] == "ARM-CODE"
