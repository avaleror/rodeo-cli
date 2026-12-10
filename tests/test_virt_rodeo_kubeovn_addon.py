"""68-kubeovn-addon.sh turns on Harvester's kubeovn-operator add-on, which
suse-virt-rodeo's chapter 5 needs for its OverlayNetwork and VPC subnet.
Run against a stub kubectl that keeps the add-on state in files."""
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "rodeo/data/examples/virt-rodeo/custom/scripts/68-kubeovn-addon.sh"

STUB = r"""#!/bin/bash
state="$STATE"
echo "$*" >> "$state/calls"
case "$*" in
  *"get addons.harvesterhci.io"*"-o jsonpath={.spec.enabled}"*) cat "$state/enabled" ;;
  *"get addons.harvesterhci.io"*"-o jsonpath={.status.status}"*) cat "$state/status" ;;
  *"get addons.harvesterhci.io"*) [ -f "$state/exists" ] ;;
  *"patch addons.harvesterhci.io"*) echo -n true > "$state/enabled"; echo -n AddonDeploySuccessful > "$state/status" ;;
  *) exit 1 ;;
esac
"""


def run(tmp_path, exists=True, enabled="false", status="AddonDisabled"):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "kubectl"
    stub.write_text(STUB)
    stub.chmod(0o755)
    state = tmp_path / "state"
    state.mkdir()
    if exists:
        (state / "exists").touch()
    (state / "enabled").write_text(enabled)
    (state / "status").write_text(status)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "STATE": str(state),
           "KUBECONFIG": "/dev/null", "KUBEOVN_WAIT_SECONDS": "10"}
    out = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)
    calls = (state / "calls").read_text() if (state / "calls").exists() else ""
    return out, calls


def test_disabled_addon_gets_enabled(tmp_path):
    out, calls = run(tmp_path)
    assert out.returncode == 0
    assert "patch addons.harvesterhci.io -n kube-system kubeovn-operator" in calls
    assert "kubeovn-operator deployed" in out.stdout


def test_enabled_addon_is_left_alone(tmp_path):
    out, calls = run(tmp_path, enabled="true", status="AddonDeploySuccessful")
    assert out.returncode == 0
    assert "patch" not in calls
    assert "already enabled" in out.stdout


def test_missing_addon_warns_and_does_not_fail_the_deploy(tmp_path):
    out, calls = run(tmp_path, exists=False)
    assert out.returncode == 0
    assert "warn" in out.stdout
    assert "patch" not in calls
