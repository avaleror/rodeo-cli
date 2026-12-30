"""What rodeo and the player have to agree on about a track.

The player reads and plays tracks; rodeo only writes one from a lab's own chapters
(:mod:`rodeo.player.fromstory`), counts what it installed and passes the check timeout on.
"""
from __future__ import annotations

import re

SCRIPT_KINDS = ("setup", "check", "solve", "cleanup")
DEFAULT_HOST = "kvm-host"   # what tracks call the lab host: check-kvm-host
# A chapter's directory; the player ignores every other one.
CHAPTER_DIR = re.compile(r"^\d+-[a-z0-9][a-z0-9-]*$")

CHECK_TIMEOUT = 120         # seconds per check, unless setup is told otherwise
CHECK_TIMEOUT_RANGE = (10, 3600)


def check_timeout_ok(value: object) -> int:
    """The check timeout as an int in CHECK_TIMEOUT_RANGE, or ValueError."""
    low, high = CHECK_TIMEOUT_RANGE
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"check_timeout must be whole seconds from {low} to {high}, got {value!r}")
    return value
