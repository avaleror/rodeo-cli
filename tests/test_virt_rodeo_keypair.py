"""virt-rodeo: KeyPair prod/default for the track's chapter 3 (walk 2026-12-10).

The block is cut out of 70-payment-gateway-prod.sh and run with a stub
kubectl, so the test needs no cluster.
"""
from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "rodeo/data/examples/virt-rodeo/custom/scripts/70-payment-gateway-prod.sh"
START = "# --- SSH KeyPair prod/default"


def _block() -> str:
    text = SCRIPT.read_text()
    body = text.split(START, 1)[1]
    return START + body.split("\n# --- ", 1)[0]


def _run(tmp_path: Path, exists: bool, lab_key: str = "ssh-ed25519 AAAAlab student") -> tuple[str, str]:
    calls = tmp_path / "calls"
    kubectl = tmp_path / "kubectl"
    kubectl.write_text(
        "#!/bin/bash\n"
        f'echo "$*" >> "{calls}"\n'
        'if [ "$1" = get ]; then exit ' + ("0" if exists else "1") + "; fi\n"
        f'if [ "$1" = create ]; then cat > "{tmp_path}/created.yaml"; fi\n'
    )
    kubectl.chmod(kubectl.stat().st_mode | stat.S_IXUSR)
    prog = 'log(){ echo ">>> $*"; }\nNS=prod\nSSH_PUBKEY="ssh-ed25519 AAAAroot root"\n' \
        f'LAB_VM_PUBKEY="{lab_key}"\n' + _block()
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"}
    out = subprocess.run(["bash", "-c", prog], env=env, capture_output=True, text=True, check=True).stdout
    created = tmp_path / "created.yaml"
    return out, created.read_text() if created.exists() else ""


def test_creates_prod_default_with_the_lab_vm_key(tmp_path):
    out, created = _run(tmp_path, exists=False)
    assert "creating KeyPair prod/default" in out
    assert "kind: KeyPair" in created and "name: default" in created and "namespace: prod" in created
    assert "publicKey: ssh-ed25519 AAAAlab student" in created


def test_falls_back_to_the_root_key_without_a_lab_key(tmp_path):
    _, created = _run(tmp_path, exists=False, lab_key="")
    assert "publicKey: ssh-ed25519 AAAAroot root" in created


def test_never_changes_an_existing_keypair(tmp_path):
    out, created = _run(tmp_path, exists=True)
    assert "already exists" in out and created == ""
    assert not any(line.startswith(("apply", "create", "patch", "delete"))
                   for line in (tmp_path / "calls").read_text().splitlines())
