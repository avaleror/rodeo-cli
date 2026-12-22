"""rodeo plan — read-only diff of desired (plan YAML) vs actual (host) state."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import click
from rich.console import Console
from rich.markup import escape

from ..config import ConfigError, load_config, provisioner, validate_config
from ..drift import DriftReport, collect_drift, inspect_host, missing_vm_note
from ..engine.libvirt import LibvirtDriver, names_safe_to_clean
from ..inventory import plan_vm_rows
from ..labimport import SECRET_KEY_RE
from ..profiles import get_profile
from ..state import is_phase_done, load_state
from ._options import config_options

console = Console()

#: Version of the ``--output json`` object. Bump on a breaking change.
PLAN_JSON_SCHEMA = 1


@click.command("plan")
@config_options
@click.option(
    "--output",
    "output_fmt",
    type=click.Choice(["text", "json"], case_sensitive=False),
    default="text",
    show_default=True,
    help="json prints one object (no credentials, no secret values) for scripts and MCP.",
)
@click.option(
    "--diff", "show_diff", is_flag=True,
    help="Show only what would change, one row per VM, network and node manifest: "
         "+ create, ~ change, - delete, ! conflict.",
)
def plan_cmd(
    config_path: str,
    config_dir: str | None,
    params: tuple[str, ...],
    paramfile: str | None,
    output_fmt: str = "text",
    show_diff: bool = False,
) -> None:
    """Show what `rodeo deploy` would do, without changing anything."""
    as_json = output_fmt.lower() == "json"
    if config_dir is None:
        ctx = click.get_current_context()
        if ctx.obj:
            config_dir = ctx.obj.get("config_dir")
    # Read-only: no secret placeholder is resolved, so nothing printed below
    # (versions, storage paths, ...) can carry a secret or run a command.
    try:
        cfg = load_config(config_path, params=params, paramfile=paramfile, config_dir=config_dir)
    except ConfigError as exc:
        if as_json:
            click.echo(json.dumps({"schema": PLAN_JSON_SCHEMA, "error": scrub(str(exc), {})}, indent=2))
        else:
            console.print(f"[red]✗  {escape(str(exc))}[/red]")
        raise SystemExit(2)
    # The diff is still shown when the config would fail at deploy; the exit
    # code (2) tells scripts and MCP clients that deploy would refuse it.
    config_error: ConfigError | None = None
    try:
        validate_config(cfg, check=True)
    except ConfigError as exc:
        config_error = exc
        if not as_json:
            console.print(f"\n[yellow]⚠  Config issue (deploy will refuse): {escape(str(exc))}[/yellow]")
    profile = get_profile(cfg.get("type", "suse-virt"))
    if config_error is None:
        try:
            profile.plan_artifacts(cfg)  # e.g. an unknown suse-telco edition raises here
        except ConfigError as exc:
            config_error = exc
            if not as_json:
                console.print(f"\n[yellow]⚠  Config issue (deploy will refuse): {escape(str(exc))}[/yellow]")

    if show_diff:
        rows, note = diff_rows(cfg, profile)
        if as_json:
            out = {"schema": PLAN_JSON_SCHEMA, "name": cfg.get("name", "default"),
                   "provisioner": provisioner(cfg), "note": note, "rows": rows,
                   "summary": diff_summary(rows),
                   "config_error": str(config_error) if config_error is not None else None}
            click.echo(json.dumps(scrub(out, cfg), indent=2))
        else:
            # Manifest rows are text only: deploy's reconcile and the JSON rows
            # stay VMs and networks.
            _print_diff(rows + manifest_rows(cfg), note)
        if config_error is not None:
            raise SystemExit(2)
        return

    actual = _inspect_host(cfg)
    report = collect_drift(cfg, actual=actual)
    if as_json:
        data = plan_data(cfg, profile, report, config_error)
        click.echo(json.dumps(scrub(data, cfg), indent=2))
        if config_error is not None:
            raise SystemExit(2)
        return

    if actual is None:
        console.print("\n[yellow]⚠  libvirt not reachable on host — showing desired state only.[/yellow]")
    _print_foreign_vms(cfg)
    missing_note = missing_vm_note(cfg, profile, report)
    stuck = missing_note is not None  # vms is done, so deploy skips it
    create, change, ok = _print_vms(report, missing_note)
    _print_network(_network(cfg, report))
    downloads = _print_storage(cfg, profile)
    # A VM create/change the diff above just reported means the "vms" phase's
    # cached "done" state no longer reflects the host — flag that instead of
    # printing a plain checkmark that contradicts the diff a few lines up.
    pending = _print_phases(cfg, profile, vms_drift=report.vms_plan_drift)

    console.print()
    if create or change or downloads or pending:
        parts = []
        if create and stuck:
            parts.append(f"[yellow]{create} missing[/yellow]")
        elif create:
            parts.append(f"[green]{create} to create[/green]")
        if change:
            parts.append(f"[yellow]{change} to change (recreate via rodeo clean + deploy)[/yellow]")
        if ok:
            parts.append(f"{ok} unchanged")
        if downloads:
            parts.append(f"{downloads} download(s)")
        console.print(f"  Plan: {', '.join(parts)} — {pending} phase(s) pending.")
        if stuck:
            console.print("  Run [bold]rodeo deploy --from vms[/bold] to recreate the missing VMs "
                          "and re-run the phases after them.\n")
        else:
            console.print("  Run [bold]rodeo deploy[/bold] to apply.\n")
    elif actual is None:
        console.print("  [bold]Nothing to do in the phases[/bold], but libvirt is not reachable, "
                      "so the VMs were not compared.\n")
    else:
        console.print("  [bold green]Nothing to do — deployment matches the plan.[/bold green]\n")
    if config_error is not None:
        raise SystemExit(2)


# --- Diff view (--diff) -----------------------------------------------------

#: The symbol of each row state. lever never replaces an object, so there is no
#: replace symbol: a changed VM is redefined and picks the change up at its next reboot.
OPS = {"create": "+", "update": "~", "drift": "~", "delete": "-", "conflict": "!", "ok": " "}


def diff_rows(cfg: dict, profile) -> tuple[list[dict], str | None]:
    """(rows, note) for --diff. Each row: op, kind, name, state, diff (list of
    ``field: host -> plan`` lines), and for lever domains reboot_needed. The note
    says why the view is partial (host unreachable, images not prepared yet)."""
    if provisioner(cfg) == "lever":
        return _lever_diff_rows(cfg, profile)
    return _ansible_diff_rows(cfg, profile)


def _ansible_diff_rows(cfg: dict, profile) -> tuple[list[dict], str | None]:
    actual = _inspect_host(cfg)
    report = collect_drift(cfg, actual=actual)
    missing_note = missing_vm_note(cfg, profile, report)
    rows = []
    for c in report.vm_changes:
        if c.kind == "create":
            rows.append({"op": "+", "kind": "domain", "name": c.name, "state": "create",
                         "diff": [missing_note] if missing_note else []})
        else:
            unit = " MiB" if c.kind == "memory" else ""
            rows.append({"op": "~", "kind": "domain", "name": c.name, "state": "update",
                         "diff": [f"{c.kind}: {c.from_value}{unit} -> {c.to_value}{unit}"]})
    for name, _desired, _ip, _state in report.vm_ok:
        if report.reachable:
            rows.append({"op": " ", "kind": "domain", "name": name, "state": "ok", "diff": []})
        else:
            rows.append({"op": "+", "kind": "domain", "name": name, "state": "create", "diff": []})
    if report.reachable and report.net_active:
        rows.append({"op": " ", "kind": "network", "name": "default", "state": "ok", "diff": []})
    else:
        rows.append({"op": "+", "kind": "network", "name": "default", "state": "create", "diff": []})
    note = None if report.reachable else "libvirt not reachable: every object shows as create."
    return rows, note


def _saved_stack_id(plan_name: str) -> str | None:
    """The lab's lever stack id if a deploy already made one. Never creates it: plan is read-only."""
    sid = (load_state(plan_name).get("lever") or {}).get("stack_id")
    return str(sid) if sid else None


def _lever_diff_rows(cfg: dict, profile) -> tuple[list[dict], str | None]:
    import uuid

    from ..inventory import plan_vm_rows
    from ..lever.backend import LibvirtBackend
    from ..lever.errors import LeverError
    from ..lever.plan import plan as lever_plan
    from ..lever.schema import check_stack

    plan_name = cfg.get("name", "default")
    sid = _saved_stack_id(plan_name)
    note = None
    if sid is None:
        # Never deployed: a throwaway id renders the same names, so every object shows
        # as create, or as conflict when something else already holds the name.
        sid = str(uuid.uuid4())
        note = "not deployed yet."
    try:
        stack = check_stack(profile.lever_stack(cfg, sid))
    except (ConfigError, LeverError) as exc:
        rows = [{"op": "+", "kind": "domain", "name": name, "state": "create", "diff": []}
                for name, _ in plan_vm_rows(cfg)]
        return rows, f"cannot build the lab's stack yet ({exc}): planned VMs only."
    uri = cfg.get("libvirt", {}).get("uri", "qemu:///system")
    try:
        result = lever_plan(stack, LibvirtBackend(uri))
    except LeverError as exc:
        rows = [{"op": "+", "kind": "domain", "name": vm["name"], "state": "create", "diff": []}
                for vm in stack.get("vms", [])]
        return rows, f"libvirt not reachable ({exc}): planned VMs only."
    rows = []
    for r in result["rows"]:
        row = {"op": OPS[r["state"]], "kind": r["kind"], "name": r["name"],
               "state": r["state"], "diff": list(r.get("diff") or [])}
        if r["state"] == "conflict":
            holder = r.get("holder")
            row["diff"] = (["exists, not made by this lab's stack (unmarked)"] if holder == "unmarked"
                           else [f"held by another stack ({holder})"])
        if r.get("reboot_needed"):
            row["reboot_needed"] = True
        rows.append(row)
    return rows, note


def manifest_rows(cfg: dict) -> list[dict]:
    """One row per node manifest, against the record the apply phase keeps (#461):
    + not applied yet, ~ changed since its last apply, - recorded but gone. Local
    only: reads the lab folder and the state file, never the node."""
    from ..engine.runner import _LAB_DIRS

    record = load_state(cfg.get("name", "default")).get("applied_manifests") or {}
    config_dir = cfg.get("config_dir", "")
    root = Path(config_dir) if config_dir else None
    vm_cfg = cfg.get("vms", {})
    files: dict[str, dict[str, Path]] = {}
    if root is not None and root.is_dir():
        for d in sorted(d for d in root.iterdir() if d.is_dir()):
            if d.name in _LAB_DIRS and d.name not in vm_cfg:
                continue
            files[d.name] = {f.name: f for f in d.iterdir()
                             if f.is_file() and f.suffix in (".yaml", ".yml")}
    rows = []
    # Like the apply phase: a node whose whole folder is gone is pruned only
    # while it is still one of the lab's VMs.
    nodes = set(files) | {n for n in record if n in vm_cfg}
    for node in sorted(nodes):
        local, old = files.get(node, {}), record.get(node) or {}
        for fname in sorted(set(local) | set(old)):
            if fname not in local:
                op, st = "-", "delete"
            elif fname not in old:
                op, st = "+", "create"
            elif hashlib.sha256(local[fname].read_bytes()).hexdigest() != old[fname].get("sha256"):
                op, st = "~", "update"
            else:
                op, st = " ", "ok"
            rows.append({"op": op, "kind": "manifest", "name": f"{node}/{fname}", "state": st, "diff": []})
    return rows


def diff_summary(rows: list[dict]) -> dict[str, int]:
    out = {"create": 0, "change": 0, "delete": 0, "conflict": 0, "unchanged": 0}
    key = {"+": "create", "~": "change", "-": "delete", "!": "conflict", " ": "unchanged"}
    for r in rows:
        out[key[r["op"]]] += 1
    return out


_OP_STYLE = {"+": "green", "~": "yellow", "-": "red", "!": "red", " ": "dim"}


def _print_diff(rows: list[dict], note: str | None) -> None:
    console.print()
    if note:
        console.print(f"  [yellow]⚠  {escape(note)}[/yellow]")
    for r in rows:
        style = _OP_STYLE[r["op"]]
        console.print(f"  [{style}]{escape(r['op'])} {r['kind']:<8} {escape(r['name'])}[/{style}]")
        for line in r["diff"]:
            console.print(f"        [dim]{escape(line)}[/dim]")
        if r.get("reboot_needed"):
            console.print("        [dim]running: takes effect at its next reboot[/dim]")
    s = diff_summary(rows)
    parts = [f"{s['create']} to create", f"{s['change']} to change", f"{s['delete']} to delete"]
    if s["conflict"]:
        parts.append(f"{s['conflict']} in conflict")
    parts.append(f"{s['unchanged']} unchanged")
    console.print(f"\n  Plan: {', '.join(parts)}.\n")


# --- JSON output ------------------------------------------------------------

def plan_data(cfg: dict, profile, report: DriftReport, config_error: ConfigError | None) -> dict:
    """The plan as one JSON-able object. Built from the same drift report,
    storage and phase checks as the text output; holds no credentials."""
    missing_note = missing_vm_note(cfg, profile, report)
    creates = [
        {"name": c.name, "desired": c.desired, "ip": c.ip,
         **({"note": missing_note} if missing_note else {})}
        for c in report.vm_changes if c.kind == "create"
    ]
    changes = [
        {"name": c.name, "kind": c.kind, "desired": c.desired, "ip": c.ip,
         "actual_state": c.actual_state, "from": c.from_value, "to": c.to_value}
        for c in report.vm_changes if c.kind != "create"
    ]
    unchanged = [
        {"name": name, "desired": desired, "ip": ip, "state": state}
        for name, desired, ip, state in report.vm_ok
    ]
    image_dir, storage = _storage_rows(cfg, profile)
    phases = _phase_rows(cfg, profile, vms_drift=report.vms_plan_drift)
    pending = [p["name"] for p in phases if p["state"] in ("pending", "failed")]
    downloads = [s for s in storage if not s["present"]]
    return {
        "schema": PLAN_JSON_SCHEMA,
        "name": cfg.get("name", "default"),
        "type": cfg.get("type", "suse-virt"),
        "host_reachable": report.reachable,
        "creates": creates,
        "changes": changes,
        "unchanged": unchanged,
        "foreign_vms": [{"name": n, "owner": o} for n, o in _foreign_vms(cfg)],
        "network": _network(cfg, report),
        "storage": {"image_dir": image_dir, "downloads": downloads},
        "phases": phases,
        "phases_pending": pending,
        "summary": {
            "create": report.create_count,
            "change": report.change_count,
            "unchanged": report.ok_count,
            "downloads": len(downloads),
            "phases_pending": len(pending),
        },
        "config_error": str(config_error) if config_error is not None else None,
    }


# ":/+": pathlib folds "//" into "/" in paths built from a URL-like value.
_URL_USERINFO = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*:/+)[^/@\s]+@")
_MASK = "***"
#: Shorter values are not masked: they would blank out ordinary words.
_MIN_SECRET_LEN = 4


def _plan_secret_values(cfg: Any, under_credentials: bool = False) -> set[str]:
    """Literal values the plan itself holds under credential keys (``credentials.*``
    or a key such as ``password``/``token``). Nothing resolves on this read path,
    so these literals are the only secret values the config can carry."""
    out: set[str] = set()
    if isinstance(cfg, dict):
        for k, v in cfg.items():
            secretish = under_credentials or k == "credentials" or bool(SECRET_KEY_RE.search(str(k)))
            if isinstance(v, (dict, list)):
                out |= _plan_secret_values(v, secretish)
            elif secretish and isinstance(v, (str, int, float)) and not isinstance(v, bool):
                out.add(str(v))
    elif isinstance(cfg, list):
        for v in cfg:
            out |= _plan_secret_values(v, under_credentials)
    return {v for v in out if len(v) >= _MIN_SECRET_LEN}


def scrub(obj: Any, cfg: dict) -> Any:
    """Mask credential values from ``cfg`` and URL userinfo in every string of ``obj``."""
    secrets = sorted(_plan_secret_values(cfg), key=len, reverse=True)

    def _str(s: str) -> str:
        s = _URL_USERINFO.sub(r"\1" + _MASK + "@", s)
        for value in secrets:
            s = s.replace(value, _MASK)
        return s

    def _walk(o: Any) -> Any:
        if isinstance(o, str):
            return _str(o)
        if isinstance(o, dict):
            return {k: _walk(v) for k, v in o.items()}
        if isinstance(o, list):
            return [_walk(v) for v in o]
        return o

    return _walk(obj)


# --- Text output ------------------------------------------------------------

def _foreign_vms(cfg: dict) -> list[tuple[str, str]]:
    """Planned names already stamped for a different plan: (name, owner)."""
    planned = [name for name, _ in plan_vm_rows(cfg)]
    if not planned:
        return []
    try:
        with LibvirtDriver(cfg["libvirt"]["uri"]) as lv:
            xml_by_name = {name: lv.domain_xml(name) for name in planned}
    except Exception:
        return []
    _, foreign = names_safe_to_clean(planned, xml_by_name, cfg.get("name", "default"))
    return list(foreign)


def _print_foreign_vms(cfg: dict) -> None:
    """Warn when a planned name is already stamped for a different plan."""
    for name, owner in _foreign_vms(cfg):
        console.print(
            f"[yellow]⚠  {name} exists and is owned by plan {owner}. "
            "rodeo clean will skip it.[/yellow]"
        )


def _inspect_host(cfg: dict) -> dict | None:
    """Shim so tests can monkeypatch plan_cmd._inspect_host (delegates to drift)."""
    return inspect_host(cfg)


def _print_vms(report: DriftReport, missing_note: str | None = None) -> tuple[int, int, int]:
    """With ``missing_note`` the vms phase is done, so the VMs not on the host are gone, not new."""
    console.print("\n[bold]  Virtual machines[/bold]")
    for c in report.vm_changes:
        line = f"    {c.name:<12} {c.desired:<22} {c.ip:<16}"
        if c.kind == "create":
            label = "[yellow]+ missing[/yellow]" if missing_note else "[green]+ create[/green]"
            console.print(f"{line} {label}")
            if missing_note:
                console.print(f"        [dim]{missing_note}[/dim]")
        elif c.kind == "memory":
            console.print(
                f"{line} [yellow]~ memory {c.from_value} → {c.to_value} MiB[/yellow]"
            )
        elif c.kind == "vcpu":
            console.print(f"{line} [yellow]~ vcpu {c.from_value} → {c.to_value}[/yellow]")
    for name, desired, ip, state in report.vm_ok:
        line = f"    {name:<12} {desired:<22} {ip:<16}"
        if state == "desired":
            console.print(f"{line} [dim]desired[/dim]")
        else:
            console.print(f"{line} [dim]✓ {state}[/dim]")
    return report.create_count, report.change_count, report.ok_count


def _network(cfg: dict, report: DriftReport) -> dict:
    """The lab's network: ``name``, ``bridge`` and ``state`` (desired|active|define).
    Ansible labs use libvirt's default network. A lever lab has its own NAT network,
    named on the host as lever names it; its bridge is known once a deploy saved the
    stack id (None before)."""
    if provisioner(cfg) != "lever":
        if not report.reachable:
            state = "desired"
        else:
            state = "active" if report.net_active else "define"
        return {"name": "default", "bridge": "virbr0", "state": state}
    from ..lab_stack import stack_name
    from ..lever.identity import nat_bridge, network_name

    sid = _saved_stack_id(cfg.get("name", "default"))
    name = network_name({"name": stack_name(cfg.get("name", "default"))}, "lab")
    state = "desired"
    if report.reachable:
        try:
            with LibvirtDriver(cfg["libvirt"]["uri"]) as lv:
                state = "active" if lv.net_is_active(name) else "define"
        except Exception:
            state = "desired"
    return {"name": name, "bridge": nat_bridge(sid, "lab") if sid else None, "state": state}


def _print_network(net: dict) -> None:
    console.print("\n[bold]  Network[/bold]")
    label = f"{net['name']} ({net['bridge']})" if net["bridge"] else net["name"]
    if net["state"] == "desired":
        console.print(f"    {escape(label)}  [dim]desired[/dim]")
    elif net["state"] == "active":
        console.print(f"    {escape(label)}  [dim]✓ active[/dim]")
    else:
        console.print(
            f"    {escape(label)}  [green]+ define/start[/green] [dim](vms/cluster phases)[/dim]"
        )


def _storage_rows(cfg: dict, profile) -> tuple[str, list[dict]]:
    """(image_dir, rows) for the files the lab's profile makes or fetches
    (profile.plan_artifacts). Each row: ``artifact``, ``section`` (storage|pxe),
    ``action``, ``present``. No pxe rows without a pxe_server phase."""
    try:
        artifacts = profile.plan_artifacts(cfg)
    except ConfigError:  # already reported as the plan's config issue (exit 2)
        artifacts = []
    rows = [
        {"artifact": r["artifact"], "section": r["section"], "action": r["action"],
         "present": Path(r["path"]).exists()}
        for r in artifacts
        if r["section"] != "pxe" or "pxe_server" in profile.phases
    ]
    return str(cfg["storage"]["image_dir"]), rows


def _print_storage(cfg: dict, profile) -> int:
    image_dir, rows = _storage_rows(cfg, profile)
    console.print(f"\n[bold]  Storage[/bold] [dim]({image_dir})[/dim]")
    downloads = 0
    pxe_header = False
    for row in rows:
        if row["section"] == "pxe" and not pxe_header:
            console.print("\n[bold]  PXE boot[/bold] [dim](pxe_server phase)[/dim]")
            pxe_header = True
        artifact = row["artifact"]
        if row["present"]:
            console.print(f"    {artifact:<34} [dim]✓ present[/dim]")
        else:
            console.print(f"    {artifact:<34} [green]+ {row['action']}[/green]")
            downloads += 1
    return downloads


def _phase_rows(cfg: dict, profile, vms_drift: bool = False) -> list[dict]:
    """One ``{name, state}`` per profile phase; state is done, drift, guarded,
    always (the profile never caches it, so every deploy runs it), pending or failed
    (pending with a recorded error)."""
    plan_name = cfg.get("name", "default")
    state = load_state(plan_name).get("phases", {})
    guard = cfg.get("deployment_target") == "instruqt"
    rows = []
    for phase in profile.phases:
        info = state.get(phase, {})
        # vms keeps the vms_drift check (the runner adds its lever key); other phases
        # count as done only for the key they completed with.
        key = None if phase == "vms" else profile.phase_key(phase, cfg)
        if info.get("completed") and phase == "vms" and vms_drift:
            st = "drift"
        elif is_phase_done(phase, plan_name, key):
            st = "done"
        elif guard and phase in profile.guarded_phases:
            st = "guarded"
        elif phase in profile.no_cache_phases:
            # Wins over a recorded error: a later success never clears it here.
            st = "always"
        else:
            st = "failed" if info.get("last_error") else "pending"
        row = {"name": phase, "state": st}
        if st == "always" and info.get("last_error"):
            row["last_error"] = info["last_error"]  # may be old: a success never clears it
        rows.append(row)
    return rows


def _print_phases(cfg: dict, profile, vms_drift: bool = False) -> int:
    console.print("\n[bold]  Phases[/bold]")
    pending = 0
    for row in _phase_rows(cfg, profile, vms_drift=vms_drift):
        phase, st = row["name"], row["state"]
        if st == "drift":
            console.print(
                f"    [yellow]~[/yellow]  {phase:<10} "
                f"[yellow]done, but drift detected (see Virtual machines above)[/yellow]"
            )
        elif st == "done":
            console.print(f"    [green]✓[/green]  {phase:<10} [dim]done[/dim]")
        elif st == "guarded":
            console.print(
                f"    [yellow]⊘[/yellow]  {phase:<10} [dim]guarded (instruqt) — needs --finalise[/dim]"
            )
        elif st == "always":
            err = row.get("last_error")
            note = f" (last recorded error: {escape(str(err))})" if err else ""
            console.print(f"    [dim]↻[/dim]  {phase:<10} [dim]runs every time{note}[/dim]")
        else:
            marker = "[red]✗[/red]" if st == "failed" else "[dim]○[/dim]"
            console.print(f"    {marker}  {phase:<10} [dim]pending[/dim]")
            pending += 1
    return pending
