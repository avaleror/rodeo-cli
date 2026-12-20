"""Write a YAML file whole or not at all (#389)."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import yaml


def save_yaml(path: Path, data: Any, mode: int | None = None) -> None:
    """Dump *data* to a temp file beside *path*, then move it into place.

    A crash or a full disk mid-write leaves the old file as it was. The old
    file's mode is kept; a new file follows the umask, as write_text did.
    With *mode*, the file gets that mode instead (set on the temp file, which
    is created 0600, before it takes the final name).
    """
    path = Path(path)
    text = yaml.safe_dump(data, default_flow_style=False, sort_keys=False)
    if mode is None:
        try:
            mode = path.stat().st_mode & 0o7777
        except FileNotFoundError:
            umask = os.umask(0)
            os.umask(umask)
            mode = 0o666 & ~umask
    tmp = tempfile.NamedTemporaryFile(
        "w", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False)
    try:
        with tmp:
            tmp.write(text)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.chmod(tmp.name, mode)
        os.replace(tmp.name, path)
    except BaseException:
        Path(tmp.name).unlink(missing_ok=True)
        raise
