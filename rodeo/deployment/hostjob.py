"""The shell ``rodeo up`` and ``rodeo fleet`` send to a host to start ``rodeo up`` in the
background, and the shell that reads its state (design: docs/design/unify-up-fleet.md 3.3).

Two run styles. Both write under ~/.rodeo/logs; the strings differ because each must stay
byte for byte what that path sends today:

* ``pidfile`` (``rodeo up``): background job plus ``<base>-up.pid``; already running is exit 75
  with ``AWS_UP_RUNNING``; state is read through ``AWS_UP_*`` markers.
* ``tmux`` (``rodeo fleet``): session ``rodeo-fleet-<workshop>-<host>``; already running is
  ``ALREADY_RUNNING`` and exit 0; state is the ``RODEO_FLEET_UP:<exit>:<sessions>`` marker.

Every string here is what a host receives: golden tests pin them byte for byte.
"""
from __future__ import annotations

import re
import shlex
from typing import Any

# --- shared -----------------------------------------------------------------------------

def log_base(name: str) -> str:
    """The file-name stem for a run's log, pid and exit files: ``<stem>-up.log`` and friends.

    Only the stem is interpolated into the remote shell script, so anything unusual in a
    target name is flattened to a safe token.
    """
    return re.sub(r"[^A-Za-z0-9._-]", "-", name) or "remote"


# --- pidfile style (rodeo up) -------------------------------------------------------------

UP_RUNNING = "AWS_UP_RUNNING"
UP_DETACHED = "AWS_UP_DETACHED"
UP_EXIT = "AWS_UP_EXIT:"
UP_STATUS = "AWS_UP_STATUS"
UP_LOG = "AWS_UP_LOG"
ALREADY_RUNNING_EXIT = 75


def pidfile_prelude(base: str, *, detach: bool) -> str:
    """Log paths, the already-running guard (exit 75) and the stale exit file removal."""
    running = (
        f"printf '{UP_RUNNING} pid=%s log=%s\\n' \"$rpid\" \"$log\"; " if detach else ""
    )
    return (
        # The log directory does not exist on a fresh host: rodeo creates
        # ~/.rodeo/logs on first run, but that run *is* the one being logged,
        # so it must exist before rodeo starts. $HOME is /root here
        # (sudo -n bash -lc).
        'mkdir -p "$HOME/.rodeo/logs"; '
        f'log="$HOME/.rodeo/logs/{base}-up.log"; '
        f'pidf="$HOME/.rodeo/logs/{base}-up.pid"; '
        f'exitf="$HOME/.rodeo/logs/{base}-up.exit"; '
        # The job creates the log by redirecting into it, but followed_job's
        # tail can open it first and exit ("no files remaining"), losing the
        # deploy's output for the whole session. Creating it here is a no-op
        # for an existing log, so the offset below still skips earlier runs.
        ': >>"$log"; '
        # rodeo outlives the SSH session (laptop asleep, Ctrl-C, run_remote
        # timeout), so a re-run must not start a second deploy racing the first
        # one on the same lab. A pid file, not flock: a lock fd would be
        # inherited by whatever the deploy leaves running, like the tee pipe.
        # Only the first field is the pid: a detached run adds its start time.
        'rpid=""; [ -s "$pidf" ] && read -r rpid _ <"$pidf" || true; '
        'if [ -n "$rpid" ] && kill -0 "$rpid" 2>/dev/null '
        '&& grep -qa rodeo "/proc/$rpid/cmdline" 2>/dev/null; then '
        'echo "rodeo up is already running on this host (pid $rpid),'
        ' started by an earlier session. Follow it with:'
        ' sudo tail -f $log" >&2; '
        f"{running}"
        f'exit {ALREADY_RUNNING_EXIT}; fi; '
    )


def followed_job(up: str) -> str:
    """Run *up* in the background and follow its log until it ends (human path)."""
    return (
        'off=$(( $(stat -c %s "$log" 2>/dev/null || echo 0) + 1 )); '
        "set +e; "
        # rodeo writes to the log, not to the SSH channel, and the laptop gets
        # this run's part of it through tail --pid, which ends when rodeo ends.
        # Piping into tee kept the session open for as long as any process the
        # deploy left behind still held that pipe: live-caught 2026-11-18, the
        # host finished at 19:15 and the laptop hung until the connection was
        # reset at 20:42, so a healthy lab came back as exit 1.
        f"{up} "
        '</dev/null >>"$log" 2>&1 & rp=$!; '
        'echo "$rp" >"$pidf"; '
        'tail -c "+$off" --pid="$rp" -f "$log"; '
        'wait "$rp"; ec=$?; rm -f "$pidf"; set -e; '
        f'echo {UP_EXIT}$ec; '
        "exit \"$ec\""
    )


def detached_job(up: str, base: str = "aws") -> str:
    """Start *up* as a job that records its own pid and outcome, then return.

    The job, not this shell, writes ``<base>-up.pid`` (its pid and start time,
    field 22 of its /proc stat) before rodeo starts, so an instant failure
    can't race us, and writes rodeo's exit code to ``<base>-up.exit`` before it
    removes the pid file. It keeps today's redirections: nothing holds the SSH
    channel, so the session ends as soon as this script does.
    """
    job = (
        f'pidf="$HOME/.rodeo/logs/{base}-up.pid"; exitf="$HOME/.rodeo/logs/{base}-up.exit"; '
        # $$ is this job's shell. /proc/self would be sed's own process. Field
        # 22 counted after the ") " that closes the command name, which may
        # itself contain spaces: field 3 there is the first, so 22 is the 20th.
        'st=$(sed "s/^.*) //" /proc/$$/stat | cut -d " " -f 20); '
        'echo "$$ $st" >"$pidf"; '
        f'{up} </dev/null >>"$HOME/.rodeo/logs/{base}-up.log" 2>&1; '
        'ec=$?; echo "$ec" >"$exitf.tmp" && mv -f "$exitf.tmp" "$exitf"; '
        'rm -f "$pidf"; exit "$ec"'
    )
    return (
        f'sh -c {shlex.quote(job)} </dev/null >>"$log" 2>&1 & rp=$!; '
        # Wait (5 s at most) for the job's own record, or its exit file if it
        # already finished.
        'i=0; while [ "$i" -lt 50 ] && [ ! -s "$pidf" ] && [ ! -s "$exitf" ]; do '
        'sleep 0.1; i=$((i + 1)); done; '
        'st=""; [ -s "$pidf" ] && read -r _ st <"$pidf" || true; '
        f"printf '{UP_DETACHED} pid=%s start=%s log=%s\\n' \"$rp\" \"$st\" \"$log\"; "
        "exit 0"
    )


_STATUS_TEMPLATE = (
    'd="$HOME/.rodeo/logs"; log="$d/@BASE@-up.log"; pidf="$d/@BASE@-up.pid"; exitf="$d/@BASE@-up.exit"; '
    'state=none; pid=""; code=""; '
    # The exit file first: the job writes it before it removes its pid file.
    'if [ -s "$exitf" ]; then state=exited; read -r code _ <"$exitf" || true; '
    'elif [ -s "$pidf" ]; then read -r pid st <"$pidf" || true; state=gone; '
    'if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then '
    # A recorded start time must match, or the pid was reused. A followed
    # (non-detached) run records no start time: then it must still be rodeo.
    'if [ -n "${st:-}" ]; then '
    '[ "$(sed "s/^.*) //" "/proc/$pid/stat" | cut -d " " -f 20)" = "$st" ] && state=running; '
    'elif grep -qa rodeo "/proc/$pid/cmdline" 2>/dev/null; then state=running; fi; '
    'fi; fi; '
    f'printf "{UP_STATUS} state=%s pid=%s exit=%s log=%s\\n" "$state" "$pid" "$code" "$log"; '
    f'echo {UP_LOG}; [ -f "$log" ] && tail -n "$1" "$log"; exit 0'
)


def status_script(base: str = "aws") -> str:
    """The remote shell that reports one target's deploy state and the tail of its log."""
    return _STATUS_TEMPLATE.replace("@BASE@", log_base(base))


def marker_fields(stdout: str, marker: str) -> dict[str, Any]:
    """The key=value fields of the last *marker* line; pid as an int when it is one."""
    line = next(ln for ln in reversed(stdout.splitlines()) if ln.startswith(marker + " "))
    fields: dict[str, Any] = {}
    for part in line[len(marker) + 1:].split(" "):
        key, _, value = part.partition("=")
        if key:
            fields[key] = value
    if str(fields.get("pid", "")).isdigit():
        fields["pid"] = int(fields["pid"])
    return fields


def reported_already_running(rc: int, stdout: str | None) -> dict[str, Any] | None:
    """The guard's fields when the host refused to start a second deploy, else None."""
    if rc == ALREADY_RUNNING_EXIT and f"{UP_RUNNING} " in (stdout or ""):
        return marker_fields(stdout or "", UP_RUNNING)
    return None


def reported_detached(ok: bool, stdout: str | None) -> dict[str, Any] | None:
    """The detached job's pid, start and log when the host started it, else None."""
    if ok and f"{UP_DETACHED} " in (stdout or ""):
        return marker_fields(stdout or "", UP_DETACHED)
    return None


def followed_exit_code(out: str) -> str | None:
    """The exit code the followed job reported (last marker line), or None."""
    if UP_EXIT in out:
        for line in reversed(out.splitlines()):
            if line.startswith(UP_EXIT):
                return line.split(":", 1)[1].strip()
    return None


def parse_status(out: str) -> tuple[dict[str, Any], list[str]] | None:
    """(state fields with pid/exit as ints or None, log tail) from ``status_script`` output."""
    if f"{UP_STATUS} " not in out:
        return None
    info = marker_fields(out, UP_STATUS)
    for key in ("pid", "exit"):
        value = info.get(key, "")
        info[key] = int(value) if str(value).lstrip("-").isdigit() else None
    tail = out.split(f"{UP_LOG}\n", 1)[1] if f"{UP_LOG}\n" in out else ""
    return info, tail.splitlines()


# --- tmux style (rodeo fleet) -------------------------------------------------------------

FLEET_MARK = "RODEO_FLEET_UP:"
FLEET_EXIT_FILE = '"$HOME/.rodeo/logs/fleet-up.exit"'
FLEET_LOG_FILE = '"$HOME/.rodeo/logs/fleet-up.log"'
_ALREADY = "ALREADY_RUNNING:"


def tmux_session_name(workshop: str, host_id: str) -> str:
    """Safe tmux session name (alphanumeric + hyphen)."""
    raw = f"rodeo-fleet-{workshop}-{host_id}"
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", raw).strip("-")
    return cleaned[:80] or "rodeo-fleet"


def tmux_job(lab: str, steps: str, up_args: str, session: str) -> str:
    """Detached tmux session running ``rodeo up --no-tmux`` in *lab* (already shell-quoted).

    *steps* run in the lab before rodeo (student key, trust); *up_args* follow
    ``rodeo up --yes --no-tmux``.
    """
    sess = shlex.quote(session)
    # pipefail: without it $? is tee's status (always 0) and a failed rodeo up
    # (e.g. a custom script) looked like success. The exit code also goes to
    # fleet-up.exit, which `fleet status` reads: custom_scripts runs after
    # finalise, so the phases alone say "done" before the lab really is.
    inner = (
        f"set -o pipefail; rm -f {FLEET_EXIT_FILE}; "
        f"cd {lab} && {steps}rodeo up --yes --no-tmux {up_args}"
        f"2>&1 | tee -a {FLEET_LOG_FILE}; "
        f"rc=$?; echo $rc > {FLEET_EXIT_FILE}; echo FLEET_UP_EXIT:$rc"
    )
    return (
        f"command -v tmux >/dev/null || {{ echo 'tmux not installed' >&2; exit 1; }}; "
        f"mkdir -p \"$HOME/.rodeo/logs\"; "
        f"if tmux has-session -t {sess} 2>/dev/null; then "
        f"echo {shlex.quote(_ALREADY + session)}; "
        f"else "
        f"tmux new-session -d -s {sess} {shlex.quote(inner)}; "
        f"echo {shlex.quote('STARTED:' + session)}; "
        f"fi"
    )


def fleet_already_running(stdout: str) -> bool:
    """True when the start script found the host's session alive instead of starting one."""
    return _ALREADY in stdout


def fleet_status_marker() -> str:
    """Shell that prints the marker: the deploy's exit code, then live fleet sessions."""
    return (
        f"printf '\\n{FLEET_MARK}%s:%s\\n' "
        f"\"$(cat {FLEET_EXIT_FILE} 2>/dev/null)\" "
        f"\"$(tmux ls 2>/dev/null | grep -c '^rodeo-fleet-')\""
    )


def split_marker(stdout: str) -> tuple[str, int | None, bool | None]:
    """JSON body, deploy exit code (None if unknown), deploy session alive."""
    head, sep, tail = stdout.rpartition(FLEET_MARK)
    if not sep:
        return stdout, None, None
    code, _, sessions = tail.strip().partition(":")
    up_exit = int(code) if code.strip().isdigit() else None
    running = int(sessions) > 0 if sessions.strip().isdigit() else None
    return head, up_exit, running
