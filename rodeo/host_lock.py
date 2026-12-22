"""One lab per bare-metal host (issue #476).

The host keeps one root-owned record of the lab it runs: lab, owner, co-owners, first
deploy time, and the pid of a running deploy or clean. The first deploy writes it; only a
successful clean of that lab removes it. No flag or environment variable skips it.

Cloud hosts keep no record: each one is made for one lab, and its owner is in its tags.
"""
from __future__ import annotations

import contextlib
import fcntl
import functools
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

import click
import yaml

from .config import ConfigError
from .paths import host_lab_record_path, rodeo_logs_dir, rodeo_user_config_path


class HostBusy(click.ClickException):
    """The host's lab, its owner or its running deploy refuses this command (exit 75)."""

    exit_code = 75  # as for a deploy already running on a remote host (deployment/hostjob.py)


def record_path() -> Path:
    return host_lab_record_path()


# --- who is asking ------------------------------------------------------------------------

def owner_identity() -> str:
    """``RODEO_OWNER``, else ``owner:`` in the invoking user's ~/.rodeo/config.yaml."""
    from .providers.base import OWNER_ENV, check_owner

    env = os.environ.get(OWNER_ENV, "").strip()
    if env:
        return check_owner(env)
    path = rodeo_user_config_path()
    try:
        data = yaml.safe_load(path.read_text())
    except FileNotFoundError:
        data = None
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read the owner from {path} ({type(exc).__name__})") from exc
    owner = data.get("owner") if isinstance(data, dict) else None
    if isinstance(owner, str) and owner.strip():
        return check_owner(owner)
    raise ConfigError(
        "a lab on a bare-metal host needs an owner: add a line such as "
        f"`owner: you@example.com` to {path}, or set {OWNER_ENV}"
    )


def owner_args() -> list[str]:
    """Hidden ``--owner`` that carries ``RODEO_OWNER`` over the sudo re-exec (sudo drops it)."""
    from .providers.base import OWNER_ENV

    env = os.environ.get(OWNER_ENV, "").strip()
    return [f"--owner={env}"] if env else []


def _take_owner(_ctx: click.Context, _param: click.Parameter, value: str | None) -> None:
    from .providers.base import OWNER_ENV

    if value:
        os.environ[OWNER_ENV] = value


owner_option = click.option(
    "--owner", hidden=True, default=None, expose_value=False, callback=_take_owner,
    help="Internal: RODEO_OWNER, carried over the sudo re-exec.",
)


def plan_co_owners(cfg: dict) -> list[str]:
    """``lab.co_owners`` of the plan."""
    lab = cfg.get("lab")
    value = lab.get("co_owners") if isinstance(lab, dict) else None
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise ConfigError("lab.co_owners must be a list of owner names")
    return [v.strip() for v in value]


# --- the record ---------------------------------------------------------------------------

def read_record() -> dict[str, Any] | None:
    """The host's record, or None when the host is free. Unreadable is an error, never free."""
    path = record_path()
    try:
        data = yaml.safe_load(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read the host record {path} ({type(exc).__name__})") from exc
    if not isinstance(data, dict) or not data.get("lab") or not data.get("owner"):
        raise ConfigError(f"the host record {path} is damaged: it names no lab or no owner")
    return data


def running_pid(record: dict[str, Any]) -> int | None:
    """The recorded deploy's (or clean's) pid while it is alive and still a rodeo process."""
    pid = record.get("pid")
    if not isinstance(pid, int) or pid <= 0:
        return None
    try:
        cmdline = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return None
    return pid if b"rodeo" in cmdline else None


def describe(record: dict[str, Any]) -> str:
    text = f"lab '{record['lab']}' (owner {record['owner']}, deployed {record.get('deployed_at')})"
    pid = running_pid(record)
    return f"{text}, {_job(record)} running (pid {pid})" if pid else text


def _job(record: dict[str, Any]) -> str:
    return "clean" if record.get("job") == "clean" else "deploy"


@contextlib.contextmanager
def _exclusive() -> Iterator[None]:
    """Serialise read-check-write. Locks the folder itself, so no lock file is left behind."""
    folder = record_path().parent
    if not folder.is_dir():
        folder.mkdir(parents=True, exist_ok=True)
        folder.chmod(0o755)  # `rodeo status` reads the record as a plain user
    fd = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _save(record: dict[str, Any]) -> None:
    from .fleet.yamlfile import save_yaml

    save_yaml(record_path(), record, mode=0o644)


def _refuse_stranger(record: dict[str, Any], owner: str) -> None:
    if owner != record["owner"] and owner not in (record.get("co_owners") or []):
        raise HostBusy(
            f"this host runs {describe(record)}. You are {owner}: only its owner or a "
            "co-owner (lab.co_owners in the plan) may redeploy or clean it."
        )


def _refuse_running(record: dict[str, Any]) -> None:
    pid = running_pid(record)
    if pid:
        job = _job(record)
        follow = f" Follow it with: sudo tail -f {record.get('log')}" if job == "deploy" else ""
        raise HostBusy(
            f"a {job} of lab '{record['lab']}' (owner {record['owner']}) is running on this "
            f"host (pid {pid}).{follow}"
        )


def check(lab: str, owner: str) -> dict[str, Any] | None:
    """Raise HostBusy when *owner* may not deploy *lab* here now; else the current record."""
    record = read_record()
    if record is None:
        return None
    if record["lab"] != lab:
        raise HostBusy(
            f"this host already runs {describe(record)}, and a host runs one lab at a time. "
            "To free it, its owner or a co-owner runs `rodeo clean` in that lab's directory."
        )
    _refuse_stranger(record, owner)
    _refuse_running(record)
    return record


@contextlib.contextmanager
def acquire(lab: str, owner: str, co_owners: Iterable[str] = ()) -> Iterator[None]:
    """Hold the host for a deploy of *lab*. The pid goes on exit; the record stays."""
    pid = os.getpid()
    try:
        with _exclusive():
            record = check(lab, owner) or {
                "lab": lab,
                "owner": owner,
                "co_owners": [],
                "deployed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            if owner == record["owner"]:  # a co-owner's plan never changes who co-owns the lab
                record["co_owners"] = list(co_owners)
            _save({**record, "pid": pid, "job": "deploy", "log": str(rodeo_logs_dir() / f"{lab}.log")})
    except OSError as exc:
        raise ConfigError(f"cannot write the host record {record_path()}: {exc}") from exc
    try:
        yield
    finally:
        _clear_pid(pid)


def _clear_pid(pid: int) -> None:
    # Best effort: once this process ends, its pid no longer counts as running.
    with contextlib.suppress(OSError, ConfigError), _exclusive():
        record = read_record()
        if record and record.get("pid") == pid:
            _save({**record, "pid": None})


def release(lab: str | None, owner: str) -> bool:
    """Free the host after *lab* was removed (None: whatever lab it has). True when freed."""
    if read_record() is None:
        return False
    with _exclusive():
        record = read_record()
        if record is None or lab not in (None, record["lab"]):
            return False
        _refuse_stranger(record, owner)
        if record.get("pid") != os.getpid():  # clean holds the host itself while it works
            _refuse_running(record)
        record_path().unlink()
        return True


# --- what the commands call ---------------------------------------------------------------

def vms_not_local(cfg: dict | None) -> bool:
    """A lab-in-a-box lab on a remote host or in the cloud keeps no VMs in local
    libvirt: its own destroy removes them, so there is nothing local to judge."""
    if not cfg or cfg.get("type") != "lab-in-a-box":
        return False
    from . import labinabox_host as host

    return bool(host.target(cfg)["host"] or host.cloud(cfg))


@functools.lru_cache(maxsize=1)
def on_cloud_machine() -> bool:
    from .providers.remote_up import on_ec2, on_gce

    return on_ec2() or on_gce()


def applies(cfg: dict) -> bool:
    """Whether a deploy of *cfg* here takes the host. Judged by the machine, not by the
    plan's deployment_target: fleet hosts in the cloud deploy as baremetal, and a plan
    edit must not skip the lock."""
    return not vms_not_local(cfg) and not on_cloud_machine()


def _lab_name(cfg: dict) -> str:
    return str(cfg.get("name") or "default")


def check_deploy(cfg: dict) -> None:
    """Refuse early, before a deploy touches the host. Writes nothing."""
    if applies(cfg):
        plan_co_owners(cfg)
        check(_lab_name(cfg), owner_identity())


def hold_for_deploy(cfg: dict) -> contextlib.AbstractContextManager[None]:
    """:func:`acquire` for the lab in *cfg*; a no-op where the host lock does not apply."""
    if not applies(cfg):
        return contextlib.nullcontext()
    return acquire(_lab_name(cfg), owner_identity(), plan_co_owners(cfg))


def check_teardown() -> None:
    """Refuse a clean by a stranger or during a deploy. A host with no record needs no owner."""
    record = read_record()
    if record is not None:
        _refuse_stranger(record, owner_identity())
        _refuse_running(record)


@contextlib.contextmanager
def hold_for_teardown() -> Iterator[None]:
    """Hold the host while clean removes things, so no deploy starts under it. Checks again
    first: a deploy may have taken the host while clean waited for an answer."""
    if read_record() is None:
        yield
        return
    pid = os.getpid()
    try:
        with _exclusive():
            check_teardown()
            record = read_record()
            if record is not None:
                _save({**record, "pid": pid, "job": "clean"})
    except OSError as exc:
        raise ConfigError(f"cannot write the host record {record_path()}: {exc}") from exc
    try:
        yield
    finally:
        _clear_pid(pid)
