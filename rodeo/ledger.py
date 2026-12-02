"""Local cost ledger (issue #175): one JSON line per instance rodeo launches or
terminates, in ~/.rodeo/ledger.jsonl, so cost can be counted after a lab is gone.
Writing never raises: the ledger must not make a deploy or a destroy fail."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .paths import rodeo_dir


def path() -> Path:
    return rodeo_dir() / "ledger.jsonl"


def record(entry: dict[str, Any]) -> None:
    row = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **entry}
    try:
        p = path()
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except (OSError, TypeError, ValueError):
        pass


def read() -> list[dict[str, Any]]:
    try:
        lines = path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    rows: list[dict[str, Any]] = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows
