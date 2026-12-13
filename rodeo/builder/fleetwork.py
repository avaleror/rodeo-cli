"""Start a whole fleet of labs from the live Rodeo Builder.

:meth:`Fleeter.start` writes the ``workshop.yaml`` the page's answers describe
(the same mapping ``rodeo fleet up`` writes for itself,
:func:`rodeo.commands.fleet_up_cmd.build_inventory`) into
``~/rodeo-fleets/<name>/`` and runs ``rodeo fleet up -f <that file>`` there in
the background, its output in ``<dir>/.builder-fleet.log``. One fleet runs at a
time, as one deploy does.

A fleet spends money on machines in someone else's data centre, so the request
must carry ``confirm`` equal to the workshop's name: the page asks the operator
to type it. The dead-man switch stays on, with the TTL the page asked for, and
``count`` is capped at :data:`MAX_LABS` so a mistyped number cannot provision a
thousand hosts.

Unlike a deploy this needs no root (``rodeo up`` runs on each lab host, not
here); it needs the ``rodeo`` binary and cloud credentials, which
:func:`capability` reports on.

The labs get their content the way every fleet does: seeded from ``profile`` on each host,
or cloned from ``lab_source`` (the rodeo published to git), which the profile then only sizes
the instances for. Naming the repository on the page approves it, as pressing deploy approves
the files of a single deploy.

:meth:`Fleeter.labs` reads the per-lab states ``rodeo fleet`` keeps beside the
inventory (:mod:`rodeo.fleet.job`), so the page can show one status per lab
rather than one per fleet.
"""
from __future__ import annotations

import os
import re
import signal
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import yaml

from ..config import ConfigError, trust_source
from ..paths import invoking_home
from ..privilege import find_rodeo_bin
from ..profile_install import NAME_RE
from ..shellquote import q
from .deploywork import _read_log
from ..fleet.yamlfile import save_yaml

LOG = ".builder-fleet.log"
INVENTORY = "workshop.yaml"
MAX_LABS = 100
MAX_TTL_HOURS = 168.0
MIN_TTL_HOURS = 1.0
NO_CREDENTIALS = ("a fleet provisions cloud hosts: this machine has no cloud credentials "
                  "(set them up for the user rodeo builder runs as, then try again)")
NO_BOTO3 = "a fleet needs the Python package boto3 (pip install boto3)"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
# A lab the hosts clone: an https git URL, the only form rodeo trust and the hosts accept.
SOURCE_RE = re.compile(r'^https://[^\s"\'<>]{4,300}$')
BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,100}$")


def fleets_root() -> Path:
    return invoking_home() / "rodeo-fleets"


def capability(session: Any = None) -> dict[str, Any]:
    """``{"available", "reason"}``: whether this host can start a fleet, which needs cloud
    credentials. *session* is for tests; real runs ask boto3 for the credentials it would use."""
    if session is None:
        try:
            import boto3
        except ImportError:
            return {"available": False, "reason": NO_BOTO3}
        session = boto3.Session()
    try:
        if session.get_credentials() is None:
            return {"available": False, "reason": NO_CREDENTIALS}
    except Exception:  # noqa: BLE001 - any credential lookup failure means there are none to use
        return {"available": False, "reason": NO_CREDENTIALS}
    return {"available": True, "reason": ""}


def profile_track(profile: str) -> str:
    """The track repository *profile*'s player pins, "" when it has none. A profile with a
    track needs ``track_ref`` in the request, as ``rodeo fleet up`` needs ``--track-ref``."""
    from ..player.profile import ProfileError, has_profile, load

    if not has_profile(profile):
        return ""
    try:
        return str(load(profile).track_repo or "")
    except ProfileError:
        return ""


def _name(value: Any) -> str:
    """The workshop's name: a slug, because it names a directory, the hosts and the portal."""
    name = str(value or "").strip()
    if not NAME_RE.match(name):
        raise ValueError(f"workshop name {name!r}: use lowercase letters, digits and '-' (max 63)")
    return name


def _count(value: Any) -> int:
    try:
        count = int(value)
    except (TypeError, ValueError):
        raise ValueError("how many labs: give a whole number") from None
    if not 1 <= count <= MAX_LABS:
        raise ValueError(f"how many labs: between 1 and {MAX_LABS}")
    return count


def _ttl(value: Any) -> float:
    """The TTL in hours. The dead-man switch is never off from the page: a fleet nobody
    stops is the expensive mistake this guards against."""
    try:
        ttl = float(value)
    except (TypeError, ValueError):
        raise ValueError("how many hours the labs live: give a number") from None
    if not MIN_TTL_HOURS <= ttl <= MAX_TTL_HOURS:
        raise ValueError(f"how many hours the labs live: between {MIN_TTL_HOURS:g} and {MAX_TTL_HOURS:g}")
    return ttl


def _source(req: dict[str, Any]) -> tuple[str, str]:
    """``(git URL, branch)`` the hosts clone the lab from, ("", "") when the labs are seeded
    from the profile instead. ValueError for anything but an https URL and a branch name."""
    url = str(req.get("lab_source") or "").strip()
    branch = str(req.get("lab_branch") or "").strip()
    if not url:
        return "", ""
    if not SOURCE_RE.match(url):
        raise ValueError("the rodeo's repository: give the https URL the hosts clone it from")
    if branch and not BRANCH_RE.match(branch):
        raise ValueError(f"branch {branch!r}: a branch name")
    return url, branch


def _track_ref(req: dict[str, Any], profile: str, source: str = "") -> str:
    """The commit a track is pinned to. A lab the hosts clone carries its own chapters, so it
    pins nothing: :func:`rodeo.fleet.player.from_git` is the same rule on the fleet's side."""
    ref = str(req.get("track_ref") or "").strip().lower()
    if source or not profile_track(profile):
        return ""
    if not SHA_RE.match(ref):
        raise ValueError(f"profile {profile} plays a track: give the commit it is pinned to (40 hex)")
    return ref


class Fleeter:
    """The builder's one fleet: start, status, stop, and one state per lab."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._current: dict[str, Any] | None = None

    def status(self, log_from: int = 0) -> dict[str, Any] | None:
        """``{"name", "dir", "inventory", "started", "status", "rc", "log", "log_from",
        "log_next", "labs"}`` of the last fleet, or None. *status* is running, succeeded,
        failed or stopped; *labs* is :meth:`labs`. The log fields read like a deploy's."""
        with self._lock:
            cur = self._current
            if cur is None:
                return None
            rc = cur["proc"].poll()
            if rc is not None and cur["status"] in ("running", "stopping"):
                cur["status"] = "stopped" if cur["status"] == "stopping" else ("succeeded" if rc == 0 else "failed")
                cur["rc"] = rc
            begin, text, nxt = _read_log(cur["dir"] / LOG, log_from)
            return {"name": cur["name"], "dir": str(cur["dir"]), "inventory": str(cur["dir"] / INVENTORY),
                    "started": cur["started"], "status": cur["status"], "rc": cur["rc"],
                    "log": text, "log_from": begin, "log_next": nxt,
                    "labs": self._labs(cur["dir"] / INVENTORY)}

    def labs(self) -> list[dict[str, Any]]:
        """One entry per lab of the running fleet, [] when no fleet has started."""
        with self._lock:
            cur = self._current
        return self._labs(cur["dir"] / INVENTORY) if cur else []

    @staticmethod
    def _labs(inventory: Path) -> list[dict[str, Any]]:
        """``[{"id", "address", "state", "started", "finished", "error"}]``: the inventory's hosts
        with the state ``rodeo fleet`` last recorded for each, pending until it records one. The
        files are read as they are on disk, so a fleet followed from the page and one followed
        from a terminal show the same thing."""
        from ..fleet.job import job_path_for

        hosts = []
        try:
            data = yaml.safe_load(inventory.read_text()) or {}
            hosts = [h for h in data.get("hosts") or [] if isinstance(h, dict)]
        except (OSError, yaml.YAMLError):
            return []
        states: dict[str, Any] = {}
        try:
            job = yaml.safe_load(job_path_for(inventory).read_text()) or {}
            states = job.get("hosts") or {}
        except (OSError, yaml.YAMLError):
            states = {}
        out = []
        for host in hosts:
            hid = str(host.get("id") or "")
            rec = states.get(hid) or {}
            out.append({"id": hid, "address": str(host.get("public_ip") or host.get("ssh") or ""),
                        "state": str(rec.get("state") or "pending"),
                        "started": rec.get("started_at") or "", "finished": rec.get("finished_at") or "",
                        "error": rec.get("last_error") or rec.get("detail") or ""})
        return out

    def start(self, req: Any, popen: Callable[..., Any] = subprocess.Popen,
              build: Callable[..., dict[str, Any]] | None = None) -> dict[str, Any]:
        """Write ``workshop.yaml`` from *req* and run ``rodeo fleet up`` on it.

        *req* carries ``{"name", "profile", "count", "confirm"}`` and optionally ``region``,
        ``instance_type``, ``instance_tier``, ``ttl_hours``, ``portal``, ``title``,
        ``guide_url``, ``player_domain``, ``player``, ``placement``, ``geo``, ``track_ref``
        and ``resume``. ValueError for a bad request (``confirm`` that is not the workshop's
        name included), PermissionError when this host cannot start a fleet, RuntimeError
        while another fleet runs. *build* is for tests; real runs call
        :func:`rodeo.commands.fleet_up_cmd.build_inventory`, which asks the provider for the
        region's default subnet.
        """
        if not isinstance(req, dict):
            raise ValueError("send a JSON object")
        state = self.status()
        if state and state["status"] in ("running", "stopping"):
            raise RuntimeError(f"a fleet is already running ({state['name']}): wait for it or stop it")
        cap = capability()
        if not cap["available"]:
            raise PermissionError(cap["reason"])
        name = _name(req.get("name"))
        # Typing the workshop's name is the operator's consent to spend: a fleet is not
        # undone by stopping it, the hosts are already paid for.
        if str(req.get("confirm") or "").strip() != name:
            raise ValueError(f"type the workshop's name ({name}) to start its fleet")
        profile = str(req.get("profile") or "").strip()
        if not profile:
            raise ValueError("which profile the labs run")
        count, ttl = _count(req.get("count")), _ttl(req.get("ttl_hours", 6))
        source, branch = _source(req)
        ref = _track_ref(req, profile, source)
        directory = fleets_root() / name
        inventory = directory / INVENTORY
        if inventory.exists() and not req.get("resume"):
            raise ValueError(f"{inventory} already exists: resume that fleet, or use another name")
        directory.mkdir(parents=True, exist_ok=True)
        if not inventory.exists():
            builder = build or self._build_inventory
            try:
                data = builder(profile=profile, count=count, name=name, ttl_hours=ttl,
                               region=str(req.get("region") or "") or None,
                               instance_type=str(req.get("instance_type") or "") or None,
                               instance_tier=str(req.get("instance_tier") or "") or None,
                               portal=bool(req.get("portal", True)),
                               title=str(req.get("title") or "") or None,
                               guide_url=str(req.get("guide_url") or "") or None,
                               player_domain=str(req.get("player_domain") or "") or None,
                               player=bool(req.get("player", True)),
                               placement=str(req.get("placement") or "") or None,
                               geo=str(req.get("geo") or "") or None,
                               lab_source=source or None, lab_branch=branch or None)
            except ConfigError as exc:
                raise ValueError(str(exc)) from exc
            save_yaml(inventory, data)
        if source:
            # Every host clones this repository and runs its scripts as root. Asking for the
            # fleet on the page, with the repository named there, is the operator's approval,
            # recorded by URL and branch the way `rodeo trust` records it.
            trust_source(source, branch or None)
        rodeo = find_rodeo_bin()
        command = f"{q(rodeo)} fleet up -f {q(str(inventory))}"
        if ref:
            command += f" --track-ref {q(ref)}"
        log = (directory / LOG).open("w")
        proc = popen(["/bin/sh", "-c", command], cwd=str(directory),
                     stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, text=True,
                     start_new_session=True)
        log.close()
        with self._lock:
            self._current = {"name": name, "dir": directory, "proc": proc, "status": "running", "rc": None,
                             "started": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        return self.status() or {}

    @staticmethod
    def _build_inventory(**kwargs: Any) -> dict[str, Any]:
        from ..commands.fleet_up_cmd import build_inventory

        return build_inventory(**kwargs)

    def stop(self) -> dict[str, Any] | None:
        """Interrupt the running fleet (SIGINT to its process group, like Ctrl-C). The hosts it
        has already provisioned stay up: they are stopped with ``rodeo fleet deprovision``."""
        with self._lock:
            cur = self._current
            if cur and cur["status"] == "running" and cur["proc"].poll() is None:
                try:
                    os.killpg(cur["proc"].pid, signal.SIGINT)
                except ProcessLookupError:
                    pass
                cur["status"] = "stopping"
        return self.status()
