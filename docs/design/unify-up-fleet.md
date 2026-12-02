---
title: One deployment path for rodeo up and rodeo fleet (#205)
status: design, 2026-12-02, branch feat/205-unify-up-fleet, for review by Andrés and Raúl
related:
  - docs/design/architecture-v2.md (#102)
  - docs/fleet.md
---

# One deployment path for `rodeo up` and `rodeo fleet` (#205)

## 1. Problem

Issue #205 asks for "up is fleet with one instance, same code base". Today the two share
the bottom layer and duplicate everything above it.

Already shared: the `HostProvider` registry (`provision`/`deprovision`), the SSH transport
(`fleet/ssh_exec.run_remote`), lab keys (`ssh_key.py`), `bootstrap_fragment`, ownership and
tracking tags, the dead-man switch, the cost ledger. `rodeo up --target aws|gcp|remote`
even builds a one-host `FleetInventory` internally (`providers/remote_up.py:234-266`).

Written twice:

| Concern | `rodeo up` (control plane) | `rodeo fleet` |
|---|---|---|
| Where to run | hard-coded `CLOUD_TARGETS` and `== "remote"` (`up_cmd.py:253-261`) | `_VALID_TARGETS = {baremetal, instruqt}` (`inventory.py:15`) |
| Start `rodeo up` on the host | pid file, `sudo -n bash -lc`, follow or detach (`remote_up.py:278-437`) | tmux session `rodeo-fleet-<ws>-<id>`, tee, exit file (`fleet/deploy.py:57-93`) |
| Status protocol | `AWS_UP_*` markers, pid/exit state, log tail (`remote_up.py:640-716`) | `rodeo status --output json` + `RODEO_FLEET_UP:` marker (`fleet/status.py`) |
| Where is my host | `~/.rodeo/state/<plan>-aws-host.yaml`; remote: the plan | `workshop.yaml hosts[]` + `labels.provider_id` |
| Acquire / release | `provision_primary` / `destroy_primary` + `forget_single_host` | `fleet_provision` / `fleet_deprovision` + `forget_cloud_hosts` |
| Lab onto the host | tar of the local plan + shipped secrets (`pack_plan_files`) | git clone or host-side seed (`fleet/sync.py`) |
| Tracking injection | `tracking.for_plan` in `up_cmd.py:580` | `require_provider` in `inventory.py:653` |

Every new target, and every fix to one path, has to be done twice, and a plugin target
cannot run anywhere but locally because the control-plane branch is hard-coded.

## 2. Decisions (Andrés, 2026-12-02)

1. Build on architecture v2 (#102): this is the **instance registry + placement** part of
   its control plane. Same dependency direction: `lib ← deployment ← commands / fleet`.
2. **Zero visible change**: every `rodeo up` and `rodeo fleet *` command, flag, exit code,
   JSON marker, file name, log name, tmux session name and tag stays as it is.
3. First pass: the core plus AWS and this-host (baremetal). GCP, `remote` and Instruqt go
   through the same interfaces but keep their current internals until the core is proven.
4. Everything stays on `feat/205-unify-up-fleet`; no PR until Andrés confirms.

## 3. Design

### 3.1 Concepts

- **Deployment**: one named set of lab instances, its placement and where its record lives.
  `rodeo up` is a deployment with one instance (id `primary`); a fleet has N (`student-NN`
  or the hosts listed in `workshop.yaml`).
- **Instance**: one host that runs one lab: id, SSH address, provider id, labels.
- **Placement**: where instances come from and how the lab runs on them. A plugin.
- **Record store**: where a deployment's instances are remembered between commands. Two
  built-ins that read and write today's files, so nothing on disk changes.
- **Host job**: "run `rodeo up` on this host in the background, report its state". One
  builder, two run styles that reproduce today's scripts byte for byte.

```text
commands/up_cmd.py ─┐                       ┌─ placement registry (plugins)
commands/fleet_*.py ─┼─> rodeo/deployment/ ─┼─ record stores (single-host file, workshop.yaml)
                     │    lifecycle.py      ├─ host job (pidfile style, tmux style)
                     │                      └─ providers (aws, gcp, ...) via providers.registry
                     └── fleet-only add-ons (portal, player, dns, placement planning) stay in rodeo/fleet/
```

### 3.2 Placement registry (new seam)

```python
@dataclass(frozen=True)
class Placement:
    name: str                    # the deployment_target value: "baremetal", "aws", ...
    acquire: str                 # "local" | "provider" | "static"
    host_target: str             # the --target the host itself runs
    log_name: str                # host log stem: "aws-up", "gcp-up", "remote-up"
    destroyable: bool            # rodeo destroy --cloud accepts it

register_placement(Placement(...)); placement_for(target) -> Placement | None
```

Built-ins reproduce today's table exactly: `baremetal` and `instruqt` are `local`; `aws`
and `gcp` are `provider` with `host_target` = their own name; `remote` is `static` with
`host_target="baremetal"` and `log_name="remote-up"`, not destroyable. `up_cmd`'s branch
becomes `placement_for(target).acquire != "local"` plus the existing `on_cloud_host` check.
Fleet's `lab.target` check reads the same registry but only accepts placements whose
`acquire` is `local` (today exactly `baremetal` and `instruqt`), so a `workshop.yaml` that
fails today still fails. A plugin registers a `Placement` from its `rodeo.plugins` entry point (the same
`load_plugins()` the host-context, provider and profile registries use), so a plugin target
can run remotely without touching `up_cmd`. Host shaping stays in `register_host_context`;
acquiring machines stays in `register_provider`.

### 3.3 Host job (one builder, two styles)

`rodeo/deployment/hostjob.py` builds the shell that starts `rodeo up` on a host and the one
that reads its state, and parses what comes back. It is the only owner of the markers and
both run styles. Because every string must stay byte for byte what each path sends today,
the two styles share little shell text; the gain is one owner and one parser, not fewer
lines. The styles differ in:

| | `pidfile` (today's `rodeo up`) | `tmux` (today's fleet) |
|---|---|---|
| process | background job + `<log>.pid` with start time | session `rodeo-fleet-<ws>-<id>` |
| already running | exit 75, `AWS_UP_RUNNING` | `ALREADY_RUNNING`, exit 0 |
| status marker | `AWS_UP_*` | `RODEO_FLEET_UP:<exit>:<sessions>` |

Golden tests pin the generated scripts against today's output for both styles before any
caller moves, so the refactor cannot change what runs on a host. Converging on one style is
possible later (both already write a log and an exit file), but it changes markers and exit
codes that MCP, `status --cloud` and `fleet status` read, so it is out of scope here.

### 3.4 Record stores

```python
class RecordStore(Protocol):
    def load(self) -> list[Instance]: ...
    def save(self, instances: list[Instance]) -> None: ...
    def forget(self, ids: list[str]) -> None: ...
```

- `SingleHostStore`: `~/.rodeo/state/<plan>-aws-host.yaml` (the name and fields stay, since
  `ssh_targets`, `agent_kit` and `cloud destroy` glob it) plus `forget_single_host`.
- `WorkshopStore`: `workshop.yaml hosts[]` via `merge_provisioned_hosts`, and
  `forget_cloud_hosts`.

### 3.5 Lifecycle

```python
def acquire(dep: Deployment) -> list[Instance]   # provider.provision or static/local, then store.save
def release(dep: Deployment) -> list[DeprovisionResult]  # provider.deprovision, then store.forget
```

`provision_primary`/`destroy_primary` and `fleet_provision`/`fleet_deprovision` become thin
callers of these two. Spec building (`ProvisionSpec`, tracking injection, known instance
ids) moves here once, so `tracking.for_plan` and `require_provider` stop doing it twice.

### 3.6 What deliberately does not move in this pass

- Lab delivery (tar vs git/seed): both stay, behind one `deliver(style)` call later. A fleet
  that ships a local lab, or an `up` from git, is a feature, not this refactor.
- `rodeo instances` (many labs on one host) is the other axis; v2 puts it in the same
  registry, but it shares no code with either path today. Later.
- Fleet-only add-ons (portal, player, DNS, cert, open-access, placement planning) stay in
  `rodeo/fleet/` and run after `acquire` exactly as today.
- Per-instance secrets: `up` ships one lab's values, fleet generates per host, and both modes keep working.

## 4. Risks and how each is held

| Risk | Hold |
|---|---|
| Live labs tagged `rodeo-host-id=primary`, `scope=single-host` not found after the change | ids, labels and tags are inputs to the store, never renamed; existing destroy tests plus one that loads a pre-change `*-aws-host.yaml` |
| A script on the host changes subtly | golden tests of both host-job styles taken from `main` before the move |
| Up and fleet share the name namespace (`~/.rodeo/ssh/labs/<name>`) | unchanged and documented; not widened |
| Plugin placement runs unvetted code remotely | a placement only names a provider and a target the registries already validate |
| CLI contract drift (`--detach` JSON, exit 75, MCP status) | the up and fleet test suites (about 300 tests) are the gate, plus a live `rancher-test` up and a 1-host fleet on AWS before merge |

## 5. Stages (each ends with the full suite green)

1. **Placement registry**: `rodeo/deployment/placement.py`; `up_cmd` and the fleet target
   check read it. Pure refactor.
2. **Host job**: golden tests first, then `hostjob.py`; `remote_up` and `fleet/deploy` +
   `fleet/status` call it.
3. **Stores + lifecycle**: `SingleHostStore`, `WorkshopStore`, `acquire`/`release`; the four
   up/fleet provision and destroy functions become thin callers; one tracking injection.
4. **Live gate** on AWS: `rodeo up --target aws` (follow and `--detach`), `status --cloud`,
   `destroy --cloud`; a 1-host fleet up/status/deprovision. Then GCP and `remote` move onto
   the same calls.

## 6. Status (2026-12-02)

| Stage | State |
|---|---|
| 1. Placement registry (`rodeo/deployment/placement.py`) | done; full suite 3030 passed |
| 2. Host job (`rodeo/deployment/hostjob.py`) | done; 34 golden host scripts byte for byte identical |
| 3. Stores + lifecycle (`stores.py`, `lifecycle.py`) | done; full suite 3072 passed |
| 4. Live gate on AWS | passed 2026-12-02, laptop and host both on this branch (see below) |

Deferred, as planned: tracking injection in one place, lab delivery, GCP / `remote` / Instruqt internals, `rodeo instances`.

### Live gate, 2026-12-02 (eu-north-1, rancher-test, laptop and host on this branch)

| Path | Result |
|---|---|
| `rodeo up --target aws`, followed | exit 0, "Remote deploy finished", exit code read from the `AWS_UP_EXIT:` marker by `hostjob` |
| `rodeo up --target aws --detach` | exit 0, one JSON object (`host`, `log`, `pid`, `start`, `state: started`) |
| `rodeo status --cloud` | `running (pid ...)`, then `finished, exit 0`, parsed by `hostjob.parse_status` |
| `rodeo destroy --cloud` (both) | instance, security group and key pair deleted through `lifecycle.release` + `SingleHostStore` |
| `fleet provision` / `deploy` (1 host) | `student-01` written to `hosts[]` by `WorkshopStore`; tmux session started by `hostjob` |
| `fleet status` | `phases_complete`, `fleet_up_exit 0` from the `RODEO_FLEET_UP:` marker |
| `fleet deprovision` | instance, security group, key pair and local state removed |
| Cleanup | `cloud ls --all-regions` empty, no rodeo alarms or volumes |

Found on the way, not caused by this branch (same on main): `fleet deprovision` fails when the instance size comes
from `lab.profile`. Fixed on main separately (#316).

