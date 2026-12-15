"""
start_cmd.py — 'rodeo start' subcommand, symmetric to stop.

This command was created as the counterpart to stop_cmd.py to complete the reversible lifecycle (pause via stop, resume via start), enabling "they can be restored and start again" after gentle stop (pre-clean or standalone). Logical reason in project: Definition drives "what to start" (start_order for sequence, components for on_host services to bring up before VMs, infra_type for awareness of Harvester vs Rancher/K8s nodes). Without explicit start, post-stop resume relied on full 'rodeo deploy' (re-provisioning overhead) or manual virsh. Outcomes of using: "timely and clean" restart (host services first, then VMs in definition order with wait for ready), symmetric to stop, supporting full "stop process that has to run when we run 'rodeo stop --all'" followed by start or clean integration. "Analyzes the definition file" (same _load_topology + infra_type/components as stop; see definition.yaml for additions and stop-design-options.md). "Pause things as they should" reversed for start order.

Infra aware via same definition analysis as stop (infra_type logged, components for host services).

Fits general picture as part of lifecycle commands (with generate for entry, bootstrap for initial setup, deploy for up, stop, clean --all for reset/repurpose; all using definition as source per inventory.py). See clean.py for --hard integration (stop first unless hard), cli.py for registration, user-guide for "stop before clean; start after", architecture.md for role.
"""

import ssl
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import click
from rich.console import Console
from rich.markup import escape

from ..config import load_config
from ..inventory import _load_topology
from ..privilege import ensure_root, is_root
from ._options import config_options
from ..engine.libvirt import LibvirtDriver, discover_rodeo_vm_names, domain_name

console = Console()


def _wait_vip_reachable(vip: str, port: int = 443, timeout: int = 600) -> bool:
    """Poll the Harvester VIP until it accepts HTTPS connections or timeout expires."""
    url = f"https://{vip}:{port}"
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(url, context=ctx, timeout=5):
                return True
        except urllib.error.HTTPError:
            return True  # got a response — VIP is up
        except Exception:
            pass
        time.sleep(10)
    return False


# Mirror from stop.
HOST_START_SERVICES = {
    "pxe-server": ["nginx"],
}


def _start_host_services(components: list[dict]) -> None:
    """Starts relevant host-side services for on_host components (from definition), in forward order.

    Inputs:
    - components: list[dict] from loaded definition (topology["components"]; on_host: true ones like pxe-server).

    Outputs:
    - None (side-effect: systemctl start on host for mapped services; logs).

    Patterns inside:
    - Forward iteration (dependents after; mirrors start_order and components list in definition).
    - Lookup in HOST_START_SERVICES (symmetric to stop's map; for known on_host).
    - subprocess sudo (consistent with stop/clean/install_deps for host).
    - No wait (services start async; VM wait follows).

    How it works:
    - Scans components, starts services for matches (e.g. nginx for pxe after stop).
    - Called before VM start.

    Fit in project:
    - Logical reason: Symmetric to _stop_host_services; definition components declare on_host (part of "the rodeo" infra, not just guests). Starting VMs without host services (pxe/nginx) would fail boot for diskless Harvester nodes. Outcomes: Clean "start after stop" (host infra up before guests), enabling restore post-pause or post-clean. Fits declarative (definition analysis in start_cmd like stop/inventory/clean); part of reversible lifecycle for "able to restart the lab if needed" (generate -> stop -> clean -> start or deploy).
    """
    on_host = [c for c in components if c.get("on_host")]
    for comp in on_host:  # forward order for start
        name = comp.get("name", "")
        services = HOST_START_SERVICES.get(name, [])
        if not services:
            continue
        console.print(f"  [dim]start host services for {name}[/dim]")
        for svc in services:
            try:
                subprocess.run(["sudo", "systemctl", "start", svc], check=False, capture_output=True)
                console.print(f"    [dim]started {svc}[/dim]")
            except Exception as exc:
                console.print(f"    [yellow]⚠ could not start {svc}: {exc}[/yellow]")


@click.command("start")
@config_options
@click.option("--yes", is_flag=True, help="Skip confirmation prompt.")
@click.option("--all", is_flag=True, help="Start ALL detected rodeo VMs/labs.")
@click.argument("names", nargs=-1, metavar="[VM]...")
def start_cmd(config_path: str, config_dir: str | None, params: tuple[str, ...], paramfile: str | None, yes: bool, all: bool,
              names: tuple[str, ...] = ()) -> None:
    """Start the lab(s) after a previous 'rodeo stop' (or power off). Starts in order from definition.

    Inputs (from @config_options + flags):
    - config_path/config_dir/params/paramfile: for load_config (name/vms/type; config_dir for def).
    - yes/all: as in stop_cmd.

    Outputs:
    - None (side effects: services/VMs started + wait; ready for status/deploy from cluster).

    Patterns inside:
    - Same definition load as stop (_load_topology for order/components).
    - VM list from cfg or all (patterns).
    - Forward start (services then VMs in start_order).
    - Delegation (_start_host_services + direct driver.start + is_running wait).
    - Fallback virsh (consistent).
    - Wait loop (per design; extends basic start for "VM ready").

    How it works:
    - Loads topology.
    - Starts host services (forward on_host).
    - Starts VMs in order (driver.start if not running; wait via is_running for "timely" ready).
    - "Analyzes definition" for order/services/infra (infra_type logged).

    Fit in project:
    - Logical reason: Completes stop (pause) with resume path; "able to restart the lab if needed" after stop (or post-clean --all, using preserved definition state). Without, post-pause was manual virsh or full re-deploy (no "start process" symmetric to stop, no host services start, no definition-driven order/wait). Outcomes: "Clean" restart (services up, VMs started with wait for boot; clusters can re-join from paused state). "Stop process has to run when we run 'rodeo stop --all'" paired with start. "to the clean process we can add also a force parameter" ( --hard in clean skips stop, but start can follow clean for restore). "stop process needs to analyze the definition" mirrored in start (same infra_type/components/start_order for awareness/order). Fits general picture as the "start" in lifecycle (generate for entry point with infra_type, stop for pause, start for resume, clean for reset; all definition-driven via inventory/load; see runner for deploy up, stop_cmd for pair, clean.py for integration, user-guide for flows, architecture for declarative pipeline role). Engineer reading understands: why (reversible from decl model), how (analysis + Libvirt + services + wait), outcomes (restartable from stopped/ reset state).
    """
    if not is_root():
        ensure_root(sys.argv[1:])

    if config_dir is None:
        ctx = click.get_current_context()
        if ctx.obj:
            config_dir = ctx.obj.get("config_dir")

    cfg = None
    if not all or config_path or config_dir or params or paramfile:
        try:
            cfg = load_config(config_path, params=params, paramfile=paramfile, config_dir=config_dir)
        except Exception:
            if not all:
                raise
            cfg = {"type": "suse-virt", "name": "default"}

    if not yes:
        scope = "ALL rodeo labs" if all else f"plan '{(cfg or {}).get('name', 'default')}'"
        console.print(f"\n[bold yellow]This will start {scope} (host services + VMs).[/bold yellow]")
        click.confirm("Continue?", abort=True)

    console.print()

    profile_name = (cfg or {}).get("type", "suse-virt")
    try:
        topology = _load_topology(profile_name, config_dir)
    except Exception:
        topology = {}

    start_order = topology.get("start_order", [])
    components = topology.get("components", [])

    uri0 = (cfg or {"libvirt": {"uri": "qemu:///system"}})["libvirt"]["uri"]
    # Discover the VMs actually defined on the host instead of assuming a fixed
    # 3-node Harvester set. Without this, `start --all` invents a phantom
    # "harvester3" on 2-node / rancher-only / edge labs and crashes with
    # "Domain not found". A plan start uses the definition's VM list.
    if all:
        vm_names = discover_rodeo_vm_names(uri0)
    else:
        vm_names = list((cfg or {}).get("vms", {}).keys()) or discover_rodeo_vm_names(uri0)

    if names:
        unknown = sorted(set(names) - set(vm_names))
        if unknown:
            console.print(f"[red]✗  Not a VM of this lab: {', '.join(unknown)}. "
                          f"Its VMs: {', '.join(vm_names)}[/red]")
            sys.exit(1)
        vm_names = list(names)

    from ._cloud_vms import is_cloud_lab, power

    if not all and is_cloud_lab(cfg):
        ok = power(cfg, "start", vm_names, console)
        if not ok:
            console.print("\n[red]✗  Start failed: the cloud power call did not succeed.[/red]\n")
            sys.exit(1)
        console.print("\n[bold green]✓  Start complete.[/bold green]\n")
        return

    # Start host services first (forward).
    if components:
        _start_host_services(components)

    # Start VMs in order.
    uri = (cfg or {"libvirt": {"uri": "qemu:///system"}})["libvirt"]["uri"]
    image_dir = Path((cfg or {}).get("storage", {}).get("image_dir", "/var/lib/libvirt/images"))
    # edge_node_names is in definition.yaml but not merged into cfg by default_cfg().
    # Fall back to VMs whose name starts with "edge" on suse-edge type labs.
    _cfg = cfg or {}
    if _cfg.get("edge_node_names"):
        edge_node_names = set(_cfg["edge_node_names"])
    elif _cfg.get("type") == "suse-edge":
        edge_node_names = {n for n in _cfg.get("vms", {}) if n.startswith("edge")}
    else:
        edge_node_names = set()
    failed: list[str] = []
    try:
        with LibvirtDriver(uri) as lv:
            defined = set(lv.list_all_domain_names())
            # Named VMs start in the order given, start_order or not: edge nodes are not in
            # start_order, and pull-edge-image tells the student `rodeo start edge1`.
            ordered = list(names) or [v for v in start_order if v in vm_names] or vm_names
            net = (cfg or {}).get("network", {})
            for idx, name in enumerate(ordered):
                if domain_name(cfg, name) not in defined:
                    # A name from start_order/vm_names that was never deployed
                    # (e.g. harvester3 on a 2-node lab). Skip, do not crash.
                    console.print(f"  [dim]skip (not defined on this host)[/dim] {name}")
                    continue
                if name in edge_node_names:
                    disk = image_dir / f"{name}-vda.qcow2"
                    if not disk.exists():
                        console.print(
                            f"  [red]✗  {name}: disk not found ({disk})[/red]\n"
                            "     Build the EIB image on the eib VM first, then run:\n"
                            "     [bold]rodeo pull-edge-image[/bold]"
                        )
                        failed.append(name)
                        continue
                if lv.is_running(domain_name(cfg, name)):
                    console.print(f"  [dim]skip (already running)[/dim] {name}")
                else:
                    console.print(f"  [dim]start[/dim] {name}")
                    try:
                        lv.start(domain_name(cfg, name))
                    except Exception as exc:
                        console.print(f"    [red]✗  {name}: {escape(str(exc))}[/red]")
                        failed.append(name)
                        continue
                    start_t = time.time()
                    while not lv.is_running(domain_name(cfg, name)) and time.time() - start_t < 30:
                        time.sleep(1)
                    console.print(f"    [dim]started[/dim] {name}")
                # Before starting Rancher, wait for the Harvester VIP so the
                # cattle-cluster-agent is ready to connect on Rancher's first boot.
                remaining = ordered[idx + 1:]
                if "rancher" in remaining and "harvester" in name and not any("harvester" in v for v in remaining):
                    vip = net.get("vip", "192.168.122.10")
                    console.print(f"  [dim]waiting for Harvester VIP ({vip}) before starting Rancher...[/dim]")
                    if _wait_vip_reachable(vip):
                        console.print("    [dim]Harvester VIP up — starting Rancher[/dim]")
                    else:
                        console.print("    [yellow]⚠  Harvester VIP not ready after 10 min — Rancher cluster import may need manual reconnect[/yellow]")
    except RuntimeError as exc:
        console.print(f"[yellow]⚠  {exc} — falling back to virsh[/yellow]")
        for name in (list(names) or [v for v in start_order if v in vm_names] or vm_names):
            try:
                r = subprocess.run(["virsh", "-c", uri, "start", domain_name(cfg, name)], check=False, capture_output=True, text=True)
                ok = r.returncode == 0
                err = (r.stderr or "").strip()
            except Exception as e:
                ok, err = False, str(e)
            if ok:
                console.print(f"  [dim]virsh start[/dim] {name}")
            else:
                console.print(f"  [red]✗  {name}: virsh start failed: {escape(str(err))}[/red]")
                failed.append(name)

    if failed:
        console.print(f"\n[red]✗  Start failed for: {', '.join(failed)}[/red]\n")
        sys.exit(1)

    console.print("\n[bold green]✓  Start complete.[/bold green] Use 'rodeo status' or 'rodeo deploy --from cluster' to fully restore.\n")
