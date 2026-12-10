"""Images and seed ISOs on the host (docs/13: images by URL and sha256, opaque user_data).

Images live once per host under IMAGES, named by their sha256, and are only ever
read: VM disks are qcow2 volumes in the lever pool that use them as backing store.
A VM's `user_data` is an opaque seed file the caller builds (Q9): lever copies it
under SEEDS and attaches it as a CD-ROM, and never reads what is inside.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import struct
import tempfile
import urllib.request
from pathlib import Path
from typing import Callable

from .errors import LeverError

QCOW2_MAGIC = b"QFI\xfb"


def image_format(path: Path) -> str:
    with open(path, "rb") as f:
        return "qcow2" if f.read(4) == QCOW2_MAGIC else "raw"


def virtual_size(path: Path) -> int:
    """Bytes the image presents to a VM: the qcow2 header size, else the file size."""
    with open(path, "rb") as f:
        head = f.read(32)
    if head[:4] == QCOW2_MAGIC and len(head) >= 32:
        return struct.unpack(">Q", head[24:32])[0]
    return path.stat().st_size


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _download(url: str, dest: Path) -> None:
    if not url.startswith(("https://", "http://", "file://")):
        raise LeverError(f"image url {url!r}: only http(s) and file URLs")
    with urllib.request.urlopen(url, timeout=60) as r, open(dest, "wb") as f:  # noqa: S310
        shutil.copyfileobj(r, f, 1 << 20)


def ensure_image(images_dir: Path, url: str, sha256: str, suffix: str,
                 fetch: Callable[[str, Path], None] = _download) -> Path:
    """The verified local copy of an image, fetched once. A bad checksum is never kept."""
    images_dir.mkdir(parents=True, exist_ok=True)
    final = images_dir / f"{sha256}{suffix}"
    if final.exists():
        return final
    fd, tmp = tempfile.mkstemp(dir=images_dir, prefix=".fetch-")
    os.close(fd)
    tmp_path = Path(tmp)
    try:
        fetch(url, tmp_path)
        got = sha256_file(tmp_path)
        if got != sha256:
            raise LeverError(f"image {url}: sha256 {got}, stack says {sha256}")
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, final)
    finally:
        tmp_path.unlink(missing_ok=True)
    return final


def place_seed(src: Path, dest: Path) -> bool:
    """Copy the stack's seed (opaque: lever attaches it, never reads its content) to
    *dest*. Returns True when *dest* changed."""
    if not src.is_file():
        raise LeverError(f"user_data {src}: no such file")
    if dest.exists() and sha256_file(dest) == sha256_file(src):
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    shutil.copyfile(src, tmp)
    os.chmod(tmp, 0o644)
    os.replace(tmp, dest)
    return True
