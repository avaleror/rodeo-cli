"""rodeo fleet lab-images and the virt-rodeo 55-sles-images.sh script."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

import rodeo
from rodeo.config import ConfigError
from rodeo.fleet import lab_images as li
from rodeo.fleet.inventory import load_inventory
from rodeo.fleet.ssh_exec import RemoteResult

SCRIPT = Path(rodeo.__file__).parent / "data" / "examples" / "virt-rodeo" / "custom" / "scripts" / "55-sles-images.sh"


def _sign(bucket, key, seconds):
    return f"https://{bucket}.s3.example/{key}?X-Amz-Expires={seconds}&X-Amz-Signature=sig"


def _inv(tmp_path, hosts=2):
    data = {"name": "ws", "lab": {"dir": "/root/lab", "profile": "virt-rodeo"},
            "provider": {"type": "aws", "region": "eu-north-1", "subnet_id": "subnet-1",
                         "instance_type": "m8id.8xlarge"},
            "hosts": [{"id": f"lab-{i}", "ssh": f"10.0.0.{i}"} for i in range(1, hosts + 1)]}
    p = tmp_path / "workshop.yaml"
    p.write_text(yaml.safe_dump(data))
    return load_inventory(p)


def test_list_has_both_images_and_flags_sles16_for_harvester():
    text = li.list_text("rodeo-lab-images-x", "images/", 3600, _sign)
    lines = text.strip().splitlines()
    assert lines[0].startswith("SLES15-SP7-Minimal-VM.x86_64-Cloud-GM.qcow2 https://") and not lines[0].endswith("harvester")
    assert lines[1].startswith("SLES-16.0-Minimal-VM.x86_64-Cloud-GM.qcow2 https://") and lines[1].endswith(" harvester")
    assert "images/SLES-16.0" in lines[1]


@pytest.mark.parametrize("kw", [{"bucket": "Bad_Bucket"}, {"prefix": "../x/"}, {"seconds": 10}])
def test_list_rejects_bad_input(kw):
    args = {"bucket": "rodeo-lab-images-x", "prefix": "images/", "seconds": 3600, **kw}
    with pytest.raises(ConfigError):
        li.list_text(args["bucket"], args["prefix"], args["seconds"], _sign)


def test_links_travel_on_stdin_never_argv(tmp_path, monkeypatch):
    calls = []

    def fake(inventory, host, argv, *, timeout=120.0, as_root=True, stdin=None):
        calls.append((argv, stdin))
        return RemoteResult(host.id, 0, ">>> [sles-images] custom_scripts step complete.\n", "")

    monkeypatch.setattr(li, "run_remote", fake)
    rows = li.fleet_lab_images(_inv(tmp_path), bucket="rodeo-lab-images-x", sign=_sign, run=True)
    assert all(r.ok for r in rows) and len(rows) == 2
    writes = [c for c in calls if c[1]]
    assert len(writes) == 2 and all("X-Amz-Signature" in s for _, s in writes)
    assert all("X-Amz-Signature" not in " ".join(a) for a, _ in calls)
    assert ["bash", "/root/lab/custom/scripts/55-sles-images.sh"] in [a for a, _ in calls]


# -- the host script, with fake curl and kubectl ----------------------------------

def _run_script(tmp_path, list_body: str | None):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    # curl writes a qcow2 header (or garbage for ".../bad") to the -o file.
    (bin_dir / "curl").write_text('#!/bin/bash\nout=""; url=""\nwhile [ $# -gt 0 ]; do case "$1" in -o) out="$2"; shift;; https://*) url="$1";; esac; shift; done\n'
                                  'case "$url" in *bad*) printf "nope" > "$out";; *) printf "QFI\\xfbrest" > "$out";; esac\n')
    (bin_dir / "kubectl").write_text('#!/bin/bash\necho "$*" >> "$KLOG"\n'
                                     'case "$*" in *"get virtualmachineimages"*"displayName"*) [ -f "$KSTATE" ] && cat "$KSTATE";;'
                                     ' *"create -f -"*) cat >/dev/null; printf "image-1 SLES-16.0-Minimal-VM.x86_64-Cloud-GM.qcow2\\nSLES-16.0-Minimal-VM.x86_64-Cloud-GM.qcow2 100\\n" > "$KSTATE";;'
                                     ' *"create namespace"*) echo "apiVersion: v1";; *) cat >/dev/null 2>&1;; esac\n')
    (bin_dir / "nft").write_text('#!/bin/bash\n[ "$1" = "-c" ] && shift; [ "$1" = "-f" ] && cp "$2" "$NFT_LAST"; exit 0\n')
    (bin_dir / "systemctl").write_text("#!/bin/bash\nexit 0\n")
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    lst = tmp_path / "lab-images.list"
    if list_body is not None:
        lst.write_text(list_body)
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "RODEO_LAB_IMAGES_LIST": str(lst),
           "RODEO_IMAGE_CACHE_DIR": str(tmp_path / "cache"), "KLOG": str(tmp_path / "klog"),
           "KSTATE": str(tmp_path / "kstate"), "NFT_LAST": str(tmp_path / "nft-last"),
           "RODEO_IMAGE_CACHE_GUARD": str(tmp_path / "guard.nft"), "RODEO_SYSTEMD_DIR": str(tmp_path)}
    return subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)


def test_script_without_a_list_skips_cleanly(tmp_path):
    res = _run_script(tmp_path, None)
    assert res.returncode == 0 and "skipping" in res.stdout


def test_script_caches_registers_and_never_prints_links(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    body = li.list_text("rodeo-lab-images-x", "images/", 3600, _sign)
    res = _run_script(tmp_path, body)
    assert res.returncode == 0, res.stdout + res.stderr
    cache = tmp_path / "cache"
    assert (cache / "SLES15-SP7-Minimal-VM.x86_64-Cloud-GM.qcow2").read_bytes().startswith(b"QFI\xfb")
    assert "is Active in official-images" in res.stdout
    assert "X-Amz-Signature" not in res.stdout + res.stderr
    # Licensed copies are root-only, the links are gone, the cache serves the nodes only.
    assert oct((cache / "SLES15-SP7-Minimal-VM.x86_64-Cloud-GM.qcow2").stat().st_mode & 0o777) == "0o600"
    assert not (tmp_path / "lab-images.list").exists()
    rule = (tmp_path / "nft-last").read_text()
    assert "ip daddr 192.168.122.1 tcp dport 8889 ip saddr != { 192.168.122.11-192.168.122.13 } drop" in rule
    (tmp_path / "lab-images.list").write_text(body)
    # Second run: nothing downloaded again, nothing created again.
    res2 = _run_script_again(tmp_path)
    assert "already cached" in res2.stdout and "already registered" in res2.stdout


def _run_script_again(tmp_path):
    env = {"PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "RODEO_LAB_IMAGES_LIST": str(tmp_path / "lab-images.list"),
           "RODEO_IMAGE_CACHE_DIR": str(tmp_path / "cache"), "KLOG": str(tmp_path / "klog"),
           "KSTATE": str(tmp_path / "kstate"), "NFT_LAST": str(tmp_path / "nft-last"),
           "RODEO_IMAGE_CACHE_GUARD": str(tmp_path / "guard.nft"), "RODEO_SYSTEMD_DIR": str(tmp_path)}
    return subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)


def test_script_rejects_non_qcow2_downloads(tmp_path):
    res = _run_script(tmp_path, "SLES15-SP7-Minimal-VM.x86_64-Cloud-GM.qcow2 https://x.example/bad\n")
    assert res.returncode == 1 and "FAILED to download" in res.stdout
    assert (tmp_path / "lab-images.list").exists(), "keep the list for a retry when something failed"
    assert not (tmp_path / "cache" / "SLES15-SP7-Minimal-VM.x86_64-Cloud-GM.qcow2").exists()


def test_only_virt_rodeo_has_the_script():
    examples = Path(rodeo.__file__).parent / "data" / "examples"
    assert SCRIPT.stat().st_mode & 0o111
    assert not (examples / "virt-workshop" / "custom" / "scripts" / "55-sles-images.sh").exists()


def test_pre_deploy_links_refused_when_the_credentials_end_first(tmp_path):
    from rodeo.config import ConfigError

    with pytest.raises(ConfigError, match="--run"):
        li.fleet_lab_images(_inv(tmp_path), bucket="rodeo-lab-images-x", sign=_sign,
                            seconds_left=lambda: 14 * 60.0)


def test_pre_deploy_links_allowed_with_long_lived_credentials(tmp_path, monkeypatch):
    monkeypatch.setattr(li, "_push", lambda inv, h, text, run: li.LabImagesRow(h.id, True, "ok"))
    rows = li.fleet_lab_images(_inv(tmp_path), bucket="rodeo-lab-images-x", sign=_sign,
                               seconds_left=lambda: None)
    assert all(r.ok for r in rows)


def test_links_are_signed_for_the_buckets_own_region():
    from rodeo.fleet.lab_images import bucket_region

    class S3:
        def __init__(self, loc):
            self.loc = loc

        def get_bucket_location(self, Bucket):
            return {"LocationConstraint": self.loc}

    assert bucket_region("rodeo-lab-images", client=S3("eu-north-1")) == "eu-north-1"
    assert bucket_region("rodeo-lab-images", client=S3(None)) == "us-east-1"


class _S3:
    def __init__(self, have=None):
        self.have, self.calls = dict(have or {}), []

    def create_bucket(self, **kw):
        self.calls.append(("create", kw))

    def put_public_access_block(self, Bucket, PublicAccessBlockConfiguration):
        self.calls.append(("block", PublicAccessBlockConfiguration))

    def put_bucket_tagging(self, Bucket, Tagging):
        self.calls.append(("tag", Tagging))

    def put_bucket_lifecycle_configuration(self, Bucket, LifecycleConfiguration):
        self.calls.append(("lifecycle", LifecycleConfiguration))

    def head_object(self, Bucket, Key):
        if Key not in self.have:
            raise KeyError(Key)
        return {"ContentLength": self.have[Key]}

    def upload_file(self, path, bucket, key):
        self.calls.append(("upload", key))


def _images(tmp_path):
    from rodeo.fleet.lab_images import VIRT_RODEO_IMAGES

    for name, _ in VIRT_RODEO_IMAGES:
        (tmp_path / name).write_bytes(b"x" * 10)
    return [name for name, _ in VIRT_RODEO_IMAGES]


def test_upload_creates_a_private_bucket_and_skips_what_is_there(tmp_path):
    from rodeo.fleet.lab_images import upload_images

    names = _images(tmp_path)
    s3 = _S3({f"images/{names[0]}": 10})
    done = upload_images("my-lab-images", tmp_path, create_in="ap-southeast-2", client=s3)
    assert done == [f"images/{names[1]}"]
    create = next(kw for op, kw in s3.calls if op == "create")
    assert create["CreateBucketConfiguration"] == {"LocationConstraint": "ap-southeast-2"}
    block = next(kw for op, kw in s3.calls if op == "block")
    assert all(block.values())
    tags = {t["Key"]: t["Value"] for t in next(kw for op, kw in s3.calls if op == "tag")["TagSet"]}
    assert tags["ManagedBy"] == "rodeo" and tags["rodeo-owner"]
    rule = next(kw for op, kw in s3.calls if op == "lifecycle")["Rules"][0]
    assert rule["AbortIncompleteMultipartUpload"] == {"DaysAfterInitiation": 1}


def test_upload_refuses_a_folder_without_the_images(tmp_path):
    from rodeo.config import ConfigError
    from rodeo.fleet.lab_images import upload_images

    with pytest.raises(ConfigError, match="not in"):
        upload_images("my-lab-images", tmp_path, client=_S3())


# -- suse-telco: images the deploy needs, staged before it -------------------------

TELCO_IMAGE = "SL-Micro.x86_64-6.2-Base-GM.raw.xz"


def _telco_inv(tmp_path):
    _inv(tmp_path)
    data = yaml.safe_load((tmp_path / "workshop.yaml").read_text())
    data["lab"]["profile"] = "suse-telco"
    (tmp_path / "workshop.yaml").write_text(yaml.safe_dump(data))
    return load_inventory(tmp_path / "workshop.yaml")


def test_telco_stages_now_with_links_on_stdin_and_ignores_the_session_clock(tmp_path, monkeypatch):
    calls = []

    def fake(inventory, host, argv, *, timeout=120.0, as_root=True, stdin=None):
        calls.append((argv, stdin))
        return RemoteResult(host.id, 0, ">>> [lab-images] 1 image(s) ready in /var/lib/rodeo/lab-images\n", "")

    monkeypatch.setattr(li, "run_remote", fake)
    # Short aws login credentials: fine, the hosts download straight away.
    rows = li.fleet_lab_images(_telco_inv(tmp_path), bucket="rodeo-lab-images-x", sign=_sign,
                               seconds_left=lambda: 5 * 60.0)
    assert all(r.ok for r in rows) and len(rows) == 2 and "ready" in rows[0].detail
    assert len(calls) == 2
    for argv, stdin in calls:
        assert argv[:2] == ["bash", "-c"] and "X-Amz-Signature" not in " ".join(argv)
        assert stdin.startswith(f"{TELCO_IMAGE} https://") and f"images/{TELCO_IMAGE}" in stdin
        assert "SLES" not in stdin


def test_only_profiles_whose_deploy_needs_images_stage_early():
    assert li.stages_before_deploy("suse-telco")
    assert not li.stages_before_deploy("virt-rodeo") and not li.stages_before_deploy(None)


def _stage(tmp_path, body):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    # curl writes an xz header, or garbage for ".../bad", and logs each call.
    (bin_dir / "curl").write_text('#!/bin/bash\nout=""; url=""\nwhile [ $# -gt 0 ]; do case "$1" in -o) out="$2"; shift;; https://*) url="$1";; esac; shift; done\n'
                                  'echo x >> "$CURL_LOG"\n'
                                  'case "$url" in *bad*) printf "nope" > "$out";; *) printf "\\xfd7zXZ\\x00rest" > "$out";; esac\n')
    (bin_dir / "curl").chmod(0o755)
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "RODEO_LAB_IMAGES_STAGE": str(tmp_path / "stage"),
           "RODEO_IMAGE_DIR": str(tmp_path / "images"), "CURL_LOG": str(tmp_path / "curl.log")}
    return subprocess.run(["bash", "-c", li.STAGE_SCRIPT], input=body, env=env,
                          capture_output=True, text=True, timeout=60)


def test_stage_script_downloads_root_only_and_never_prints_links(tmp_path):
    body = li.list_text("rodeo-lab-images-x", "images/", 3600, _sign, ((TELCO_IMAGE, False),))
    res = _stage(tmp_path, body)
    assert res.returncode == 0, res.stdout + res.stderr
    staged = tmp_path / "stage" / TELCO_IMAGE
    assert staged.read_bytes().startswith(b"\xfd7zXZ\x00")
    assert oct(staged.stat().st_mode & 0o777) == "0o600"
    assert "X-Amz-Signature" not in res.stdout + res.stderr
    assert "1 image(s) ready" in res.stdout
    # Again (fleet up resumed): nothing downloaded twice.
    res2 = _stage(tmp_path, body)
    assert res2.returncode == 0 and "already here" in res2.stdout
    assert (tmp_path / "curl.log").read_text().count("x") == 1


def test_stage_script_skips_an_image_a_deploy_already_moved_in(tmp_path):
    (tmp_path / "images").mkdir()
    (tmp_path / "images" / TELCO_IMAGE).write_bytes(b"\xfd7zXZ\x00rest")
    res = _stage(tmp_path, f"{TELCO_IMAGE} https://x.example/ok\n")
    assert res.returncode == 0 and "already here" in res.stdout
    assert not (tmp_path / "curl.log").exists()


def test_stage_script_rejects_a_wrong_file_and_bad_lines(tmp_path):
    res = _stage(tmp_path, f"{TELCO_IMAGE} https://x.example/bad\n../evil https://x.example/ok\n")
    assert res.returncode == 1
    assert "FAILED to download" in res.stdout and "malformed" in res.stdout
    assert not any((tmp_path / "stage").iterdir())


def test_upload_a_telco_folder_puts_the_sl_micro_image(tmp_path):
    from rodeo.fleet.lab_images import upload_images

    (tmp_path / "SL-Micro.x86_64-6.2-Base-GM.raw.xz").write_bytes(b"x" * 10)
    s3 = _S3()
    assert upload_images("my-lab-images", tmp_path, client=s3) == ["images/SL-Micro.x86_64-6.2-Base-GM.raw.xz"]
    assert upload_images("my-lab-images", tmp_path, client=_S3(), profile="suse-telco") == [
        "images/SL-Micro.x86_64-6.2-Base-GM.raw.xz"]


def test_a_profile_needs_all_of_its_images(tmp_path):
    from rodeo.config import ConfigError
    from rodeo.fleet.lab_images import profile_images, upload_images

    (tmp_path / "SL-Micro.x86_64-6.2-Base-GM.raw.xz").write_bytes(b"x")
    with pytest.raises(ConfigError, match="SLES-16.0"):
        upload_images("my-lab-images", tmp_path, client=_S3(), profile="virt-rodeo")
    with pytest.raises(ConfigError, match="no lab images for profile"):
        profile_images("suse-edge")
    assert "SL-Micro.x86_64-6.2-Base-GM.raw.xz" in profile_images()
