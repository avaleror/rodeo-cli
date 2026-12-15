"""Opt-in SLES registration with suseconnect, then extra patterns/packages with zypper.

A lab config may carry:

    registration:
      regcode: ??scc_regcode          # resolved from secrets before parse()
      server: scc                     # or an https:// RMT/SMLM URL
      email: ops@example.com          # optional
      products: [sle-module-x/16.0/x86_64]
      patterns: [sap_server]
      packages: [tuned]

The regcode only ever travels on stdin (`suseconnect -r -`), never in argv,
logs or error text. Only suseconnect and zypper are used; both ship in SLES.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from typing import Callable

from rodeo.config import ConfigError

Runner = Callable[..., tuple[int, str]]

_KEYS = {"regcode", "server", "email", "products", "packages", "patterns"}
_PRODUCT_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*/[A-Za-z0-9][A-Za-z0-9._+-]*/[A-Za-z0-9_]+$")
_NAME_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
_URL_RX = re.compile(r"^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?$")
_EMAIL_RX = re.compile(r"^[^\s@]+@[^\s@]+$")


@dataclass
class Registration:
    regcode: str
    server: str = "scc"
    email: str = ""
    products: list[str] = field(default_factory=list)
    packages: list[str] = field(default_factory=list)
    patterns: list[str] = field(default_factory=list)

    def __repr__(self) -> str:  # keep the regcode out of any accidental log line
        return (f"Registration(server={self.server!r}, email={self.email!r}, "
                f"products={self.products!r}, packages={self.packages!r}, "
                f"patterns={self.patterns!r})")


def _unresolved(value: object) -> bool:
    return isinstance(value, str) and value.startswith("??")


def _names(block: dict, key: str, rx: re.Pattern) -> list[str]:
    value = block.get(key, [])
    if value is None:
        return []
    if not isinstance(value, list):
        raise ConfigError(f"registration.{key} must be a list")
    for item in value:
        if not isinstance(item, str) or _unresolved(item) or not rx.match(item):
            raise ConfigError(f"registration.{key}: invalid entry {item!r}")
    return list(value)


def parse(cfg: dict) -> Registration | None:
    """Return the registration block, or None when the lab does not opt in."""
    block = cfg.get("registration")
    if block is None:
        return None
    if not isinstance(block, dict):
        raise ConfigError("registration must be a mapping")
    unknown = sorted(set(block) - _KEYS)
    if unknown:
        raise ConfigError(f"registration: unknown key(s) {', '.join(map(str, unknown))}")

    regcode = block.get("regcode")
    if not isinstance(regcode, str) or not regcode.strip():
        raise ConfigError("registration.regcode is required")
    if _unresolved(regcode):
        raise ConfigError("registration.regcode is an unresolved ?? placeholder")
    if any(c.isspace() for c in regcode):
        raise ConfigError("registration.regcode must not contain whitespace")

    server = block.get("server", "scc")
    if server is None:
        server = "scc"
    if not isinstance(server, str) or _unresolved(server):
        raise ConfigError("registration.server must be 'scc' or an https:// URL")
    if server != "scc" and not _URL_RX.match(server):
        raise ConfigError("registration.server must be 'scc' or an https:// URL")

    email = block.get("email", "") or ""
    if not isinstance(email, str) or _unresolved(email) or (email and not _EMAIL_RX.match(email)):
        raise ConfigError("registration.email must be an email address")

    return Registration(
        regcode=regcode,
        server=server,
        email=email,
        products=_names(block, "products", _PRODUCT_RX),
        packages=_names(block, "packages", _NAME_RX),
        patterns=_names(block, "patterns", _NAME_RX),
    )


def register_commands(reg: Registration) -> list[tuple[list[str], str | None]]:
    """argv + stdin pairs: base registration (regcode on stdin), then each product."""
    argv = ["suseconnect", "-r", "-"]
    if reg.server != "scc":
        argv += ["--url", reg.server]
    if reg.email:
        argv += ["-e", reg.email]
    cmds: list[tuple[list[str], str | None]] = [(argv, reg.regcode + "\n")]
    cmds += [(["suseconnect", "-p", p], None) for p in reg.products]
    return cmds


def install_command(reg: Registration) -> list[str] | None:
    items = [f"pattern:{p}" for p in reg.patterns] + list(reg.packages)
    if not items:
        return None
    return ["zypper", "-n", "--gpg-auto-import-keys", "install", *items]


def is_registered(status_json: str) -> bool:
    """True when `suseconnect --status` reports any product as Registered."""
    try:
        products = json.loads(status_json)
    except (ValueError, TypeError):
        return False
    if not isinstance(products, list):
        return False
    return any(isinstance(p, dict) and p.get("status") == "Registered" for p in products)


def deregister_commands() -> list[list[str]]:
    return [["suseconnect", "-d"]]


def _step(argv: list[str]) -> str:
    """A step name for error text; never includes stdin, so never the regcode."""
    return " ".join(argv[:2]) if argv[0] == "suseconnect" else " ".join(argv[:4])


def ensure(reg: Registration, run: Runner | None = None) -> str:
    """Register unless already registered, add products, install extras.

    Returns "registered" or "skipped" (base registration already in place).
    """
    run = run or default_run
    rc, out = run(["suseconnect", "--status"])
    already = rc == 0 and is_registered(out)

    cmds = register_commands(reg)
    if already:
        cmds = cmds[1:]
    install = install_command(reg)
    if install:
        cmds.append((install, None))

    for argv, stdin in cmds:
        rc, _ = run(argv, stdin=stdin)
        if rc != 0:
            raise ConfigError(f"registration step failed: {_step(argv)} (exit {rc})")
    return "skipped" if already else "registered"


def default_run(argv: list[str], stdin: str | None = None) -> tuple[int, str]:
    """Run argv locally, with sudo when not root. Output is returned, never logged."""
    if os.geteuid() != 0:
        argv = ["sudo", "-n", *argv]
    proc = subprocess.run(argv, input=stdin, capture_output=True, text=True, check=False)
    return proc.returncode, proc.stdout
