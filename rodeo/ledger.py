"""Local cost ledger (issue #175): one JSON line per instance rodeo launches or
terminates, in ~/.rodeo/ledger.jsonl, so cost can be counted after a lab is gone.
Writing never raises: the ledger must not make a deploy or a destroy fail."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .paths import rodeo_dir
from .pricing import billed_hours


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


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _when(value: Any) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def usage(rows: list[dict[str, Any]], *, now: datetime,
          since: datetime | None = None) -> list[dict[str, Any]]:
    """One dict per launched instance with its "hours": launch to its terminate record;
    without one, to expires_at when that is past (the dead-man switch), else to now.
    `since` clips the start and drops instances that ended before it. "billed_hours" is
    what AWS charges for those hours: for SUSE Linux, each hour that starts in the
    window (at least the first hour of a launch inside it)."""
    ended = {r.get("instance"): _when(r.get("at")) for r in rows if r.get("event") == "terminate"}
    platform = {r.get("instance"): r.get("platform") for r in rows
                if r.get("event") == "terminate" and r.get("platform")}
    out: list[dict[str, Any]] = []
    for r in rows:
        start = _when(r.get("at")) if r.get("event") == "launch" else None
        if start is None:
            continue
        end = ended.get(r.get("instance"))
        if end is None:
            exp = _when(r.get("expires_at"))
            end = exp if exp is not None and exp < now else now
        launched = start
        if since is not None:
            if end <= since:
                continue
            start = max(start, since)
        if not r.get("platform"):
            r = {**r, "platform": platform.get(r.get("instance"), "")}
        seconds = (end - start).total_seconds()
        out.append({**r, "hours": max(seconds / 3600, 0.0),
                    "billed_hours": billed_hours(seconds, r["platform"],
                                                 before=(start - launched).total_seconds())})
    return out
