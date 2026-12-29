"""One rodeo per bare-metal host (issue #476).

The host keeps one root-owned record of the rodeo it runs: name, type, owner, co-owners,
and one entry per copy with its lab directory, first deploy time, and the pid of its running
deploy or clean. Numbered copies (``instance: N``, rodeo/instances.py) of one lab-in-a-box
lab are one rodeo and share the host; any other lab is a rodeo with a single copy. The first
deploy writes the record; a successful clean of the last copy removes it. No flag or
environment variable skips it.

Cloud hosts keep no record: each one is made for one lab, and its owner is in its tags.
"""
from __future__ import annotations

import contextlib
import fcntl
import functools
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, NamedTuple

import click
import yaml

from .config import ConfigError, lab_dir_of
from .paths import host_lab_record_path, rodeo_logs_dir, rodeo_user_config_path


class HostBusy(click.ClickException):
    """The host's rodeo, its owner or its running deploy refuses this command (exit 75)."""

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


# --- which rodeo a lab is -----------------------------------------------------------------

LAB_IN_A_BOX = "lab-in-a-box"


class Lab(NamedTuple):
    """One lab as the record sees it: *copy* is the lab's own name, *rodeo* what owns the host."""

    rodeo: str
    copy: str
    kind: str = ""
    dir: str | None = None


def lab_of(cfg: dict) -> Lab:
    """The lab in *cfg*. Only ``type: lab-in-a-box`` has copies, and a copy carries its number
    in its name (X-2 with ``instance: 2``), so ``instance:`` alone never joins another rodeo."""
    from .instances import instance_number

    name = str(cfg.get("name") or "default")
    kind = str(cfg.get("type") or "suse-virt")
    rodeo = name
    if kind == LAB_IN_A_BOX:
        try:
            number = instance_number(cfg)
        except ConfigError:
            number = 0  # not a copy; validate_config reports the bad value
        if number:
            rodeo = name.removesuffix(f"-{number}") or name
    return Lab(rodeo, name, kind, lab_dir_of(cfg))


def _lab(lab: str | Lab) -> Lab:
    return lab if isinstance(lab, Lab) else Lab(lab, lab)


def same_rodeo(record: dict[str, Any], lab: Lab) -> bool:
    """Whether *lab* is (a copy of) the rodeo on this host. A lab-in-a-box lab is never the
    same as a lab of another type with its name: their VMs are removed in different ways."""
    return record["lab"] == lab.rodeo and (
        (record.get("type") == LAB_IN_A_BOX) == (lab.kind == LAB_IN_A_BOX))


# --- the record ---------------------------------------------------------------------------

def parse_record(text: str, where: str) -> dict[str, Any]:
    """The record in *text*. Anything else is an error, never a free host."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"cannot read the host record {where} ({type(exc).__name__})") from exc
    copies = data.get("copies") if isinstance(data, dict) else None
    if (not isinstance(data, dict) or not data.get("lab") or not data.get("owner")
            or not isinstance(copies, dict) or not all(isinstance(c, dict) for c in copies.values())):
        raise ConfigError(f"the host record {where} is damaged: it names no lab, owner or copies")
    return data


def read_record() -> dict[str, Any] | None:
    """The host's record, or None when the host is free. Unreadable is an error, never free."""
    path = record_path()
    try:
        text = path.read_text()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read the host record {path} ({type(exc).__name__})") from exc
    return parse_record(text, str(path))


def pid_alive(pid: int) -> bool:
    """*pid* is alive on this machine and still a rodeo process."""
    if pid == os.getpid():
        return True  # this process is rodeo, whatever its command line says
    try:
        return b"rodeo" in Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return False


def running_pid(entry: dict[str, Any], alive: Callable[[int], bool] = pid_alive) -> int | None:
    """The pid of the deploy or clean recorded in *entry* (a copy, or the record itself for
    a clean of the whole host) while it runs. *alive* judges it for a record of another host."""
    pid = entry.get("pid")
    return pid if isinstance(pid, int) and pid > 0 and alive(pid) else None


def _job(entry: dict[str, Any]) -> str:
    return "clean" if entry.get("job") == "clean" else "deploy"


def _state(entry: dict[str, Any], alive: Callable[[int], bool]) -> str:
    when = entry.get("deployed_at")
    text = f"deployed {when}" if when else "not deployed"
    pid = running_pid(entry, alive)
    return f"{text}, {_job(entry)} running (pid {pid})" if pid else text


def describe(record: dict[str, Any], alive: Callable[[int], bool] = pid_alive) -> str:
    """One line: the rodeo, its owner and every copy."""
    kind = f", type {record['type']}" if record.get("type") else ""
    text = f"lab '{record['lab']}' (owner {record['owner']}{kind}): "
    text += "; ".join(f"{name} {_state(entry, alive)}" for name, entry in record["copies"].items())
    pid = running_pid(record, alive)
    return f"{text}; clean of the host running (pid {pid})" if pid else text


@contextlib.contextmanager
def _exclusive() -> Iterator[None]:
    """Serialise read-check-write, on a file only root can open: any user can open the
    folder or the record, and a flock on those would let them stall every deploy."""
    folder = record_path().parent
    if not folder.is_dir():
        folder.mkdir(parents=True, exist_ok=True)
        folder.chmod(0o755)  # `rodeo status` reads the record as a plain user
    fd = os.open(folder / "host-lab.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _save(record: dict[str, Any]) -> None:
    from .fleet.yamlfile import save_yaml

    save_yaml(record_path(), record, mode=0o644)


def _refuse_stranger(record: dict[str, Any], owner: str,
                     alive: Callable[[int], bool] = pid_alive) -> None:
    if owner != record["owner"] and owner not in (record.get("co_owners") or []):
        raise HostBusy(
            f"this host runs {describe(record, alive)}. You are {owner}: only its owner or a "
            "co-owner (lab.co_owners in the plan) may deploy or clean it."
        )


def _refuse_running(record: dict[str, Any], copy: str | None,
                    alive: Callable[[int], bool] = pid_alive, *, but: int | None = None) -> None:
    """Refuse while *copy* (None: any copy) deploys or cleans, or the whole host is cleaned.
    *but* is a pid that does not count: the caller's own."""
    copies = record["copies"]
    names = list(copies) if copy is None else [copy] if copy in copies else []
    for name, entry in [(record["lab"], record), *((n, copies[n]) for n in names)]:
        pid = running_pid(entry, alive)
        if pid and pid != but:
            job = _job(entry)
            follow = f" Follow it with: sudo tail -f {entry.get('log')}" if job == "deploy" else ""
            raise HostBusy(
                f"a {job} of lab '{name}' (owner {record['owner']}) is running on this "
                f"host (pid {pid}).{follow}"
            )


def refuse_owner_or_rodeo(record: dict[str, Any], lab: Lab, owner: str,
                          alive: Callable[[int], bool] = pid_alive) -> None:
    """Refuse a deploy the host cannot take at all, whether or not something runs on it."""
    if not same_rodeo(record, lab):
        raise HostBusy(
            f"this host already runs {describe(record, alive)}, and a host runs one rodeo at a "
            "time. To free it, its owner or a co-owner runs `rodeo clean` in that lab's "
            "directory (each copy's, when it has several)."
        )
    _refuse_stranger(record, owner, alive)
    for name, entry in record["copies"].items():
        if name != lab.copy and lab.dir and entry.get("dir") == lab.dir:
            raise HostBusy(
                f"{lab.dir} on this host holds copy '{name}', and a deploy of '{lab.copy}' "
                "there would overwrite the files that clean needs. Give each copy its own directory."
            )


def refuse_deploy(record: dict[str, Any], lab: Lab, owner: str,
                  alive: Callable[[int], bool] = pid_alive) -> None:
    """Raise HostBusy when *owner* may not deploy *lab* now on the host of *record*."""
    refuse_owner_or_rodeo(record, lab, owner, alive)
    _refuse_running(record, lab.copy, alive)


def deployed_elsewhere(entry: dict[str, Any], lab: Lab) -> str | None:
    """The directory a lab-in-a-box copy was deployed from, when it is not *lab*'s and still
    has the lab.json that its destroy needs: only a clean there removes those VMs."""
    from .labinabox_host import deployed_lab_files

    where = entry.get("dir")
    if lab.kind != LAB_IN_A_BOX or not where or where == lab.dir:
        return None
    try:
        found = deployed_lab_files(Path(where))
    except PermissionError:
        return where  # e.g. under /root, before sudo: cannot check, so it counts as there
    except OSError:
        return None
    return where if found else None


def refuse_elsewhere(lab: Lab, where: str | None) -> None:
    """Refuse a deploy of a copy that was deployed from *where*, another directory."""
    if where:
        raise HostBusy(f"'{lab.copy}' was deployed on this host from {where}: deploy or clean it there.")


def check(lab: str | Lab, owner: str) -> dict[str, Any] | None:
    """Raise HostBusy when *owner* may not deploy *lab* here now; else the current record."""
    lab = _lab(lab)
    record = read_record()
    if record is None:
        return None
    refuse_deploy(record, lab, owner)
    refuse_elsewhere(lab, deployed_elsewhere(record["copies"].get(lab.copy, {}), lab))
    return record


@contextlib.contextmanager
def acquire(lab: str | Lab, owner: str, co_owners: Iterable[str] = ()) -> Iterator[None]:
    """Hold the host for a deploy of *lab*. The pid goes on exit; the record stays."""
    lab, pid = _lab(lab), os.getpid()
    try:
        with _exclusive():
            record = check(lab, owner) or {
                "lab": lab.rodeo, "type": lab.kind, "owner": owner, "co_owners": [], "copies": {},
            }
            if owner == record["owner"]:  # a co-owner's plan never changes who co-owns the lab
                record["co_owners"] = list(co_owners)
            record["type"] = lab.kind
            first = record["copies"].get(lab.copy, {}).get("deployed_at")
            record["copies"][lab.copy] = {
                "dir": lab.dir,
                "deployed_at": first or datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "pid": pid,
                "job": "deploy",
                "log": str(rodeo_logs_dir() / f"{lab.copy}.log"),
            }
            _save(record)
    except OSError as exc:
        raise ConfigError(f"cannot write the host record {record_path()}: {exc}") from exc
    try:
        yield
    finally:
        _clear_pid(lab.copy, pid)


def _clear_pid(copy: str | None, pid: int) -> None:
    """End the job of *copy* (None: of the whole host)."""
    # Best effort: once this process ends, its pid no longer counts as running.
    with contextlib.suppress(OSError, ConfigError), _exclusive():
        record = read_record()
        entry = record if copy is None or record is None else record["copies"].get(copy)
        if entry and entry.get("pid") == pid:
            entry["pid"] = None
            _save(record)


def release(lab: str | Lab | None, owner: str) -> bool:
    """Drop *lab*'s copy after it was removed (None: every copy). True when that freed the host."""
    if read_record() is None:
        return False
    with _exclusive():
        record = read_record()
        if record is None:
            return False
        copy = None
        if lab is not None:
            lab = _lab(lab)
            copy = lab.copy
            if not same_rodeo(record, lab) or copy not in record["copies"]:
                return False
        _refuse_stranger(record, owner)
        _refuse_running(record, copy, but=os.getpid())  # clean holds the host while it works
        if copy is not None:
            del record["copies"][copy]
            if record["copies"]:
                _save(record)
                return False
        record_path().unlink()
        return True


# --- what the commands call ---------------------------------------------------------------

def vms_not_local(cfg: dict | None) -> bool:
    """A lab-in-a-box lab on a remote host or in the cloud keeps no VMs in local
    libvirt: its own destroy removes them, so there is nothing local to judge."""
    if not cfg or cfg.get("type") != LAB_IN_A_BOX:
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


def check_deploy(cfg: dict) -> None:
    """Refuse early, before a deploy touches the host. Writes nothing."""
    if applies(cfg):
        plan_co_owners(cfg)
        check(lab_of(cfg), owner_identity())


def hold_for_deploy(cfg: dict) -> contextlib.AbstractContextManager[None]:
    """:func:`acquire` for the lab in *cfg*; a no-op where the host lock does not apply."""
    if not applies(cfg):
        return contextlib.nullcontext()
    return acquire(lab_of(cfg), owner_identity(), plan_co_owners(cfg))


def copy_here(record: dict[str, Any], cfg: dict | None) -> Lab | None:
    """The lab in *cfg* when it is a copy of the rodeo on this host, with its VMs here."""
    if not cfg or vms_not_local(cfg):
        return None
    lab = lab_of(cfg)
    return lab if same_rodeo(record, lab) else None


def other_copies(cfg: dict | None) -> list[str]:
    """The copies on this host besides the one in *cfg*, when *cfg* is a copy itself."""
    record = read_record()
    lab = copy_here(record, cfg) if record else None
    return [name for name in record["copies"] if name != lab.copy] if record and lab else []


def _teardown_copy(record: dict[str, Any], cfg: dict | None, all_: bool) -> str | None:
    """The copy a clean of *cfg* holds. None is the whole host: ``--all``, or a lab that is
    not of this rodeo, whose clean may still remove files that its deploy uses."""
    lab = None if all_ else copy_here(record, cfg)
    return lab.copy if lab else None


def check_teardown(cfg: dict | None = None, all_: bool = False) -> None:
    """Refuse a clean by a stranger or during a deploy or clean of what it removes. A host
    with no record needs no owner."""
    record = read_record()
    if record is not None:
        _refuse_stranger(record, owner_identity())
        _refuse_running(record, _teardown_copy(record, cfg, all_))


@contextlib.contextmanager
def hold_for_teardown(cfg: dict | None = None, all_: bool = False) -> Iterator[None]:
    """Hold what clean removes while it works, so no deploy of it starts. Checks again
    first: a deploy may have taken the host while clean waited for an answer."""
    if read_record() is None:
        yield
        return
    pid, copy = os.getpid(), None
    try:
        with _exclusive():
            check_teardown(cfg, all_)
            record = read_record()
            if record is not None:
                copy = _teardown_copy(record, cfg, all_)
                # A copy the record does not know yet gets an entry too, or its deploy could start.
                entry = record if copy is None else record["copies"].setdefault(
                    copy, {"dir": lab_dir_of(cfg or {}), "deployed_at": None})
                entry.update(pid=pid, job="clean")
                _save(record)
    except OSError as exc:
        raise ConfigError(f"cannot write the host record {record_path()}: {exc}") from exc
    try:
        yield
    finally:
        _clear_pid(copy, pid)
