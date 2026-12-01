"""Issue #286: PXE boot artifacts and the Harvester ISO are verified against a pinned
sha512, a bad copy is deleted so the next run downloads it again, and a version
without a pin never passes."""
from __future__ import annotations

import hashlib
import re
import shlex
import subprocess
from pathlib import Path

import jinja2
import pytest
import yaml

import rodeo

ROLES = Path(rodeo.__file__).parent / "data" / "ansible" / "roles"

# From releases.rancher.com/harvester/v<version>/harvester-v<version>-amd64.sha512
# (the same lists match the ISO pins in rodeo/engine/runner.py).
OFFICIAL = {
    "1.8.0": {
        "harvester-v1.8.0-initrd-amd64":
            "07f40f173baeb4e2776d3d74afddc7cc5519b2847fb57746e82a1e994f87a36a8cbfaf0c2434356bdca0ee427eba4b7185d4d714d336e467f3fcdc1130aeaa85",
        "harvester-v1.8.0-rootfs-amd64.squashfs":
            "8b74f814071c1cf250fccff68f1d344c0df0cd32e2b474ca858b9045ef5a0bdaa345db460286a188a8a814f88cd614145b5abdf8dbe0a98ac45f68ac0f071cdc",
        "harvester-v1.8.0-vmlinuz-amd64":
            "a86d11f2276d6f57ae400a8596b18e58010514c3059a44257d10d3a22096446a44e8d0ec831e90f3a8a1cfd091b552f058674b4d9dfa01c2b7425b872d4ce3ac",
    },
    "1.8.1": {
        "harvester-v1.8.1-initrd-amd64":
            "892a0a7d3d7b07c872e4efe9958a97329cbb8ebf4e7eb762f5aaa6919b0543778700f5ba358a7b3e597a8c7e1620e0ebba069cb9efde3b46e9f2a7c6977c8119",
        "harvester-v1.8.1-rootfs-amd64.squashfs":
            "8418fb5a3b72a37c9862a78dcf17e787ab89a74fcd040bd17c144f72ec4f1dda9fd16945e50710991e74b355a737d097f8706eebec7260161187385933bd5e5c",
        "harvester-v1.8.1-vmlinuz-amd64":
            "6aea2747ec2fecf8eaac22e20ef30ec2440d02bc5bd210cf897d311004e25472a1361bbafd9bf3032de249793f63b9a81074c686ec9d381262fb2afab883ab80",
    },
    "1.8.2": {
        "harvester-v1.8.2-initrd-amd64":
            "b87df1711a138c3f0e71941eff9ed97ea7e1fb30c79ff0aa4d4e00540ef425ac394768af6f7ff49e35cd5b17501fa46fb74f7c8e6ec02d1d29dba04fcd8251b0",
        "harvester-v1.8.2-rootfs-amd64.squashfs":
            "b26d476dbc6528c709d31b99220b7ed21e9a39d29fe8ab4062869f9cb88cf96306525a616859ab6dd956fbc27a3673eeecc6aeb1ab6249c5b0f276e888f66c34",
        "harvester-v1.8.2-vmlinuz-amd64":
            "887f4cf4ddd096ecdbc47163af5301b2a15ba7e27fd26f1dfcca135736fea7555c0d0d4f07a2d0af550f650dc2a28212cfb86b1ee17d26f89c54790134daedeb",
    },
}


def test_every_pxe_artifact_is_pinned_to_the_published_digest():
    defaults = yaml.safe_load((ROLES / "pxe_server" / "defaults" / "main.yml").read_text())
    pins = defaults["pxe_harvester_checksums"]
    for version, files in OFFICIAL.items():
        for name, digest in files.items():
            assert pins[version][name] == f"sha512:{digest}", (version, name)


def _shell_tasks(path, needle):
    tasks = yaml.safe_load(path.read_text())
    found = []
    for t in tasks:
        for key in ("ansible.builtin.shell", "shell"):
            if isinstance(t.get(key), str) and needle in t[key]:
                found.append(t[key])
    return found


def _render(script, **vars_):
    env = jinja2.Environment(undefined=jinja2.StrictUndefined)
    env.filters["quote"] = lambda s: shlex.quote(str(s))
    env.filters["regex_replace"] = lambda s, p, r="": re.sub(p, r, str(s))
    env.filters["basename"] = lambda s: Path(str(s)).name
    return env.from_string(script).render(**vars_)


def _run(script, **vars_):
    """Exit code of the rendered task, or 1 when it cannot even render (Ansible fails then too)."""
    try:
        text = _render(script, **vars_)
    except jinja2.UndefinedError:
        return 1
    return subprocess.run(["bash", "-c", text], capture_output=True).returncode


VERSION = "1.8.2"
NAMES = list(OFFICIAL[VERSION])


def _pxe_case(tmp_path, content_for, pins):
    root = tmp_path / "srv"
    (root / "harvester").mkdir(parents=True)
    for name in NAMES:
        (root / "harvester" / name).write_bytes(content_for(name))
    scripts = _shell_tasks(ROLES / "pxe_server" / "tasks" / "files.yml", "sha512sum")
    assert scripts, "files.yml needs a shell task that runs sha512sum on the PXE artifacts"
    codes = [_run(scripts[0], item=name, pxe_http_root=str(root), harvester_version=VERSION,
                  pxe_harvester_checksums=pins) for name in NAMES]
    return root / "harvester", codes


def test_good_pxe_artifacts_pass_and_stay(tmp_path):
    good = b"good"
    pins = {VERSION: {n: "sha512:" + hashlib.sha512(good).hexdigest() for n in NAMES}}
    d, codes = _pxe_case(tmp_path, lambda n: good, pins)
    assert codes == [0] * len(NAMES)
    assert all((d / n).exists() for n in NAMES)


def test_a_corrupt_pxe_artifact_fails_and_is_deleted(tmp_path):
    good = b"good"
    pins = {VERSION: {n: "sha512:" + hashlib.sha512(good).hexdigest() for n in NAMES}}
    bad = NAMES[0]
    d, codes = _pxe_case(tmp_path, lambda n: b"truncated" if n == bad else good, pins)
    assert any(c != 0 for c in codes)
    assert not (d / bad).exists(), "a bad copy must go, or creates: keeps it forever"


def test_an_unpinned_version_never_passes(tmp_path):
    d, codes = _pxe_case(tmp_path, lambda n: b"x", {"9.9.9": {}})
    assert all(c != 0 for c in codes)


def test_a_corrupt_iso_is_deleted(tmp_path):
    scripts = _shell_tasks(ROLES / "vms" / "tasks" / "images.yml", "sha512sum")
    assert scripts
    iso = tmp_path / f"harvester-v{VERSION}-amd64.iso"
    iso.write_bytes(b"truncated")
    code = _run(scripts[0], image_dir=str(tmp_path), harvester_version=VERSION,
                harvester_iso_checksum="sha512:" + hashlib.sha512(b"good").hexdigest())
    assert code != 0
    assert not iso.exists()


@pytest.mark.parametrize("content,ok", [(b"good", True)])
def test_a_good_iso_passes_and_stays(tmp_path, content, ok):
    scripts = _shell_tasks(ROLES / "vms" / "tasks" / "images.yml", "sha512sum")
    iso = tmp_path / f"harvester-v{VERSION}-amd64.iso"
    iso.write_bytes(content)
    code = _run(scripts[0], image_dir=str(tmp_path), harvester_version=VERSION,
                harvester_iso_checksum="sha512:" + hashlib.sha512(b"good").hexdigest())
    assert (code == 0) is ok and iso.exists()
