"""#474: rodeo clean removes only VMs that carry rodeo's mark, lists them first, and stops when ownership is unreadable."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from rodeo.commands import clean as clean_mod
from rodeo.engine import libvirt as libvirt_mod


def marked(plan: str) -> str:
    return f"<domain><name>x</name><description>rodeo:plan={plan}</description></domain>"


UNMARKED = "<domain><name>x</name></domain>"


class _Dom:
    def __init__(self, name, xml):
        self._n, self._x = name, xml

    def name(self):
        return self._n

    def XMLDesc(self, *a):
        return self._x


def fake_driver(domains: dict[str, str], destroyed: list[str], *, broken: bool = False):
    class Conn:
        def listAllDomains(self, *a):
            return [_Dom(n, x) for n, x in domains.items()]

        def lookupByName(self, n):
            return _Dom(n, domains[n])

    class FakeLv:
        def __init__(self, uri="qemu:///system"):
            self.conn = Conn()

        def __enter__(self):
            if broken:
                raise RuntimeError("libvirt not reachable")
            return self

        def __exit__(self, *exc):
            return False

        def list_all_domain_names(self):
            return sorted(domains)

        def domain_xml(self, name):
            return domains.get(name, "")

        def domains_owned_by(self, plan):
            return sorted(n for n, x in domains.items() if libvirt_mod.plan_from_domain_xml(x) == plan)

        def ownership_map(self):
            out: dict[str, list[str]] = {}
            for n, x in sorted(domains.items()):
                if owner := libvirt_mod.plan_from_domain_xml(x):
                    out.setdefault(owner, []).append(n)
            return out

        def is_running(self, name):
            return False

        def destroy(self, name):
            destroyed.append(name)

        def __getattr__(self, attr):
            return lambda *a, **k: None

    return FakeLv


@pytest.fixture
def host(monkeypatch):
    """A fake host: set .domains, read .destroyed and .virsh (any virsh destroy/undefine run)."""
    class Host:
        domains: dict[str, str] = {}
        destroyed: list[str] = []
        virsh: list[list[str]] = []
        broken = False

        def install(self):
            drv = fake_driver(self.domains, self.destroyed, broken=self.broken)
            monkeypatch.setattr(clean_mod, "LibvirtDriver", drv)
            monkeypatch.setattr(libvirt_mod, "LibvirtDriver", drv)

    h = Host()
    h.domains, h.destroyed, h.virsh = {}, [], []
    real_run = subprocess.run

    def fake_run(cmd, *a, **k):
        if isinstance(cmd, (list, tuple)) and cmd and str(cmd[0]).endswith("virsh"):
            h.virsh.append(list(cmd))
            if any(w in cmd for w in ("destroy", "undefine")):
                h.destroyed.append(str(cmd[-1]))
            return subprocess.CompletedProcess(cmd, 0, stdout="\n".join(h.domains), stderr="")
        return real_run(cmd, *a, **k)

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(clean_mod, "is_root", lambda: True)
    monkeypatch.setattr(clean_mod, "_protected_objects", lambda *a, **k: [])
    monkeypatch.setattr(clean_mod, "_destroy_lever_stacks", lambda *a, **k: False)
    return h


def lab(tmp_path: Path, name: str, vms: list[str]) -> Path:
    d = tmp_path / name
    d.mkdir()
    images = tmp_path / "images"
    images.mkdir(exist_ok=True)
    plan = {"name": name, "type": "rancher", "storage": {"image_dir": str(images)},
            "vms": {v: {} for v in vms}}
    (d / "rodeo-plan.yaml").write_text(yaml.dump(plan))
    return d


def run(args, input=None):
    return CliRunner().invoke(clean_mod.clean_cmd, args, input=input)


def test_clean_all_never_picks_a_vm_by_its_name(tmp_path, host):
    host.domains.update({
        "rancher": marked("lab1"),
        "other-lab-node": marked("lab2"),
        "knowledge-base": UNMARKED,
        "my-rancher-prod": UNMARKED,
    })
    host.install()
    d = lab(tmp_path, "lab1", ["rancher"])
    result = run(["--all", "--yes", "--hard", "--config-dir", str(d)])
    assert result.exit_code == 0, result.output
    assert sorted(set(host.destroyed) & set(host.domains)) == ["other-lab-node", "rancher"]
    assert "knowledge-base" in result.output and "my-rancher-prod" in result.output
    assert "--include-unmarked" in result.output


def test_lab_clean_skips_an_unmarked_vm_with_a_planned_name(tmp_path, host):
    host.domains.update({"rancher": marked("lab1"), "k3s": UNMARKED})
    host.install()
    d = lab(tmp_path, "lab1", ["rancher", "k3s"])
    result = run(["--yes", "--hard", "--config-dir", str(d)])
    assert result.exit_code == 0, result.output
    assert sorted(set(host.destroyed) & set(host.domains)) == ["rancher"]
    assert "k3s" in result.output and "--include-unmarked" in result.output


def test_include_unmarked_takes_the_planned_unmarked_vm_too(tmp_path, host):
    host.domains.update({"rancher": marked("lab1"), "k3s": UNMARKED})
    host.install()
    d = lab(tmp_path, "lab1", ["rancher", "k3s"])
    result = run(["--yes", "--hard", "--include-unmarked", "--config-dir", str(d)])
    assert result.exit_code == 0, result.output
    assert sorted(set(host.destroyed) & set(host.domains)) == ["k3s", "rancher"]


def test_the_prompt_lists_each_vm_and_its_lab_first(tmp_path, host):
    host.domains.update({"rancher": marked("lab1")})
    host.install()
    d = lab(tmp_path, "lab1", ["rancher"])
    result = run(["--hard", "--config-dir", str(d)], input="n\n")
    assert result.exit_code != 0
    head = result.output.split("Continue?")[0]
    assert "rancher" in head and "lab1" in head
    assert host.destroyed == []


def test_unreadable_ownership_stops_clean(tmp_path, host):
    host.domains.update({"rancher": marked("lab1"), "k3s": UNMARKED})
    host.broken = True
    host.install()
    d = lab(tmp_path, "lab1", ["rancher", "k3s"])
    result = run(["--yes", "--hard", "--config-dir", str(d)])
    assert result.exit_code != 0, result.output
    assert host.destroyed == []
