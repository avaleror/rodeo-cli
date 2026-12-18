"""Opt-in SLES registration with suseconnect, then extra patterns/packages with zypper.

A lab config may carry:

    registration:
      regcode: ??scc_regcode          # resolved from secrets before parse()
      # or one per architecture:  regcode: {x86_64: ??scc_x86, aarch64: ??scc_arm}
      server: scc                     # or an https:// RMT/SMLM URL
      email: ops@example.com          # optional
      products: [sle-module-x/16.0/x86_64]
      patterns: [sap_server]
      packages: [tuned]

The regcode only ever travels on stdin (`suseconnect -r -`), never in argv,
logs or error text. Only suseconnect and zypper are used; both ship in SLES.
On a transactional (immutable) host such as SLES 16 immutable, SL Micro or
Leap Micro, `transactional-update register` and `transactional-update pkg
install` take their place (suseconnect refuses to register there).
"""
from __future__ import annotations

import json
import os
import platform
import re
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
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


def normalize_arch(arch: str) -> str:
    """`uname -m` style: arm64 is aarch64, amd64/AMD64 is x86_64, otherwise lower case."""
    arch = arch.strip().lower()
    return {"arm64": "aarch64", "amd64": "x86_64"}.get(arch, arch)


def _check_code(value: object, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where} is required")
    if _unresolved(value):
        raise ConfigError(f"{where} is an unresolved ?? placeholder")
    if any(c.isspace() for c in value):
        raise ConfigError(f"{where} must not contain whitespace")
    return value


def _regcode(value: object, arch: str | None) -> str:
    """The regcode for *arch* (default: this machine). Error text never carries a code."""
    if not isinstance(value, dict):
        return _check_code(value, "registration.regcode")
    codes = {normalize_arch(str(k)): v for k, v in value.items()}
    for key, code in codes.items():  # every entry, so a typo surfaces on any host
        _check_code(code, f"registration.regcode.{key}")
    want = normalize_arch(arch if arch is not None else platform.machine())
    if want not in codes:
        have = ", ".join(sorted(codes)) or "none"
        raise ConfigError(f"registration.regcode has no code for architecture {want} "
                          f"(it has: {have})")
    return codes[want]


def parse(cfg: dict, arch: str | None = None) -> Registration | None:
    """Return the registration block, or None when the lab does not opt in.

    ``regcode`` is a string, or a mapping from architecture to string (SCC gives
    one code per architecture). With a mapping the code for *arch* is chosen, or
    for this machine (``platform.machine()``) when *arch* is None.
    """
    block = cfg.get("registration")
    if block is None:
        return None
    if not isinstance(block, dict):
        raise ConfigError("registration must be a mapping")
    unknown = sorted(set(block) - _KEYS)
    if unknown:
        raise ConfigError(f"registration: unknown key(s) {', '.join(map(str, unknown))}")

    regcode = _regcode(block.get("regcode"), arch)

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


_TU = ["transactional-update", "--non-interactive"]
# Every call after the base registration continues the pending snapshot, so
# products and extras all survive the one reboot (without it only the last does).
_TUC = [*_TU, "--continue"]


def _sbin_which(name: str) -> str | None:
    """shutil.which, plus /usr/sbin and /sbin: a non-root user's PATH on SLES has
    neither, and rodeo decides before it switches to root (16 Dec, Pi 5)."""
    found = shutil.which(name)
    if found:
        return found
    for d in ("/usr/sbin", "/sbin"):
        path = os.path.join(d, name)
        if os.access(path, os.X_OK):
            return path
    return None


def transactional() -> bool:
    """True on a transactional (immutable) host: transactional-update and a read-only /."""
    if _sbin_which("transactional-update") is None:
        return False
    try:
        return bool(os.statvfs("/").f_flag & os.ST_RDONLY)
    except OSError:
        return False


def _is_transactional() -> bool:
    return transactional()  # looked up at call time, so tests can patch transactional


def register_commands(reg: Registration, transactional: bool = False,
                      ) -> list[tuple[list[str], str | None]]:
    """argv + stdin pairs: base registration (regcode on stdin), then each product."""
    tool = [*_TU, "register"] if transactional else ["suseconnect"]
    argv = [*tool, "-r", "-"]
    if reg.server != "scc":
        argv += ["--url", reg.server]
    if reg.email:
        argv += ["-e", reg.email]
    cmds: list[tuple[list[str], str | None]] = [(argv, reg.regcode + "\n")]
    ptool = [*_TUC, "register"] if transactional else tool
    cmds += [([*ptool, "-p", p], None) for p in reg.products]
    return cmds


def install_command(reg: Registration, transactional: bool = False) -> list[str] | None:
    items = [f"pattern:{p}" for p in reg.patterns] + list(reg.packages)
    if not items:
        return None
    if transactional:  # lands in a new snapshot: active after a reboot
        return [*_TUC, "pkg", "install", *items]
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


def deregister_commands(cloud_guest: bool = False, transactional: bool = False) -> list[list[str]]:
    """SUSE cloud images disable `suseconnect -d`; registercloudguest --clean frees SCC there."""
    if cloud_guest:
        return [["registercloudguest", "--clean"]]
    if transactional:
        return [[*_TU, "register", "-d"]]
    return [["suseconnect", "-d"]]


def _step(argv: list[str]) -> str:
    """A step name for error text; never includes stdin, so never the regcode."""
    if argv[0] == "transactional-update":
        return " ".join(argv[:6] if "--continue" in argv else argv[:5])
    return " ".join(argv[:2]) if argv[0] == "suseconnect" else " ".join(argv[:4])


def _why(argv: list[str], rc: int, out: str, secret: str = "") -> str:
    """The step, its exit code and the last line it printed, with secrets masked."""
    from .redact import MASK, mask, registered_secrets

    last = next((ln.strip() for ln in reversed((out or "").splitlines()) if ln.strip()), "")
    if secret:
        last = last.replace(secret, MASK)
    last = mask(last, registered_secrets())[:300]
    why = f": {last}" if last else ""
    return f"{_step(argv)} (exit {rc}){why}"


def _failure(argv: list[str], rc: int, out: str, secret: str) -> ConfigError:
    """ConfigError naming the step and the last line it printed, with secrets masked."""
    return ConfigError(f"registration step failed: {_why(argv, rc, out, secret)}")


def ensure(
    reg: Registration,
    run: Runner | None = None,
    install: bool = True,
    on_registered: Callable[[], None] | None = None,
    transactional: bool | None = None,
) -> str:
    """Register unless already registered, add products, install extras (unless install=False).

    Returns "registered" or "skipped" (base registration already in place).
    ``on_registered`` runs right after base registration succeeds, before any
    product step, so a later failure still leaves a trace of what rodeo did.
    ``transactional`` None detects this host; True/False is used as given (a guest).
    """
    run = run or default_run
    rc, out = run(["suseconnect", "--status"])  # read only: works on transactional hosts too
    already = rc == 0 and is_registered(out)

    tu = _is_transactional() if transactional is None else transactional
    cmds = register_commands(reg, tu)
    base = cmds[0][0]
    if already:
        cmds = cmds[1:]
    extra = install_command(reg, tu) if install else None
    if extra:
        cmds.append((extra, None))

    for argv, stdin in cmds:
        rc, out = run(argv, stdin=stdin)
        if rc != 0:
            raise _failure(argv, rc, out, reg.regcode)
        if on_registered and argv is base:
            on_registered()
    return "skipped" if already else "registered"


# --------------------------------------------------------------------------- #
# Host steps: what `rodeo up` and `rodeo registration` call
# --------------------------------------------------------------------------- #

MARK = ".rodeo-registration.json"


def host_step(cfg: dict, lab_dir: str | Path, run: Runner | None = None) -> str:
    """Register the host for a lab with a registration block, before install-deps.

    Returns "absent" (no block: nothing runs), "registered" or "skipped"
    (already registered by someone else). Extra patterns/packages are left to
    :func:`extras_step`, after the KVM stack. On "registered" the lab gets a
    0600 mark (server, who, when; never the regcode) so destroy and
    `rodeo registration deregister` know rodeo did it.
    """
    reg = parse(cfg)
    if reg is None:
        return "absent"

    def mark() -> None:
        # Written as soon as `suseconnect -r` succeeds: if a product step fails
        # afterwards, deregister/destroy still free the SCC subscription.
        data = {
            "server": reg.server,
            "registered_by": "rodeo",
            "registered_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        _write_mark(Path(lab_dir), json.dumps(data, indent=2) + "\n")

    return ensure(reg, run, install=False, on_registered=mark)


def extras_step(cfg: dict, run: Runner | None = None, transactional: bool | None = None) -> bool:
    """Install the block's patterns and packages (after install-deps). True when they ran.

    On a transactional host they go into a new snapshot, active after a reboot."""
    reg = parse(cfg)
    tu = _is_transactional() if transactional is None else transactional
    argv = install_command(reg, tu) if reg is not None else None
    if argv is None:
        return False
    rc, out = (run or default_run)(argv, stdin=None)
    if rc != 0:
        raise _failure(argv, rc, out, reg.regcode)
    return True


def read_mark(lab_dir: str | Path, name: str = MARK) -> dict | None:
    """The lab's registration mark, or None when rodeo did not register this host."""
    path = Path(lab_dir) / name
    if path.is_symlink() or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def deregister_step(lab_dir: str | Path, run: Runner | None = None, force: bool = False,
                    reason: list[str] | None = None) -> bool:
    """Deregister when rodeo registered the host (or ``force``). Never raises.

    Uses `registercloudguest --clean` when that tool is installed (SUSE cloud
    images, where `suseconnect -d` is disabled), `transactional-update register -d`
    on a transactional host, `suseconnect -d` otherwise.
    True on success (the mark is removed); False when there is nothing to do or
    the command failed (the mark is kept, so a later run can retry). On failure
    the masked step and last output line are appended to ``reason`` when given.
    """
    lab = Path(lab_dir)
    if read_mark(lab) is None and not force:
        return False
    run = run or default_run
    cloud_guest = _sbin_which("registercloudguest") is not None
    for argv in deregister_commands(cloud_guest, transactional()):
        try:
            rc, out = run(argv, stdin=None)
        except (OSError, subprocess.SubprocessError) as exc:
            rc, out = -1, f"{type(exc).__name__}: {exc}"
        if rc != 0:
            if reason is not None:
                try:
                    reason.append(_why(argv, rc, out))
                except Exception:  # noqa: BLE001 - never raise from here
                    reason.append(_step(argv))
            return False
    try:
        _remove_mark(lab)
    except (OSError, ValueError):
        pass  # deregistered; a stale mark only makes a later deregister a no-op retry
    return True


# Set in a cloud lab's provider config when the plan has a `registration:` block
# (see remote_up._provider_cfg). The provider only sees this flag, never the block:
# it picks a BYOS image and skips the PAYG repo wait; release deregisters first.
PROVIDER_FLAG = "_registration"


def remote_deregister(hosts: list, ssh_run: Callable[[object, list[str]], int]) -> list[str]:
    """Run `rodeo registration deregister` on each host before it is terminated.

    Best effort: a non-zero exit or an exception becomes a warning naming the
    host, and the next host is still tried. Never raises.
    """
    warnings: list[str] = []
    for host in hosts:
        name = getattr(host, "id", None) or str(host)
        try:
            rc = ssh_run(host, ["sudo", "rodeo", "registration", "deregister"])
        except Exception as exc:  # noqa: BLE001 - best effort, the host is going away anyway
            warnings.append(f"{name}: could not deregister ({type(exc).__name__}: {exc})")
            continue
        if rc != 0:
            warnings.append(f"{name}: `rodeo registration deregister` exited {rc}; "
                            "check the subscription in SCC")
    return warnings


def status_rows(status_json: str) -> list[tuple[str, str, str]]:
    """(product, version, status) rows from `suseconnect --status`."""
    try:
        products = json.loads(status_json)
    except (ValueError, TypeError):
        return []
    if not isinstance(products, list):
        return []
    return [(str(p.get("identifier", "")), str(p.get("version", "")), str(p.get("status", "")))
            for p in products if isinstance(p, dict)]


def _write_mark(lab: Path, text: str, name: str = MARK) -> None:
    from .config import keep_trust
    from .labfs import write_lab_file

    with keep_trust(lab):
        write_lab_file(lab, name, text, 0o600)


def _remove_mark(lab: Path, name: str = MARK) -> None:
    from .config import keep_trust

    with keep_trust(lab):
        try:
            (lab / name).unlink()
        except FileNotFoundError:
            pass


def _output(proc: subprocess.CompletedProcess) -> tuple[int, str]:
    """stdout alone on success (callers parse it as JSON: a sudo warning on stderr must
    not break that); stdout then stderr on failure, so the error line has the reason."""
    if proc.returncode == 0:
        return 0, proc.stdout
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def default_run(argv: list[str], stdin: str | None = None) -> tuple[int, str]:
    """Run argv locally, with sudo when not root. Output is returned (see _output), never logged."""
    if os.geteuid() != 0:
        argv = ["sudo", "-n", *argv]
    try:
        proc = subprocess.run(argv, input=stdin, capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        return 127, f"{exc.filename}: command not found"
    return _output(proc)


def sudo_run(argv: list[str], stdin: str | None = None) -> tuple[int, str]:
    """default_run for an operator at a terminal: sudo may ask for a password (on the tty)."""
    if os.geteuid() != 0:
        argv = ["sudo", *argv]
    try:
        proc = subprocess.run(argv, input=stdin, capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        return 127, f"{exc.filename}: command not found"
    return _output(proc)


# --------------------------------------------------------------------------- #
# Guests: lab VMs and other machines, over SSH
# --------------------------------------------------------------------------- #

def _command_runner(build: Callable[[str], list[str]]) -> Runner:
    """A Runner that runs `sudo -n ARGV` through the ssh argv *build* makes from the
    remote command line. stdin (the regcode) goes to the ssh process, never argv."""
    def run(argv: list[str], stdin: str | None = None) -> tuple[int, str]:
        remote = shlex.join(["sudo", "-n", *argv])  # ssh joins argv into one command line
        try:
            # Without stdin, ssh would read rodeo's own: a `while read vm` loop would lose its list.
            feed = {"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}
            proc = subprocess.run(build(remote), capture_output=True, text=True, check=False,
                                  **feed)
        except FileNotFoundError as exc:
            return 127, f"{exc.filename}: command not found"
        return _output(proc)
    return run


def ssh_runner(prefix: list[str]) -> Runner:
    """A Runner for a guest: *prefix* is the ssh argv up to and including the destination."""
    prefix = list(prefix)
    return _command_runner(lambda remote: [*prefix, remote])


_TU_PROBE = ("command -v transactional-update >/dev/null && "
             "findmnt -no OPTIONS / | tr , '\\n' | grep -qx ro")


def remote_transactional(run: Runner) -> bool:
    """True when the guest has transactional-update and a read-only /."""
    try:
        rc, _ = run(["sh", "-c", _TU_PROBE], stdin=None)
    except (OSError, subprocess.SubprocessError):
        return False
    return rc == 0


def remote_arch(run: Runner) -> str:
    """The guest's architecture (`uname -m`), normalized."""
    try:
        rc, out = run(["uname", "-m"], stdin=None)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ConfigError(f"cannot read the guest's architecture ({type(exc).__name__})") from None
    words = (out or "").split()
    if rc != 0 or not words:
        raise ConfigError(f"cannot read the guest's architecture (uname -m exit {rc})")
    return normalize_arch(words[-1])


def guest_mark_name(guest: str) -> str:
    """The guest's mark file in the lab; *guest* made safe for a file name."""
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", str(guest)) or "_"
    return f".rodeo-registration-{safe}.json"


def _remote_has(run: Runner, tool: str) -> bool:
    try:
        rc, _ = run(["sh", "-c", f"command -v {tool} >/dev/null"], stdin=None)
    except (OSError, subprocess.SubprocessError):
        return False
    return rc == 0


def guest_step(cfg: dict, lab_dir: str | Path, guest: str, run: Runner) -> str:
    """Register a guest over *run* with the lab's block: its own arch, its own kind.

    Returns "absent", "registered" or "skipped" like :func:`host_step`, and installs
    the extras too. On "registered" the lab gets the guest's 0600 mark.
    """
    if cfg.get("registration") is None:
        return "absent"
    reg = parse(cfg, arch=remote_arch(run))
    name = guest_mark_name(guest)

    def mark() -> None:
        data = {
            "server": reg.server,
            "registered_by": "rodeo",
            "registered_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "guest": str(guest),
        }
        _write_mark(Path(lab_dir), json.dumps(data, indent=2) + "\n", name)

    return ensure(reg, run, install=True, on_registered=mark,
                  transactional=remote_transactional(run))


def guest_deregister(lab_dir: str | Path, guest: str, run: Runner, force: bool = False,
                     reason: list[str] | None = None) -> bool:
    """Deregister a guest rodeo registered (or ``force``). Never raises; see deregister_step."""
    lab = Path(lab_dir)
    name = guest_mark_name(guest)
    if read_mark(lab, name) is None and not force:
        return False
    try:
        cloud_guest = _remote_has(run, "registercloudguest")
        cmds = deregister_commands(cloud_guest, remote_transactional(run))
    except Exception as exc:  # noqa: BLE001 - never raise from here
        if reason is not None:
            reason.append(f"cannot reach the guest ({type(exc).__name__})")
        return False
    for argv in cmds:
        try:
            rc, out = run(argv, stdin=None)
        except (OSError, subprocess.SubprocessError) as exc:
            rc, out = -1, f"{type(exc).__name__}: {exc}"
        except Exception as exc:  # noqa: BLE001
            rc, out = -1, type(exc).__name__
        if rc != 0:
            if reason is not None:
                try:
                    reason.append(_why(argv, rc, out))
                except Exception:  # noqa: BLE001 - never raise from here
                    reason.append(_step(argv))
            return False
    try:
        _remove_mark(lab, name)
    except (OSError, ValueError):
        pass
    return True
