"""The player's view of a lab, read from the lab itself.

A lab profile that ships a ``player.yaml`` (:mod:`rodeo.player.profile`) says
what the student UI shows, and that authored file always wins: it carries what
no plan knows, such as a UI the lab never exposes on the host and which
passwords a student may read. A lab whose profile has none, a lab-in-a-box lab
or a rodeo built in the Rodeo Builder among them, is read from the lab instead,
so the player comes up for every platform.

:func:`derive` builds a :class:`~rodeo.player.profile.PlayerProfile` from the
lab's own plan and definition:

- title: the chapters' own title (``story/chapters.yaml``), else the plan name
- uis: one per ``exposed_services`` entry of the definition (the compiled
  topology, so a lab-in-a-box lab's own nodes and ports apply): the key and
  label from the entry's name and description, the address from the plan's
  ``network.vip`` or the target node's own address, the tab port from the
  entry's ``host_port``, and the scheme from its ``scheme:`` when it has one,
  else https on 443, 8443 and 30002
- credentials: the plan's ``<name>_admin_password`` credentials, as user admin
- variables: the same, as ``<NAME>_PASSWORD`` for the track to fill in

What it never derives: ``student_libvirt``, ``student_vm_access`` and
``student_rodeo_commands``. Each gives the student account more on the lab host, so
they are authored in a bundled ``player.yaml`` and reviewed there, never read
from a plan that arrives with a rodeo. A derived profile has none of them. Its
terminals and editors are root's, like every lab's that does not say
``root_tabs: false``: a lab that gives no root has a ``player.yaml``. It has
no ``track_repo`` or ``guide_url``: its chapters come from the lab
(:mod:`rodeo.player.fromstory`).

Secrets stay out. The plan is read without resolving ``??`` references, so a
credential is carried as the name of its secrets.yaml key, never as a value.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from .fromstory import CHAPTERS_FILE, STORY_DIR
from .profile import PlayerCredential, PlayerProfile, PlayerUI, ProfileError, key_ok

PLAN_FILE = "rodeo-plan.yaml"
# Ports a product serves its UI on over TLS; anything else is plain http unless the
# exposed service says otherwise.
HTTPS_PORTS = (443, 8443, 30002)
# A plan credential a student may read: the product's own admin password. An OS
# password, a root password or a cluster token never becomes a derived credential.
_ADMIN_SECRET = re.compile(r"^([a-z][a-z0-9_]*)_admin_password$")


def lab_plan(lab: Path) -> dict:
    """*lab*'s plan, with its definition and no secrets resolved.

    ProfileError when there is no plan to read or it does not load: a derived profile is
    the lab's own topology, so there is nothing to fall back on. :func:`rodeo.player.setup.lab_plan`
    is the tolerant reader, for chapter facts a lab may simply not have.
    """
    from ..config import ConfigError, load_config

    plan = Path(lab) / PLAN_FILE
    if not plan.is_file():
        raise ProfileError(f"{lab} has no {PLAN_FILE}: nothing to read the player's lab from. "
                           "Add a player.yaml, or pass --profile")
    try:
        return load_config(str(plan), config_dir=str(lab), secrets="off")
    except (ConfigError, OSError) as exc:
        raise ProfileError(f"{plan}: {exc}") from exc


def ui_key(name: str) -> str:
    """The UI key of an exposed service *name*: ``harvester-ui`` -> ``harvesterui``.

    ProfileError when nothing usable is left, since the key names a host the student's
    browser resolves (``<key>-<lab>.<zone>``).
    """
    key = re.sub(r"[^a-z0-9]", "", str(name).lower())
    if not key_ok(key):
        raise ProfileError(
            f"exposed service {name!r} does not give a UI name ({key!r}): name it with up to "
            "15 letters and digits, or give this lab a profile with a player.yaml")
    return key


def ui_scheme(service: dict[str, Any]) -> str:
    """How the product serves this exposed service: its own ``scheme:``, else by port."""
    scheme = str(service.get("scheme") or "").strip().lower()
    if scheme:
        return scheme
    return "https" if int(service["guest_port"]) in HTTPS_PORTS else "http"


def _title(lab: Path, cfg: dict) -> str:
    """The lab's title: its chapters' own, else the plan name."""
    chapters = lab / STORY_DIR / CHAPTERS_FILE
    if chapters.is_file():
        try:
            data = yaml.safe_load(chapters.read_text()) or {}
        except yaml.YAMLError as exc:
            raise ProfileError(f"{chapters}: {exc}") from exc
        title = str((data.get("title") if isinstance(data, dict) else "") or "").strip()
        if title:
            return title
    return str(cfg.get("name") or lab.name)


def _addresses(cfg: dict) -> dict[str, str]:
    """``{node name: address}`` of the lab's VMs, plus ``vip`` for a cluster VIP."""
    from ..inventory import build_inventory

    out = {}
    try:
        nodes = build_inventory(cfg).get("vm_nodes") or []
    except Exception as exc:
        raise ProfileError(f"the lab's topology does not compile: {exc}") from exc
    for node in nodes:
        if node.get("name") and node.get("ip"):
            out[str(node["name"])] = str(node["ip"])
    vip = str((cfg.get("network") or {}).get("vip") or "")
    if vip:
        out["vip"] = vip
    return out


def _services(cfg: dict) -> list[dict[str, Any]]:
    """The definition's ``exposed_services``, as the lab's own topology compiles them."""
    from ..inventory import build_inventory

    try:
        topology = build_inventory(cfg).get("_raw_topology") or {}
    except Exception as exc:
        raise ProfileError(f"the lab's topology does not compile: {exc}") from exc
    services = topology.get("exposed_services") or []
    if not isinstance(services, list):
        raise ProfileError("the definition's exposed_services must be a list")
    return [s for s in services if isinstance(s, dict)]


def uis(cfg: dict) -> list[PlayerUI]:
    """One UI per exposed service of the lab that a browser can reach.

    A service on udp is not a UI and is left out. ProfileError when an entry names a
    target the lab has no address for: a tab that cannot answer is worse than none.
    """
    addr = _addresses(cfg)
    out = []
    for service in _services(cfg):
        name = str(service.get("name") or "")
        if str(service.get("proto") or "tcp").lower() != "tcp":
            continue
        try:
            host_port, guest_port = int(service["host_port"]), int(service["guest_port"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ProfileError(f"exposed service {name!r} needs a host_port and a guest_port") from exc
        target = str(service.get("target") or "")
        if target not in addr:
            raise ProfileError(
                f"exposed service {name!r} points at {target!r}, which this lab has no address "
                f"for (it has: {', '.join(sorted(addr)) or 'none'})")
        out.append(PlayerUI(key=ui_key(name), label=str(service.get("description") or name),
                            upstream=f"{addr[target]}:{guest_port}", tab_port=host_port,
                            scheme=ui_scheme(service)))
    return out


def credentials(cfg: dict) -> list[PlayerCredential]:
    """The plan's admin passwords, as the credentials the player shows the student."""
    out = []
    plan = cfg.get("credentials") or {}
    if not isinstance(plan, dict):
        return out
    for key in sorted(plan):
        match = _ADMIN_SECRET.match(str(key))
        ref = str(plan[key] or "")
        if not match or not ref.startswith("??"):
            continue
        out.append(PlayerCredential(label=match.group(1).replace("_", " ").capitalize(),
                                    user="admin", secret=ref[2:]))
    return out


def variables(cfg: dict) -> dict[str, str]:
    """``{TRACK_VAR: secrets.yaml key}`` for the lab's admin passwords."""
    out = {}
    for cred in credentials(cfg):
        out[cred.label.replace(" ", "_").upper() + "_PASSWORD"] = cred.secret
    return out


def derive(lab: Path) -> PlayerProfile:
    """The player profile of *lab*, read from the lab's own plan and definition.

    ProfileError when the lab has no readable plan, or when what it says cannot make a
    profile the player can serve.
    """
    lab = Path(lab)
    cfg = lab_plan(lab)
    profile = PlayerProfile(
        name=str(cfg.get("name") or lab.name),
        title=_title(lab, cfg),
        track_repo="",
        uis=tuple(uis(cfg)),
        credentials=tuple(credentials(cfg)),
        variables=variables(cfg),
    )
    profile.validate()
    return profile
