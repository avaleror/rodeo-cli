"""rodeo clean — destroy VMs, disks, and reset deploy state."""
from __future__ import annotations

import glob
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import click
from rich.console import Console
from rich.markup import escape

from .. import host_lock
from ..host_lock import vms_not_local as _vms_not_local
from ..engine.libvirt import LibvirtDriver, domain_name, domain_owners, looks_like_rodeo
from ..config import UntrustedLab, load_config, provisioner
from ..privilege import ensure_root, is_root
from ..profiles import get_profile
from ..state import reset_from
from ._options import config_options

console = Console()


def _virsh(*args: str, uri: str | None = None) -> None:
    cmd = ["virsh"]
    if uri:
        cmd.extend(["-c", uri])
    cmd.extend(args)
    subprocess.run(cmd, check=False, capture_output=True)


def _lever_stack_ids(plan_name: str | None) -> list[str]:
    """Stack ids to hand to lever destroy: this plan's, or with --all (None) every plan's."""
    from .. import lab_inventory
    from ..paths import rodeo_state_dir

    if plan_name is not None:
        sid = lab_inventory.known_stack_id(plan_name)
        return [sid] if sid else []
    ids = []
    for f in sorted(rodeo_state_dir().glob("*.yaml")):
        sid = lab_inventory.known_stack_id(f.stem)
        if sid:
            ids.append(sid)
    return ids


def _protected_objects(plan_name: str | None, uri: str) -> list[str]:
    """``kind name`` of every protected object of the lab's lever stack (with --all,
    of every plan's). A host lever cannot read has nothing it can protect."""
    ids = _lever_stack_ids(plan_name)
    if not ids:
        return []
    try:
        from ..lever.apply import protected
        from ..lever.backend import LibvirtBackend

        backend = LibvirtBackend(uri)
        return [obj for sid in ids for obj in protected(sid, backend)]
    except Exception:  # noqa: BLE001 - no libvirt-python: lever made nothing here
        return []


def _destroy_lever_stacks(plan_name: str | None, uri: str, expected: bool = False) -> bool:
    """Remove what lever created for the lab: the domains and networks carrying the
    stack's mark, its volumes and its seeds. Objects without the mark are left to the
    steps below. A lab that never ran on lever has nothing marked, so this is a no-op.
    True when lever destroy ran and succeeded."""
    ids = _lever_stack_ids(plan_name)
    if not ids:
        return False
    try:
        from ..lever.apply import destroy
        from ..lever.backend import LibvirtBackend
        from ..lever.writer import LibvirtWriter

        backend, writer = LibvirtBackend(uri), LibvirtWriter(uri)
        for sid in ids:
            for row in destroy({"id": sid}, backend, writer)["actions"]:
                console.print(f"  [dim]delete[/dim]   lever {row['kind']} {row['name']}")
        return True
    except Exception as exc:
        # Every lab has a stack id since phase 2, so on a lab that never ran on lever a
        # failure here (no libvirt-python, say) has nothing to report loudly.
        style = "yellow" if expected else "dim"
        console.print(f"[{style}]⚠  lever destroy failed ({type(exc).__name__}: {exc})[/{style}]")
        return False


def _restore_default_network(uri: str) -> None:
    """The vms role stopped libvirt's `default` network for lever's lab network; bring
    it back (autostart + start) so the Ansible path finds it. Absent means leave it."""
    try:
        with LibvirtDriver(uri) as lv:
            if lv.net_xml("default") is None or lv.net_is_active("default"):
                return
            lv.net_set_autostart("default", True)
            lv.net_start("default")
        console.print("  [dim]start[/dim]    libvirt default network (stopped for lever, autostart back on)")
    except Exception as exc:
        console.print(f"[yellow]⚠  could not restore libvirt default network ({exc})[/yellow]")


def _labinabox_local_vms(cfg: dict | None) -> list[str] | None:
    """VMs lab-in-a-box's own destroy_lab.py removes for a lab on this host: the
    nodes in the lab.json the deploy wrote (FQDN domains, which carry no rodeo
    mark). None when cfg is not a local lab-in-a-box lab; empty when nothing is
    deployed (no lab.json or no destroy_lab.py, so _destroy_labinabox_lab skips)."""
    if not cfg or cfg.get("type") != "lab-in-a-box" or _vms_not_local(cfg):
        return None
    import json

    from ..labinabox_host import LIAB_BIN, local_lab_json

    lab_json = local_lab_json(cfg)
    if not (lab_json.is_file() and (LIAB_BIN / "destroy_lab.py").is_file()):
        return []
    try:
        return sorted((json.loads(lab_json.read_text()).get("nodes") or {}))
    except (OSError, ValueError):
        return []


def _backing_chain(path: str) -> set[str]:
    """Backing files under a qcow2 image, read from its header (a VM needs them too)."""
    chain: set[str] = set()
    while path not in chain:
        try:
            with open(path, "rb") as fh:
                head = fh.read(20)
                offset, size = int.from_bytes(head[8:16], "big"), int.from_bytes(head[16:20], "big")
                if head[:4] != b"QFI\xfb" or not offset:
                    break
                fh.seek(offset)
                backing = fh.read(size).decode()
        except (OSError, UnicodeDecodeError):
            break
        path = os.path.join(os.path.dirname(path), backing)  # relative names are relative to the image
        chain.add(path)
    return chain


def _files_in_use(xml: str) -> set[str]:
    """Disks, ISOs and the NVRAM file a domain uses, plus each disk's backing files."""
    root = ET.fromstring(xml)
    files = {s.get("file") for s in root.iterfind("devices/disk/source") if s.get("file")}
    files |= {n.text.strip() for n in root.iterfind("os/nvram") if n.text}
    for f in list(files):
        files |= _backing_chain(f)
    return {os.path.realpath(f) for f in files}


def _select_vms(cfg: dict | None, all_: bool, include_unmarked: bool,
                uri: str) -> tuple[list[tuple[str, str, str]], list[str], set[str]]:
    """Pick the VMs clean removes, by rodeo's mark (``rodeo:plan=<lab>`` in the domain
    description), never by name alone.

    Returns ``(remove, skipped, in_use)``: remove is ``(vm, domain, lab)`` rows,
    skipped is one line per VM left alone, in_use the files those VMs use (clean must
    keep them). Raises when libvirt cannot be read.
    """
    remove: list[tuple[str, str, str]] = []
    skipped: list[str] = []
    kept: list[str] = []
    unmarked_hint = "no rodeo mark (a lab from before marks, or not rodeo's); --include-unmarked removes it"
    with LibvirtDriver(uri) as lv:
        if all_:
            for dom, owner in sorted(domain_owners(lv).items()):
                if owner:
                    remove.append((dom, dom, owner))
                elif include_unmarked and looks_like_rodeo(dom):
                    remove.append((dom, dom, "unmarked, picked by name (--include-unmarked)"))
                elif include_unmarked:
                    skipped.append(f"{dom}: no rodeo mark and no rodeo-like name")
                    kept.append(dom)
                else:
                    skipped.append(f"{dom}: {unmarked_hint}")
                    kept.append(dom)
            return remove, skipped, _kept_files(lv, kept)

        plan = (cfg or {}).get("name", "default")
        planned = list((cfg or {}).get("vms", {}))
        if planned:
            doms = {vm: domain_name(cfg, vm) for vm in planned}
            owners = domain_owners(lv, list(doms.values()))
        else:
            owners = {d: o for d, o in domain_owners(lv).items() if o == plan}
            doms = {d: d for d in owners}
        for vm, dom in doms.items():
            if dom not in owners:
                continue  # not defined on this host: nothing to remove
            owner = owners[dom]
            if owner == plan:
                remove.append((vm, dom, plan))
            elif owner:
                skipped.append(f"{vm}: owned by plan {owner}, not {plan}")
                kept.append(dom)
            elif include_unmarked:
                remove.append((vm, dom, f"{plan}, unmarked (--include-unmarked)"))
            else:
                skipped.append(f"{vm}: {unmarked_hint}")
                kept.append(dom)
        return remove, skipped, _kept_files(lv, kept)


def _kept_files(lv: LibvirtDriver, doms: list[str]) -> set[str]:
    """Files the VMs clean leaves alone use. Libvirt errors raise, like the mark check."""
    files: set[str] = set()
    for dom in doms:
        files |= _files_in_use(lv.conn.lookupByName(dom).XMLDesc())
    return files


# suse-telco leaves these besides its VMs: the bmc role's sushy-tools unit (a podman
# quadlet), EIB's work trees, and the boot media sushy uploads to libvirt's default pool.
TELCO_DIRS = ("eib-telco", "podman-eib", "podman-eib-tmp")
TELCO_FILES = ("mgmt-combustion.iso", "boot-*-iso-*.img")
TELCO_SUSHY_UNIT = "rodeo-sushy"


def _destroy_telco_extras(image_dir: Path) -> None:
    """Stop and remove the sushy-tools unit and telco's work trees. Best effort."""
    import shutil

    quadlet = Path("/etc/containers/systemd") / f"{TELCO_SUSHY_UNIT}.container"
    if quadlet.exists():
        console.print(f"  [dim]stop[/dim]     {TELCO_SUSHY_UNIT} (sushy-tools BMC)")
        subprocess.run(["systemctl", "stop", TELCO_SUSHY_UNIT], check=False, capture_output=True)
        quadlet.unlink(missing_ok=True)
        subprocess.run(["systemctl", "daemon-reload"], check=False, capture_output=True)
    for name in TELCO_DIRS:
        d = image_dir / name
        if d.is_dir():
            console.print(f"  [dim]delete[/dim]   {d}")
            shutil.rmtree(d, ignore_errors=True)


def _labinabox_vms_gone(cfg: dict) -> bool:
    """Whether none of the VMs *cfg* plans is on this host, for a lab whose lab.json is
    missing: never written (the deploy failed early), already cleaned, or lost with VMs
    still running. Unknown counts as not gone."""
    from ..labinabox import build_lab_json

    try:
        planned = set(build_lab_json(cfg, skip_unsupported=True)[0]["nodes"])
        with LibvirtDriver(cfg.get("libvirt", {}).get("uri", "qemu:///system")) as lv:
            left = sorted(planned & {dom.name() for dom in lv.conn.listAllDomains()})
    except Exception as exc:  # noqa: BLE001 - cannot tell: do not report the VMs as removed
        console.print(f"  [yellow]⚠[/yellow]  no lab.json, and cannot tell whether this lab's VMs "
                      f"are still on this host: {escape(str(exc))}")
        return False
    if left:
        console.print(f"  [yellow]⚠[/yellow]  no lab.json, but these VMs are still on this host: "
                      f"{escape(', '.join(left))}. Remove each with `virsh destroy <vm>` and "
                      "`virsh undefine --nvram <vm>`.")
    return not left


def _destroy_labinabox_lab(cfg: dict) -> bool:
    """lab-in-a-box names its VMs by FQDN and owns their disks and DNS records:
    let its own destroy_lab.py remove them, from the lab.json the deploy wrote.
    False when its VMs may still be there; lab.json then stays, so clean can run again."""
    from .. import labinabox_host as host
    from ..labinabox_host import LIAB_BIN

    tgt = host.target(cfg)
    if tgt["host"]:
        # Remote lab-in-a-box host: destroy_lab.py there, only for the lab
        # carrying this plan's owner marker (never someone else's lab).
        from ..ssh_key import ensure_rodeo_ssh_key

        plan = cfg.get("name", "rodeo")
        console.print(f"  [dim]destroy[/dim]  lab-in-a-box lab on {tgt['host']} ({host.remote_lab_dir(plan)})")
        r = subprocess.run(host.remote_ssh(tgt, str(ensure_rodeo_ssh_key())) + [host.remote_destroy_command(plan)],
                           check=False)
        if r.returncode != 0:
            console.print(f"  [yellow]⚠[/yellow]  remote destroy exited {r.returncode} (no lab of this plan there?)")
        return r.returncode == 0

    lab_json = host.local_lab_json(cfg)
    destroy = LIAB_BIN / "destroy_lab.py"
    if not lab_json.is_file():
        console.print("  [dim]skip[/dim]     lab-in-a-box destroy (no deployed lab.json)")
        return bool(host.cloud(cfg)) or _labinabox_vms_gone(cfg)
    spec = host.cloud(cfg)
    if spec and spec["cloudtype"] == host.HARVESTER and host.effective_mode(cfg) == "managed":
        text = host.LAB_CREATION_CFG.read_text() if host.LAB_CREATION_CFG.exists() else ""
        problem = host.harvester_conflict(spec["settings"], host.harvester_settings(text))
        if problem:
            console.print(f"  [yellow]⚠[/yellow]  lab-in-a-box destroy skipped: {escape(problem)}")
            return False
    if not destroy.is_file():
        console.print(f"  [yellow]⚠[/yellow]  lab-in-a-box destroy skipped: {destroy} is missing")
        return False
    console.print(f"  [dim]destroy[/dim]  lab-in-a-box lab ({lab_json})")
    r = subprocess.run([str(destroy), str(lab_json)], check=False)
    if r.returncode != 0:
        console.print(f"  [yellow]⚠[/yellow]  destroy_lab.py exited {r.returncode}")
        return False
    if host.effective_mode(cfg) == "existing":
        return True  # someone else's lab-in-a-box host: its network/firewall/hosts aren't ours

    if spec:
        # Cloud VMs (destroy_lab.py deleted them): drop rodeo's credentials file —
        # one per lab, see lab_in_a_box.cloud.account — and the learned addresses.
        from ..engine.labinabox_phase import NODES_RELPATH

        if spec["account"] and spec["settings"]:
            creds = host.credentials_path(spec["account"])
            if host.credentials_are_rodeo_managed(creds):
                creds.unlink()
        (Path(cfg.get("config_dir") or cfg.get("plan_dir") or ".") / NODES_RELPATH).unlink(missing_ok=True)
        lab_json.unlink()
        return True

    # This lab's own host setup: port forwards, /etc/hosts block, and (instance > 0)
    # its own libvirt network. Other labs/instances on the host are left alone.
    import json

    from ..engine import labinabox_phase
    from ..instances import instance_number
    from ..inventory import build_inventory

    lab = json.loads(lab_json.read_text())
    inv = build_inventory(cfg)
    net_name = inv.get("libvirt_network", {}).get("name") if instance_number(cfg) else None
    services = (inv.get("_raw_topology") or {}).get("exposed_services") or []
    for cmd in host.teardown_commands(lab, services, net_name, cfg.get("libvirt", {}).get("uri", "qemu:///system")):
        subprocess.run(cmd, check=False, capture_output=True)
    if services:
        subprocess.run(["firewall-cmd", "--reload"], check=False, capture_output=True)
    hosts = labinabox_phase.ETC_HOSTS
    if hosts.exists():
        hosts.write_text(host.replace_hosts_block(hosts.read_text(), cfg.get("name", "rodeo"), None))
    lab_json.unlink()
    return True


def _free_host(cfg: dict | None, all_: bool, include_unmarked: bool, uri: str) -> None:
    """Drop what this clean removed from the host's record. Runs only after the lab-in-a-box
    destroy of *cfg*, if it is such a lab, succeeded."""
    record = host_lock.read_record()
    if record is None:
        return
    here = host_lock.copy_here(record, cfg)
    if not all_ and here is None:
        return  # this clean removed another lab, or one somewhere else
    owner = host_lock.owner_identity()
    if record.get("type") == host_lock.LAB_IN_A_BOX:
        # Its VMs carry no rodeo mark, so libvirt cannot tell whether they are gone: only
        # this run's own destroy of a copy, from the directory it was deployed from, can.
        entry = record["copies"].get(here.copy) if here else None
        if entry is not None and not host_lock.deployed_elsewhere(entry, here):
            freed = host_lock.release(here, owner)
        else:
            freed = False
        left = None if freed else host_lock.read_record()
        if left is not None:
            _print_copies_left(left)
            return
    else:
        dropped: list[str] = []
        try:
            left = _select_vms(cfg, all_, include_unmarked, uri)[0]
            vms = [vm for vm, _dom, _owner in left]
            if here and not all_:  # VMs with this lab's mark that its plan does not list (any more)
                marked = _select_vms({"name": here.copy}, False, False, uri)[0]
                dropped = sorted({dom for _vm, dom, _owner in marked} - {dom for _vm, dom, _owner in left})
        except Exception as exc:  # noqa: BLE001 - cannot tell: the host stays taken
            vms = [f"unknown, libvirt could not be read: {exc}"]
        if vms:
            console.print(f"[yellow]⚠  host not freed, VMs left: {escape(', '.join(vms))}. "
                          "Run rodeo clean again.[/yellow]")
        if dropped:
            console.print(f"[yellow]⚠  host not freed, VMs of this lab that its plan does not list: "
                          f"{escape(', '.join(dropped))}. Put them back in the plan and clean again, or "
                          "run `rodeo clean --all`, which removes every rodeo VM on this host.[/yellow]")
        if vms or dropped:
            return
        freed = host_lock.release(None if all_ else here, owner)
    if freed:
        console.print(f"  [dim]free[/dim]     host (it ran lab {escape(str(record['lab']))})")


def _print_copies_left(record: dict) -> None:
    console.print("[yellow]⚠  host not freed, it still runs:[/yellow]")
    for name, entry in record["copies"].items():
        where = entry.get("dir") or "its lab directory"
        console.print(f"  {escape(name)}: run `rodeo clean` in {escape(str(where))}", soft_wrap=True)


@click.command("clean")
@config_options
@click.option("--yes", is_flag=True, help="Skip confirmation prompt.")
@click.option("--all", is_flag=True, help="Host reset mode: destroy every VM that carries rodeo's mark (any lab; unmarked VMs are skipped, see --include-unmarked), unconditionally clean the default libvirt network, delete all rodeo disk/ISO artifacts, clear ALL plan states, and (optionally with --secrets) remove global secrets. Leaves installed packages and the rodeo binary/link intact. Ideal for repurposing the host or starting completely fresh testing.")
@click.option("--force-network", is_flag=True, help="Force destroy the libvirt 'default' network even if other non-rodeo VMs exist.")
@click.option("--secrets", is_flag=True, help="Also remove ~/.rodeo/secrets.yaml (global passwords for the plan). Use with --all or --yes for host reset.")
@click.option("--hard", is_flag=True, help="Hard destroy (skip graceful stop first). Default is to run stop logic for VMs if running, for clean stopped state before destroy/undefine.")
@click.option("--refresh", is_flag=True, default=False, help="After cleaning, update rodeo-cli to the latest upstream code (same robust path as 'rodeo self-update'). Off by default so clean never changes the CLI version out from under you — important for pinned/Instruqt hosts.")
@click.option("--include-unmarked", is_flag=True, help="Also remove VMs without rodeo's mark: the lab's planned names, or with --all any rodeo-like name. For labs made before rodeo marked its VMs.")
@host_lock.owner_option
def clean_cmd(
    config_path: str, config_dir: str | None, params: tuple[str, ...], paramfile: str | None, yes: bool, all: bool, force_network: bool, secrets: bool, hard: bool, refresh: bool,
    include_unmarked: bool,
) -> None:
    """Destroy rodeo VMs, disks, ISOs, the libvirt network (per-plan or --all host reset), reset phase state, and optionally secrets.

    By default operates on the plan from config/plan file (specific VMs + plan state).
    Use --all for full host cleanup without needing a specific plan/config (every VM carrying rodeo's mark).
    VMs without the mark are skipped unless --include-unmarked.

    Graceful stop integration: unless --hard, will first run stop logic (VMs via shutdown if running) for clean state before destroy. See stop_cmd.py and user docs.
    """
    if not is_root():
        ensure_root(sys.argv[1:] + host_lock.owner_args())

    if config_dir is None:
        ctx = click.get_current_context()
        if ctx.obj:
            config_dir = ctx.obj.get("config_dir")

    # For --all we can operate without a full cfg (no vms from plan), but load if provided for name etc.
    cfg = None
    if not all or config_path or config_dir or params or paramfile:
        try:
            try:
                cfg = load_config(config_path, params=params, paramfile=paramfile, config_dir=config_dir,
                                  secrets="all")
            except UntrustedLab:
                # Teardown never waits for trust: an untrusted (or pre-upgrade) lab
                # is cleaned without resolving its secrets.
                console.print("[yellow]⚠  Lab not trusted: cleaning without resolving its secrets.[/yellow]")
                cfg = load_config(config_path, params=params, paramfile=paramfile, config_dir=config_dir)
        except Exception:
            if not all:
                raise
            cfg = {"name": "default", "storage": {"image_dir": "/var/lib/libvirt/images"} }

    host_lock.check_teardown(cfg, all)  # a stranger, or a running deploy, stops clean here

    image_dir = Path( (cfg or {}).get("storage", {}).get("image_dir", "/var/lib/libvirt/images") )
    uri0 = (cfg or {"libvirt": {"uri": "qemu:///system"}})["libvirt"]["uri"]
    # A protected lab (rodeo protect) stops clean before anything is stopped or removed.
    if held := _protected_objects(None if all else (cfg or {}).get("name", "default"), uri0):
        console.print(f"[red]✗  protected, nothing removed: {escape(', '.join(held))}. "
                      "Run `rodeo unprotect` first.[/red]")
        raise SystemExit(1)

    # Which VMs are rodeo's: only those carrying its mark. Unreadable means stop here,
    # unless the lab's VMs are not in local libvirt at all (remote/cloud lab-in-a-box).
    targets: list[tuple[str, str, str]] = []
    in_use: set[str] = set()
    liab_vms = None if all else _labinabox_local_vms(cfg)
    if not all and _vms_not_local(cfg):
        console.print("Lab VMs are not on this host: lab-in-a-box removes them.")
    elif liab_vms is not None:
        # lab-in-a-box's destroy_lab.py removes exactly the lab.json nodes; they carry
        # no rodeo mark, so listing them as unmarked skips would be wrong.
        console.print("VMs to remove (by lab-in-a-box's destroy, from lab.json):" if liab_vms
                      else "No VMs to remove (no deployed lab-in-a-box lab).")
        for vm in liab_vms:
            console.print(f"  {escape(vm)}  [dim](lab {escape((cfg or {}).get('name', 'default'))})[/dim]")
    else:
        try:
            targets, skipped, in_use = _select_vms(cfg, all, include_unmarked, uri0)
        except Exception as exc:  # noqa: BLE001 - any failure reading libvirt stops clean
            console.print(f"[red]✗  cannot read which VMs are rodeo's from libvirt ({escape(str(exc))}); "
                          "nothing removed.[/red]")
            raise SystemExit(1)
        for line in skipped:
            console.print(f"[yellow]⚠  skip {escape(line)}[/yellow]")
        console.print("VMs to remove:" if targets else "No VMs to remove.")
        for vm, _dom, owner in targets:
            console.print(f"  {escape(vm)}  [dim](lab {escape(owner)})[/dim]")
    domains = [dom for _vm, dom, _owner in targets]

    # Confirmation: tailor message for --all vs normal per-plan clean.
    if not yes:
        if all:
            msg = "This will DESTROY the VMs listed above (every VM with rodeo's mark), the default libvirt network, all disk/ISO artifacts, ALL plan state files"
            if secrets:
                msg += ", and the global secrets.yaml"
            msg += ". This fully resets the host for fresh testing or repurposing (packages and rodeo binary are left alone)."
            console.print(f"\n[bold red]{msg}[/bold red]")
        else:
            console.print("\n[bold red]This will destroy the VMs listed above, and the disks and ISOs for the current plan.[/bold red]")
        click.confirm("Continue?", abort=True)

    # Until this command ends: a deploy started from here on is refused.
    click.get_current_context().with_resource(host_lock.hold_for_teardown(cfg, all))
    console.print()

    liab_gone = True
    if cfg and cfg.get("type") == "lab-in-a-box":
        liab_gone = _destroy_labinabox_lab(cfg)

    # If not --hard, do graceful stop first (VMs via ACPI shutdown) so clean happens on stopped infra.
    # This ensures 'rodeo clean' (even without explicit 'rodeo stop') leaves clean state; --hard for immediate force.
    if not hard:
        try:
            uri = (cfg or {"libvirt": {"uri": "qemu:///system"}})["libvirt"]["uri"]
            with LibvirtDriver(uri) as lv:
                for vm, dom, _owner in targets:
                    if lv.is_running(dom):
                        console.print(f"  [dim]graceful stop (before destroy)[/dim] {vm}")
                        lv.shutdown(dom)
                        # short wait
                        for _ in range(15):
                            if not lv.is_running(dom):
                                break
                            time.sleep(2)
        except Exception as exc:
            console.print(f"[yellow]⚠ graceful stop before clean failed ({exc}), will hard destroy[/yellow]")

    # What lever created goes first, through lever (lever destroy, by the stack's mark).
    on_lever = provisioner(cfg or {}) == "lever"
    if _destroy_lever_stacks(None if all else (cfg or {}).get("name", "default"), uri0,
                             expected=on_lever) and on_lever:
        _restore_default_network(uri0)

    # Stop + undefine VMs and tear down the default network.
    # Prefer libvirt-python; fall back to virsh if it is not installed.
    # For --all or --force-network we destroy the network unconditionally (after VM cleanup).
    do_force_net = all or force_network
    # Another copy may use that network, also one whose deploy has not made its VMs yet.
    copies = [f"copy {name}" for name in host_lock.other_copies(cfg)]

    uri = (cfg or {"libvirt": {"uri": "qemu:///system"}})["libvirt"]["uri"]
    try:
        with LibvirtDriver(uri) as lv:
            for vm, dom, _owner in targets:
                console.print(f"  [dim]destroy[/dim]  {vm}")
                lv.destroy(dom)
                lv.undefine(dom)
            try:
                others = copies + sorted({d.name() for d in lv.conn.listAllDomains()} - set(domains))
            except Exception:  # noqa: BLE001 - cannot tell what else runs here: keep the network
                others = ["(unknown: libvirt could not list domains)"]
            if others and not do_force_net:
                console.print(
                    f"  [yellow]keep[/yellow]     libvirt default network "
                    f"[dim](still in use: {', '.join(others[:5])})[/dim]"
                )
            else:
                if others and do_force_net:
                    console.print("  [yellow]force[/yellow]    libvirt default network ( --force-network / --all )")
                console.print("  [dim]destroy[/dim]  libvirt default network")
                lv.net_destroy("default")
                lv.net_undefine("default")
    except RuntimeError as exc:
        console.print(f"[yellow]⚠  {exc} — falling back to virsh[/yellow]")

        for vm, dom, _owner in targets:
            console.print(f"  [dim]destroy[/dim]  {vm} (virsh)")
            _virsh("destroy", dom, uri=uri)
            _virsh("undefine", "--nvram", dom, uri=uri)

        try:
            res = subprocess.run(
                ["virsh", "-c", uri, "list", "--all", "--name"],
                capture_output=True, text=True, check=False
            )
            all_names = [n.strip() for n in res.stdout.splitlines() if n.strip()]
            others = copies + sorted(set(all_names) - set(domains))
            if others and not do_force_net:
                console.print(
                    f"  [yellow]keep[/yellow]     libvirt default network "
                    f"[dim](still in use: {', '.join(others[:5])})[/dim]"
                )
            else:
                if others and do_force_net:
                    console.print("  [yellow]force[/yellow]    libvirt default network (virsh, --force-network / --all)")
                console.print("  [dim]destroy[/dim]  libvirt default network (virsh)")
                _virsh("net-destroy", "default", uri=uri)
                _virsh("net-undefine", "default", uri=uri)
        except Exception:
            console.print("  [yellow]keep[/yellow]     libvirt default network (virsh list failed)")
            pass

    # Delete disk images, OVMF var stores, seed ISOs and base images across every
    # profile (suse-virt / rancher / suse-edge). Patterns are scoped to rodeo node
    # name prefixes (harvester/rancher/eib/edge/k3s/rke2) so we never touch a non-rodeo VM's
    # disk that happens to share the pool. Includes the interrupted-transfer temp
    # files (.building from qemu-img convert, .downloading from curl) a failed run
    # leaves behind — otherwise a stale partial can poison the next deploy.
    patterns = [
        # VM disks + interrupted qemu-img convert temp files
        "harvester*-vda.qcow2", "rancher-vda.qcow2", "eib-vda.qcow2", "edge*-vda.qcow2",
        "k3s*-vda.qcow2", "rke2*-vda.qcow2", "downstream-base.qcow2", "downstream-base.qcow2.sha256",
        "*-vda.qcow2.building", "downstream-base.qcow2.building",
        # OVMF UEFI variable stores (real name is <node>-ovmf-vars.fd; keep the
        # legacy *_vars.bin so older labs still get cleaned)
        "harvester*-ovmf-vars.fd", "rancher-ovmf-vars.fd", "eib-ovmf-vars.fd",
        "edge*-ovmf-vars.fd", "harvester*_vars.bin",
        # config / cloud-init seed ISOs (harvester nodes + rancher/eib cloud-init)
        "harvester-config-*.iso", "rancher-cloud-init.iso", "eib-cloud-init.iso",
        "k3s*-cloud-init.iso", "rke2*-cloud-init.iso",
        # base images + interrupted curl downloads
        "harvester-v*-amd64.iso", "Leap-*.qcow2", "Leap-*.qcow2.downloading",
        "SL-Micro*.iso", "SL-Micro*.raw",
        "openSUSE-Leap-Micro*.iso", "openSUSE-Leap-Micro*.raw*",
        # lever's hash caches next to the base images it reads (lab_stack.image_sha256)
        "rancher-vda.qcow2.sha256", "eib-vda.qcow2.sha256", "harvester-v*-amd64.iso.sha256",
        "SL-Micro*.raw.sha256",
    ]
    if (cfg or {}).get("type") == "suse-telco":
        patterns += list(TELCO_FILES)
        _destroy_telco_extras(image_dir)
    for pat in patterns:
        for f in glob.glob(str(image_dir / pat)):
            if os.path.realpath(f) in in_use:
                console.print(f"  [yellow]keep[/yellow]     {f} (a skipped VM uses it)")
                continue
            console.print(f"  [dim]delete[/dim]   {f}")
            Path(f).unlink(missing_ok=True)

    # Reset state. For --all we nuke all plan state files (for repurposing / fresh start).
    # For normal per-plan we reset from kvm_host for the specific plan (as before).
    if all:
        from ..paths import rodeo_state_dir

        state_dir = rodeo_state_dir()
        if state_dir.exists():
            for f in state_dir.glob("*.yaml"):
                console.print(f"  [dim]delete[/dim]   state {f}")
                f.unlink(missing_ok=True)
    else:
        profile = get_profile( (cfg or {}).get("type", "suse-virt") )
        reset_from("kvm_host", (cfg or {}).get("name", "default"), profile.phases)

    # The lever inventory describes VMs that are gone now. The stack id stays in the
    # state file, so a redeploy of this lab keeps its identity.
    from .. import lab_inventory

    for path in lab_inventory.remove(None if all else (cfg or {}).get("name", "default")):
        console.print(f"  [dim]delete[/dim]   {path}")

    # Content checks installed in /opt/rodeo/<plan>/checks (rodeo content apply).
    from .. import content

    removed = content.remove_all_checks() if all else [content.remove_checks(cfg or {})]
    for path in filter(None, removed):
        console.print(f"  [dim]delete[/dim]   {path}")

    # Secrets (global ~/.rodeo/secrets.yaml ). Only if --secrets (or --all + --secrets).
    if secrets:
        from ..paths import rodeo_secrets_path

        secrets_path = rodeo_secrets_path()
        if secrets_path.exists():
            console.print(f"  [dim]delete[/dim]   {secrets_path}")
            secrets_path.unlink(missing_ok=True)

    if not liab_gone and not _vms_not_local(cfg):  # a lab elsewhere never held this host
        console.print("\n[red]✗  Clean incomplete: lab-in-a-box did not remove its VMs. "
                      "Fix the problem above and run rodeo clean again.[/red]")
        raise SystemExit(1)
    _free_host(cfg, all, include_unmarked, uri0)

    console.print("\n[bold green]✓  Clean complete.[/bold green]")
    if all:
        console.print("Host reset done. Packages and rodeo binary remain. You can now start fresh or repurpose the node.\n")
    else:
        console.print("Run [bold]rodeo deploy[/bold] to start fresh.\n")

    # CLI refresh is OPT-IN only. Cleaning must never silently change the rodeo
    # version — on a pinned or Instruqt host that makes "which version am I
    # running" non-deterministic, and the old always-on fast-forward pull both
    # no-op'd on a stale remote and misreported the version. When asked, route
    # through the robust self-update path (fetch + hard-align + verify).
    if refresh:
        from .self_update_cmd import run_self_update
        console.print("Refreshing rodeo-cli...")
        try:
            run_self_update()
        except SystemExit as exc:
            # The clean itself already succeeded; surface the refresh failure
            # without pretending the whole command failed.
            console.print(f"[yellow]⚠  clean succeeded, but --refresh failed (exit {exc.code}). "
                          "Run 'rodeo self-update' to see why.[/yellow]")
