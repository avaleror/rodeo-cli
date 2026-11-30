"""`rodeo fleet lab-images`: hand each lab short-lived links to private images.

The virt-rodeo profile's ``55-sles-images.sh`` downloads the SLES cloud
images the suse-virt-rodeo track expects (they need a SUSE Customer Center
login, so they live in a private bucket). The operator's laptop, which
already holds the AWS session, signs one download link per image and writes
them to ``/etc/rodeo/lab-images.list`` (root 0600) on every lab host over
SSH stdin. Lab hosts never get AWS credentials or an instance role.

Run it after ``fleet deploy`` with ``--run`` to fetch the images right away,
or before the deploy (the custom scripts phase picks the list up) when the
laptop's credentials live long enough. A signed link dies with the
credentials that signed it: ``aws login`` hands boto3 keys that live about
15 minutes, so links signed before a deploy are dead by the time its custom
scripts run (found live 2026-11-25, S3 ``ExpiredToken``). Without ``--run``
the command now refuses when the credentials end before ``PRE_DEPLOY_MIN``.

Some profiles need an image during the deploy itself (suse-telco: the SL Micro
base image the vms phase builds mgmt from). For those the hosts download it
right away, before ``fleet deploy``, into ``STAGE_DIR`` on the root disk: the
deploy later mounts the NVMe instance store over ``/var/lib/libvirt/images``
and would hide a file copied there first. The deploy moves the staged file
into place. Downloading straight after signing means the link never outlives
the short ``aws login`` credentials.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

from ..config import ConfigError
from .fanout import fanout
from .inventory import FleetHost, FleetInventory
from .ssh_exec import run_remote

LIST_PATH = "/etc/rodeo/lab-images.list"
SCRIPT_REL = "custom/scripts/55-sles-images.sh"

# (file name, also register as a Harvester image in official-images)
VIRT_RODEO_IMAGES: tuple[tuple[str, bool], ...] = (
    ("SLES15-SP7-Minimal-VM.x86_64-Cloud-GM.qcow2", False),
    ("SLES-16.0-Minimal-VM.x86_64-Cloud-GM.qcow2", True),
)

# Profiles whose deploy needs the images: fetched into STAGE_DIR before it.
STAGE_DIR = "/var/lib/rodeo/lab-images"
BEFORE_DEPLOY: dict[str, tuple[str, ...]] = {
    "suse-telco": ("SL-Micro.x86_64-6.2-Base-GM.raw.xz",),
}



def profile_images(profile: str | None = None) -> tuple[str, ...]:
    """Image files a profile's labs need from the bucket; every known one without a profile."""
    known = {"virt-rodeo": tuple(n for n, _ in VIRT_RODEO_IMAGES), **BEFORE_DEPLOY}
    if profile is None:
        return tuple(dict.fromkeys(n for names in known.values() for n in names))
    if profile not in known:
        raise ConfigError(f"no lab images for profile {profile!r}: one of {', '.join(sorted(known))}")
    return known[profile]


_BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
_PREFIX_RE = re.compile(r"^[A-Za-z0-9._/-]*$")

Signer = Callable[[str, str, int], str]  # (bucket, key, seconds) -> https URL
# A deploy reaches its custom scripts about 20-30 minutes after it starts.
PRE_DEPLOY_MIN = 60 * 60


def credential_seconds_left() -> float | None:
    """How long the laptop's current AWS credentials live, None if they do not expire."""
    import datetime

    import boto3

    creds = boto3.Session().get_credentials()
    if creds is None:
        raise ConfigError("no AWS credentials on this machine (run `aws login`)")
    creds.get_frozen_credentials()  # refresh first: an idle session reports an old expiry
    expiry = getattr(creds, "_expiry_time", None)
    if expiry is None:
        return None
    return (expiry - datetime.datetime.now(datetime.timezone.utc)).total_seconds()


@dataclass(frozen=True)
class LabImagesRow:
    id: str
    ok: bool
    detail: str = ""


def s3_signer(region: str) -> Signer:
    import boto3  # the [aws] extra; the laptop already uses it for provisioning

    client = boto3.client("s3", region_name=region)

    def sign(bucket: str, key: str, seconds: int) -> str:
        return client.generate_presigned_url("get_object", Params={"Bucket": bucket, "Key": key},
                                             ExpiresIn=seconds)
    return sign


def bucket_region(bucket: str, *, client: object | None = None) -> str:
    """The bucket's own region. A link must be signed for it: labs in other
    regions (multi-region placement) download from the same bucket."""
    if not _BUCKET_RE.match(bucket):
        raise ConfigError(f"not an S3 bucket name: {bucket!r}")
    if client is None:
        import boto3

        client = boto3.client("s3")
    try:
        loc = client.get_bucket_location(Bucket=bucket).get("LocationConstraint")  # type: ignore[attr-defined]
    except Exception as exc:  # noqa: BLE001
        raise ConfigError(f"cannot read the region of bucket {bucket!r} ({exc.__class__.__name__}): "
                          "is it yours, and does it exist?") from exc
    return str(loc or "us-east-1")  # AWS reports us-east-1 as no constraint


def stages_before_deploy(profile: str | None) -> bool:
    """True when this profile's deploy needs its images, so they come before it."""
    return bool(profile) and profile in BEFORE_DEPLOY


def list_text(bucket: str, prefix: str, seconds: int, sign: Signer,
              images: tuple[tuple[str, bool], ...] = VIRT_RODEO_IMAGES) -> str:
    """The list file: ``<file> <signed url> [harvester]`` per image. A secret."""
    if not _BUCKET_RE.match(bucket):
        raise ConfigError(f"not an S3 bucket name: {bucket!r}")
    if not _PREFIX_RE.match(prefix) or ".." in prefix:
        raise ConfigError(f"bad key prefix: {prefix!r}")
    if not 300 <= seconds <= 7 * 24 * 3600:
        raise ConfigError("--expires must be between 300 seconds and 7 days")
    lines = []
    for name, harvester in images:
        url = sign(bucket, f"{prefix}{name}", seconds)
        if not url.startswith("https://") or any(c.isspace() for c in url):
            raise ConfigError(f"signer returned an unusable URL for {name}")
        lines.append(f"{name} {url}{' harvester' if harvester else ''}")
    return "\n".join(lines) + "\n"


def _push(inventory: FleetInventory, host: FleetHost, text: str, run: bool) -> LabImagesRow:
    write = f"install -d -m 700 /etc/rodeo && umask 077 && cat > {LIST_PATH}"
    res = run_remote(inventory, host, ["bash", "-c", write], stdin=text, timeout=60.0)
    if not res.ok:
        return LabImagesRow(host.id, False, f"could not write the list (exit {res.rc})")
    if not run:
        return LabImagesRow(host.id, True, "list written; the deploy's custom scripts fetch the images")
    script = f"{inventory.lab_dir.rstrip('/')}/{SCRIPT_REL}"
    res = run_remote(inventory, host, ["bash", script], timeout=2400.0)
    tail = (res.stdout or "").strip().splitlines()[-1:] or [f"exit {res.rc}"]
    return LabImagesRow(host.id, res.ok, tail[0][-200:])


# Reads "<file> <url>" lines on stdin, downloads each into STAGE_DIR (root
# only). Never prints a URL: it is a credential until it expires. Skips files
# already staged, or already in the image dir from an earlier deploy.
STAGE_SCRIPT = r"""set -uo pipefail
dir="${RODEO_LAB_IMAGES_STAGE:-%(stage)s}"
installed="${RODEO_IMAGE_DIR:-/var/lib/libvirt/images}"
install -d -m 700 "$dir"
magic(){ head -c 6 "$1" 2>/dev/null | od -An -tx1 | tr -d ' 
'; }
# valid <path> [<image name>]: the type comes from the image name, not ".part".
valid(){ case "${2:-$1}" in
  *.xz) [ "$(magic "$1")" = "fd377a585a00" ] ;;
  *.qcow2) [ "$(magic "$1" | cut -c1-8)" = "514649fb" ] ;;
  *) [ -s "$1" ] ;; esac; }
failed=0; n=0
while read -r file url; do
  [ -z "${file:-}" ] && continue
  if ! [[ "$file" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || [[ "${url:-}" != https://* ]]; then
    echo ">>> [lab-images] skipping a malformed line"; failed=1; continue
  fi
  if valid "$dir/$file" || valid "$installed/$file"; then
    echo ">>> [lab-images] $file already here"; n=$((n+1)); continue
  fi
  if curl -fsSL --retry 3 --max-time 1800 -o "$dir/$file.part" "$url" && valid "$dir/$file.part" "$file"; then
    mv -f "$dir/$file.part" "$dir/$file"; chmod 600 "$dir/$file"; n=$((n+1))
    echo ">>> [lab-images] $file staged ($(du -h "$dir/$file" | cut -f1))"
  else
    rm -f "$dir/$file.part"
    echo ">>> [lab-images] FAILED to download $file (expired link, missing object, or wrong file type)"
    failed=1
  fi
done
[ "$failed" -eq 0 ] && echo ">>> [lab-images] $n image(s) ready in $dir"
exit "$failed"
""" % {"stage": STAGE_DIR}


def _stage(inventory: FleetInventory, host: FleetHost, text: str) -> LabImagesRow:
    res = run_remote(inventory, host, ["bash", "-c", STAGE_SCRIPT], stdin=text, timeout=2400.0)
    tail = (res.stdout or "").strip().splitlines()[-1:] or [f"exit {res.rc}"]
    return LabImagesRow(host.id, res.ok, tail[0][-200:])


def fleet_lab_images(inventory: FleetInventory, *, bucket: str, prefix: str = "images/",
                     seconds: int = 6 * 3600, run: bool = False, concurrency: int = 8,
                     sign: Signer | None = None,
                     seconds_left: Callable[[], float | None] | None = None) -> list[LabImagesRow]:
    if not inventory.hosts:
        raise ConfigError("no hosts in the inventory (run `rodeo fleet provision` first)")
    if stages_before_deploy(inventory.lab_profile):
        # Downloaded now, while the links are fresh; --run changes nothing.
        images = tuple((name, False) for name in BEFORE_DEPLOY[str(inventory.lab_profile)])
        text = list_text(bucket, prefix, seconds, sign or s3_signer(bucket_region(bucket)), images)
        return fanout(inventory.hosts, lambda h: _stage(inventory, h, text), concurrency=concurrency)
    if not run:
        left = (seconds_left or credential_seconds_left)()
        if left is not None and left < PRE_DEPLOY_MIN:
            raise ConfigError(
                f"your AWS credentials end in {max(left, 0) / 60:.0f} min, and the signed links "
                "end with them, before a deploy reaches its custom scripts. Run "
                "`rodeo fleet lab-images --run` after `rodeo fleet deploy` instead.")
    signer = sign or s3_signer(bucket_region(bucket))
    text = list_text(bucket, prefix, seconds, signer)
    return fanout(inventory.hosts, lambda h: _push(inventory, h, text, run), concurrency=concurrency)


def upload_images(bucket: str, folder: Any, *, prefix: str = "images/", create_in: str | None = None,
                  client: object | None = None, profile: str | None = None,
                  echo: Callable[[str], None] = lambda _m: None) -> list[str]:
    """Put the lab images from ``folder`` in your own private bucket, once.

    With ``profile`` every image that profile needs must be in ``folder``
    (virt-rodeo: the SLES cloud images; suse-telco: the SL Micro base image).
    Without it, every known lab image found there is uploaded. With
    ``create_in`` the bucket is created there first, private (every public
    access blocked) and tagged ManagedBy=rodeo. Files already in the bucket
    with the same size are skipped. Returns the keys uploaded."""
    from pathlib import Path

    if not _BUCKET_RE.match(bucket):
        raise ConfigError(f"not an S3 bucket name: {bucket!r}")
    if not _PREFIX_RE.match(prefix) or ".." in prefix:
        raise ConfigError(f"bad key prefix: {prefix!r}")
    folder = Path(folder)
    names = profile_images(profile)
    found = [(name, folder / name) for name in names if (folder / name).is_file()]
    missing = [name for name in names if not (folder / name).is_file()]
    if (profile and missing) or not found:
        raise ConfigError(f"not in {folder}: {', '.join(missing)} (download them from the SUSE Customer Center)")
    if client is None:
        import boto3

        client = boto3.client("s3", region_name=create_in or bucket_region(bucket))
    c: Any = client
    if create_in:
        kw: dict[str, Any] = {"Bucket": bucket}
        if create_in != "us-east-1":
            kw["CreateBucketConfiguration"] = {"LocationConstraint": create_in}
        c.create_bucket(**kw)
        c.put_public_access_block(Bucket=bucket, PublicAccessBlockConfiguration={
            "BlockPublicAcls": True, "IgnorePublicAcls": True,
            "BlockPublicPolicy": True, "RestrictPublicBuckets": True})
        from ..providers.aws import caller_owner

        c.put_bucket_tagging(Bucket=bucket, Tagging={"TagSet": [
            {"Key": "ManagedBy", "Value": "rodeo"}, {"Key": "rodeo-owner", "Value": caller_owner(create_in)}]})
        # An interrupted multipart upload would keep billing its parts.
        c.put_bucket_lifecycle_configuration(Bucket=bucket, LifecycleConfiguration={"Rules": [{
            "ID": "rodeo-abort-incomplete-uploads", "Status": "Enabled", "Filter": {"Prefix": ""},
            "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 1}}]})
        echo(f"  created private bucket {bucket} in {create_in}")
    done = []
    for name, path in found:
        key = f"{prefix}{name}"
        try:
            size = int(c.head_object(Bucket=bucket, Key=key)["ContentLength"])
        except Exception:  # noqa: BLE001 - not there yet
            size = -1
        if size == path.stat().st_size:
            echo(f"  {key}: already there")
            continue
        echo(f"  {key}: uploading {path.stat().st_size / 2**20:.0f} MiB")
        c.upload_file(str(path), bucket, key)
        done.append(key)
    return done
