"""rodeo player: the lab player for one lab (any lab profile with a player.yaml).

Runs on the KVM host:

    sudo rodeo player setup --track-ref <sha>   # install the player
    sudo rodeo player test                      # setup/check/solve/check per chapter

New and opt-in: nothing else in rodeo calls it.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import click


@click.group("player")
def player_cmd() -> None:
    """Lab player for one lab (assignment, tabs, Check)."""


@player_cmd.command("serve")
@click.option("--config", "config_path", type=click.Path(exists=True, dir_okay=False),
              default="/etc/rodeo-player/config.json", show_default=True)
def serve_cmd(config_path: str) -> None:
    """Serve the built-in player on loopback (setup installs suse-rodeo-player instead)."""
    from ..player.server import load_config, serve

    serve(load_config(config_path))


@player_cmd.command("setup")
@click.option("--track-ref", default="", help="Track commit SHA to pin (40 hex). Only for a profile with a track.")
@click.option("--profile", "profile_name", default=None,
              help="Lab profile whose player.yaml says what to show (default: virt-rodeo, or "
                   "the lab itself with --chapters when the profile has no player.yaml).")
@click.option("--track-repo", default=None, help="Track git URL (default: the profile's).")
@click.option("--chapters", "chapters", default=None, metavar="LAB_DIR",
              help="Play the lab's own chapters instead of a git track: LAB_DIR is a lab "
                   "directory with story/NN-<name>.md (what the Rodeo Builder writes). The "
                   "chapters never leave this host. Not with --track-repo or --track-ref.")
@click.option("--base", default=None,
              help="Player hostname; <ui>.<base> are the UIs (hv., rancher. for virt-rodeo). "
                   "Default: <ip-dashed>.sslip.io, from the instance's public IPv4 where the "
                   "cloud publishes one, else this host's default-route address.")
@click.option("--domain", default=None,
              help="DNS zone: names become <label> and <ui>-<label> under it. Needs --label, "
                   "and either --tls-stdin (an owned zone, with its certificate) or "
                   "--behind-proxy (a zone a proxy serves).")
@click.option("--label", default=None,
              help="This lab's name under --domain (a fleet gives each lab a random id).")
@click.option("--tls-stdin", is_flag=True,
              help="Read the certificate chain and key (PEM) from stdin; stored root-only.")
@click.option("--behind-proxy", "behind_proxy", is_flag=True,
              help="A proxy in front of this host terminates TLS for --domain (a hosted "
                   "sandbox's service tabs): the player keeps its own CA and the student never "
                   "meets it. Replaces --tls-stdin; one declared service per name.")
@click.option("--upstream", "upstreams", multiple=True, metavar="UI=IP:PORT",
              help="Point one of the profile's UIs elsewhere, e.g. hv=192.168.122.10:443.")
@click.option("--harvester-upstream", default=None, hidden=True)  # older form of --upstream hv=...
@click.option("--rancher-upstream", default=None, hidden=True)    # older form of --upstream rancher=...
@click.option("--check-timeout", type=int, default=None,
              help="Seconds one chapter check may run (10-3600, default 120).")
@click.option("--json", "as_json", is_flag=True, help="Print the result as JSON.")
def setup_cmd(track_ref: str, profile_name: str | None, track_repo: str | None,
              chapters: str | None, base: str | None,
              domain: str | None, label: str | None, tls_stdin: bool, behind_proxy: bool,
              upstreams: tuple[str, ...],
              harvester_upstream: str | None, rancher_upstream: str | None, check_timeout: int | None,
              as_json: bool) -> None:
    """Install the player on this lab host (root, after rodeo up)."""
    from ..player import fromplan, profile as p
    from ..player import setup as s

    overrides = {"hv": harvester_upstream, "rancher": rancher_upstream}
    overrides = {k: v for k, v in overrides.items() if v}
    for item in upstreams:
        key, sep, value = item.partition("=")
        if not sep:
            raise click.ClickException(f"--upstream wants UI=IP:PORT, got {item!r}")
        overrides[key.strip()] = value.strip()
    try:
        # An authored player.yaml always wins: it carries what no plan knows (a UI the lab
        # never exposes, which passwords a student may read). The lab's own file is read
        # before the profile's, since a lab keeps it wherever it is deployed. Without one,
        # the lab's plan says.
        if chapters and not (profile_name and p.has_profile(profile_name)):
            lab = Path(chapters)
            prof = p.load_lab(lab) if p.has_lab_profile(lab) else fromplan.derive(lab)
        else:
            prof = p.load(profile_name)
        if overrides:
            prof = prof.with_upstreams(overrides)
    except p.ProfileError as exc:
        raise click.ClickException(str(exc)) from exc

    if os.geteuid() != 0:
        raise click.ClickException("run with sudo: setup installs users, units and binaries")
    if bool(domain) != bool(label) or (domain and base):
        raise click.ClickException("--domain and --label go together, and replace --base")
    if behind_proxy and not domain:
        raise click.ClickException("--behind-proxy names the lab in a zone: pass --domain and --label")
    if behind_proxy and tls_stdin:
        raise click.ClickException(
            "--behind-proxy and --tls-stdin are two answers to the same question: the proxy's "
            "certificate, or this lab's own")
    if domain and not (tls_stdin or behind_proxy):
        raise click.ClickException(
            "--domain needs the event certificate (--tls-stdin), or --behind-proxy when a "
            "proxy in front of this host terminates TLS for that zone")
    tls_pem = sys.stdin.read() if tls_stdin else ""
    try:
        if domain:
            base = s.domain_base(label or "", domain)
        base = base or s.local_base()
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    opts = s.SetupOptions(
        base=base, track_ref=track_ref, profile=prof, track_repo=track_repo or "",
        chapters=chapters or "",
        sandbox_id=base.split(".", 1)[0], domain=(domain or "").strip(".").lower(), tls_pem=tls_pem,
        **({} if check_timeout is None else {"check_timeout": check_timeout}),
    )
    try:
        result = s.run_setup(opts, sudo_user=os.environ.get("SUDO_USER"))
    except (ValueError, RuntimeError) as exc:
        raise click.ClickException(str(exc)) from exc
    if as_json:
        click.echo(json.dumps(result))
        return
    click.echo(f"Lab link:   {result['access_url']}")
    click.echo("            (give it only to this lab's student; it signs a browser in for 24 h)")
    click.echo(f"Player:     {result['player']}")
    for ui in result["uis"]:
        click.echo(f"{ui['label']}: {ui['url']}")
    click.echo(f"Chapters:   {result['chapters']}")
    click.echo(f"Variables:  {', '.join(result['variables_seeded']) or 'none found in secrets.yaml'}")
    if result["ca_root"]:
        click.echo(f"Player CA:  {result['ca_root']} (trust it in the tester's browser)")


@player_cmd.command("link")
@click.option("--config", "config_path", type=click.Path(exists=True, dir_okay=False),
              default="/etc/rodeo-player/config.json", show_default=True)
@click.option("--rotate", is_flag=True, help="New link; every link and browser signed in so far is logged out.")
def link_cmd(config_path: str, rotate: bool) -> None:
    """Print this lab's access link (root)."""
    from ..player import auth

    if os.geteuid() != 0:
        raise click.ClickException("run with sudo: the link is a secret only root can read")
    cfg = json.loads(Path(config_path).read_text())
    # A lab that an older rodeo set up has its name under hosts.
    name = cfg.get("public_name") or cfg.get("hosts", {}).get("player")
    if not name or not cfg.get("auth_file"):
        raise click.ClickException("this player has no login configured (re-run rodeo player setup)")
    a = auth.rotate(cfg["auth_file"]) if rotate else auth.load(cfg["auth_file"])
    if rotate:
        subprocess.run(["systemctl", "restart", "rodeo-player"], check=False)
    click.echo(f"https://{name}/enter?t={a.token}")


@player_cmd.command("test")
@click.option("--config", "config_path", type=click.Path(exists=True, dir_okay=False),
              default="/etc/rodeo-player/config.json", show_default=True)
@click.option("--keep-going", is_flag=True, help="Do not stop at the first failing chapter.")
@click.option("--expect", "expect_path", default=None, metavar="FILE|none",
              help="Expected check results before each solve (default: the bundled "
                   "suse-virt-rodeo file). 'none' to judge nothing.")
def test_cmd(config_path: str, keep_going: bool, expect_path: str | None) -> None:
    """Track test against the live lab.

    Per chapter: setup, check, solve, check, cleanup. It solves every
    chapter on the real cluster, so run it after the manual walk, not
    before. Progress is kept apart from the player's own state.
    """
    from ..player.setup import PLAYER_BIN

    default = Path(__file__).resolve().parents[1] / "data" / "player" / "suse-virt-rodeo.expect.yaml"
    argv = [str(PLAYER_BIN), "test", "--config", config_path]
    if expect_path is None:
        argv += ["--expect", str(default)]
    elif expect_path != "none":
        if not Path(expect_path).is_file():
            raise click.BadParameter(f"{expect_path} is not a file (or 'none')", param_hint="--expect")
        argv += ["--expect", expect_path]
    if keep_going:
        argv.append("--keep-going")
    try:
        sys.exit(subprocess.run(argv, check=False).returncode)
    except FileNotFoundError as exc:
        raise click.ClickException(f"{PLAYER_BIN} is not here (run rodeo player setup)") from exc
