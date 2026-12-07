"""Whether a deploy installs the lab player, and the command that installs it.

One place for what every deploy path shares: a local ``rodeo up``, the Rodeo Builder, a KVM
host over SSH and a cloud instance all install the player on the host the lab lands on, and
only when that lab carries its own chapters (``story/``).

Plan block::

    player:
      domain: a1b2c3d4.sandbox.example   # the zone a proxy serves this lab under
      label: player                  # this lab's name in it (default: player)

    player: false                    # this lab gets no player

Without a block the player names itself after the host's own address
(``<ip-dashed>.sslip.io``), which is what a bare-metal or cloud lab wants.

A ``domain:`` is for a lab a student reaches only through a proxy that terminates TLS, a
hosted sandbox's service tabs being the case rodeo knows: names are flat there
(``player.<zone>``, ``hv-player.<zone>``), one declared service each, because a tab cannot
answer for a subdomain of another tab. The plan carries no certificate, so a ``domain:``
here is always that proxy (``--behind-proxy``); an owned zone with its own wildcard
certificate is ``rodeo fleet``'s.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..config import ConfigError

# The plan key, and the name a lab takes in a zone when the block does not say.
BLOCK = "player"
DEFAULT_LABEL = "player"

_KEYS = ("domain", "label")
_DOMAIN_RE = re.compile(r"^(?=.{1,180}$)[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
_LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,40}[a-z0-9])?$")


def wanted(cfg: dict[str, Any]) -> bool:
    """True unless the plan says ``player: false``."""
    return cfg.get(BLOCK) is not False


def block(cfg: dict[str, Any]) -> dict[str, str]:
    """The plan's ``player:`` names as ``{"domain", "label"}``, or {} when it names none.

    Raises ConfigError on a block rodeo cannot serve, so a typo costs a plan load and not a
    deploy.
    """
    raw = cfg.get(BLOCK)
    if raw is None or isinstance(raw, bool):
        return {}
    if not isinstance(raw, dict):
        raise ConfigError(f"{BLOCK}: must be a block with domain: (and optionally label:), or false")
    unknown = sorted(set(raw) - set(_KEYS))
    if unknown:
        raise ConfigError(f"{BLOCK}: unknown key(s) {', '.join(unknown)} (takes {', '.join(_KEYS)})")
    domain = str(raw.get("domain") or "").strip().strip(".").lower()
    label = str(raw.get("label") or DEFAULT_LABEL).strip().lower()
    if not domain:
        raise ConfigError(
            f"{BLOCK}.domain: name the zone a proxy serves this lab under (a hosted "
            f"sandbox, say), or drop the block to name the player after the host's own address")
    if not _DOMAIN_RE.match(domain):
        raise ConfigError(f"{BLOCK}.domain: not a DNS zone: {domain!r}")
    if not _LABEL_RE.match(label):
        raise ConfigError(f"{BLOCK}.label: lowercase letters, digits and dashes: {label!r}")
    return {"domain": domain, "label": label}


def command(cfg: dict[str, Any], lab_dir: str, chapters: Path | None, *,
            base: str = "", rodeo: str = "rodeo") -> str:
    """The ``rodeo player setup`` a successful deploy runs, "" when it installs no player.

    *lab_dir* is the lab directory on the host the player will run on; *chapters* is that
    same lab on this machine, whose ``story/`` says whether there is anything to play, or
    None when this machine holds no copy of it and so has nothing to say. *base* is the
    lab's base profile, whose ``player.yaml`` wins over the plan when it has one, and
    *rodeo* the binary to call on the host.
    """
    from .fromstory import has_story
    from .setup import setup_command

    if chapters is None or not wanted(cfg):
        return ""
    names = block(cfg)
    if not has_story(chapters):
        return ""
    return setup_command(lab_dir, base, rodeo,
                         domain=names.get("domain", ""), label=names.get("label", ""))
