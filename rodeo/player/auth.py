"""The lab's access secret: what the lab link holds and the player signs its cookies with.

rodeo makes it once per lab, root-only, and keeps it on re-runs, so a link that was
handed out goes on working. The player reads it (``auth_file`` in its config).
"""
from __future__ import annotations

import json
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Auth:
    secret: bytes = field(repr=False)
    token: str = field(repr=False)


def load(path: Path | str) -> Auth:
    data = json.loads(Path(path).read_text())
    return Auth(secret=bytes.fromhex(data["secret"]), token=str(data["token"]))


def ensure(path: Path | str) -> Auth:
    """Create the lab's secret and token once (root-only); keep them on re-runs."""
    path = Path(path)
    if not path.exists():
        data = {"secret": secrets.token_hex(32), "token": secrets.token_urlsafe(24)}
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh)
    os.chmod(path, 0o600)
    return load(path)


def rotate(path: Path | str) -> Auth:
    """New token and secret: every link and cookie handed out so far stops working."""
    Path(path).unlink(missing_ok=True)
    return ensure(path)
